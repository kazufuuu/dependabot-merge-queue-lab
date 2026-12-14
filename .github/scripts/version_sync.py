"""Dependabot 用の Dockerfile のバージョンを上げる Dependabot の PR に、管理場所の変更をコミットとして足す。

することは「決まった場所の値を、決まった場所に写す」ことだけ。
新しいバージョンを探すこと、cooldown を判断すること、PR を作ることは Dependabot に任せる。
今、Dependabot がこの PR を出すのは Terraform 本体だけ。Python と Node は、Dependabot が無視する。
Python と Node の扱いは、それより前に出た PR のために残す。

3 つの job に分かれている。鍵を持つのは push だけで、push は PR の中身を取り出さない。

  prepare  対象の PR を 1 本選び、その head を pr/ に取り出して、Dependabot 用の Dockerfile のバージョンを .python-version などへ写す（鍵なし）
  collect  変わったファイルを確かめて集め、次の job に渡す（鍵なし）
  push     渡されたファイルを、App のトークンで PR のブランチにコミットする（鍵あり）

足したあとの PR はコミットが 2 つになるので、自動マージの対象から外れ、人に回る。

写すコミットのメッセージには [dependabot skip] を入れる。新しいバージョンが出たとき、
Dependabot がこのコミットの上から force push して PR を作り直せるようにするため。
作り直した PR は、コミットが 1 つに戻るので、もう一度写す対象になる。

目印の無いコミットが足された PR を、Dependabot は「ほかの人が編集した」として更新しない。
Dependabot がその旨をコメントした PR には、@dependabot recreate で作り直せることを 1 回だけ知らせる。
目印の無い #101 と #103 では、2026-12-11 の recreate に反応が無かった。#103 を閉じると、次の Dependabot の実行で
新しいバージョンの PR が出た。知らせには、この閉じ方も書く。

  notify   Dependabot が更新しないとコメントした PR に、作り直し方と閉じ方をコメントする（鍵なし）
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import versions
from dependabot_pr import DEPENDABOT_COMMITTER, app_token, fetch_pull_requests, gh, load_policy

WORKTREE = Path("pr")

# 足してよいファイル。これ以外が変わっていたら、何もせずに失敗させる。
ALLOWED = frozenset(versions.SOURCES[name] for name in versions.IMAGES)
FAIL_MARKER = "バージョンの同期に失敗しました"

# [dependabot skip] があると、Dependabot はこのコミットの上から force push してよいと扱う。
# 題の末尾に置き、コミットの一覧でも目印が見えるようにする。
SKIP_MARKER = "[dependabot skip]"
COMMIT_MESSAGE = (
    f"バージョンの管理場所を dependabot/Dockerfile に合わせる {SKIP_MARKER}\n\n"
    "Dependabot が上げた Dependabot 用の Dockerfile のバージョンを、.python-version などへ写した。"
)

# Dependabot が「ほかの人が編集したので更新しない」と知らせるコメントの目印。
# 実物の文: "A newer version of node exists, but since this PR has been edited by someone other than
# Dependabot I haven't updated it. You'll get a PR for the updated version as normal once this PR is merged."
# 文言が少し変わっても拾えるよう、この句だけを見る。
STALE_PHRASE = "edited by someone other than Dependabot"

NOTICE_MARKER = "新しいバージョンが出ていますが、Dependabot はこの PR を更新しません"
NOTICE = (
    f"{NOTICE_MARKER}。Dependabot 以外のコミットが足されているためです。\n\n"
    "`@dependabot recreate` とコメントすると、Dependabot がこの PR を作り直します。"
    "Dependabot 用の Dockerfile を上げる PR なら、作り直したあとに、バージョンの管理場所を写すコミットがもう一度足されます。\n\n"
    "`@dependabot recreate` に反応が無いときは、この PR を閉じてください。次の Dependabot の実行で、新しいバージョンの PR が出ます。"
)
NOTICE_AUTHOR = "github-actions[bot]"

# push の job で App のトークンに付ける権限。PR には触らず、ブランチにコミットを足すだけ。
PUSH_PERMISSIONS = {"contents": "write", "metadata": "read"}


class SyncError(Exception):
    pass


def is_candidate(pr: dict) -> bool:
    """Dependabot が push した、Dependabot 用の Dockerfile だけを変える PR かどうか。"""
    commits = pr["commits"]
    return (
        len(commits) == 1
        and commits[0]["author"] == DEPENDABOT_COMMITTER
        and commits[0]["signed_by_github"]
        and set(pr["head_pushers"]) == {DEPENDABOT_COMMITTER}
        and not pr["files_truncated"]
        and pr["files"] == [versions.SENTINEL]
    )


def needs_notice(comments: list[dict]) -> bool:
    """Dependabot が「更新しない」とコメントしたのに、まだ知らせていないかどうか。

    comments は issues/<番号>/comments の応答（古い順）。Dependabot の最後のその旨のコメントより後に、
    知らせのコメントがあれば、もう知らせたとみなす。作り直したあとに Dependabot がまた同じ旨を
    コメントしたときは、もう一度知らせる。
    """

    def is_stale(comment: dict) -> bool:
        user = comment["user"] or {}
        return (
            user.get("login") == DEPENDABOT_COMMITTER
            and user.get("type") == "Bot"
            and STALE_PHRASE in (comment["body"] or "")
        )

    def is_notice(comment: dict) -> bool:
        body = comment["body"] or ""
        return (comment["user"] or {}).get("login") == NOTICE_AUTHOR and body.startswith(NOTICE_MARKER)

    stale = [index for index, comment in enumerate(comments) if is_stale(comment)]
    return bool(stale) and not any(is_notice(comment) for comment in comments[stale[-1] + 1 :])


def api_list(path: str) -> list:
    """ページをたどって、配列の応答を全部取る。"""
    out = gh("api", "--paginate", path, "--jq", ".[]")
    return [json.loads(line) for line in out.splitlines() if line]


def notify(repo: str) -> None:
    """Dependabot が更新しないとコメントした PR に、作り直し方と閉じ方を知らせる。失敗しても、ほかの job を止めない。"""
    pulls = api_list(f"repos/{repo}/pulls?state=open&per_page=100")
    for pr in pulls:
        if pr["user"]["login"] != DEPENDABOT_COMMITTER:
            continue
        number = str(pr["number"])
        try:
            if needs_notice(api_list(f"repos/{repo}/issues/{number}/comments?per_page=100")):
                gh("pr", "comment", number, "--repo", repo, "--body", NOTICE)
                print(f"#{number}: Dependabot が更新しないので、作り直し方を知らせました")
        except RuntimeError as error:
            print(f"::warning::#{number} に知らせられませんでした: {error}")


def changed_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
        capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return sorted(line[3:] for line in out.splitlines())


def validate_paths(paths: list[str]) -> None:
    extra = sorted(set(paths) - ALLOWED)
    if extra:
        raise SyncError("足してよいファイル以外が変わっています: " + ", ".join(extra))


def encode(payload: dict) -> str:
    return base64.b64encode(gzip.compress(json.dumps(payload).encode())).decode()


def decode(text: str) -> dict:
    return json.loads(gzip.decompress(base64.b64decode(text)))


def write_output(**values: str) -> None:
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        output.writelines(f"{key}={value}\n" for key, value in values.items())


def reset_worktree() -> None:
    """前の試行の worktree を片づける。"""
    subprocess.run(["git", "worktree", "remove", "--force", str(WORKTREE)], check=False, capture_output=True)


def prepare(repo: str) -> None:
    # 候補を順に見る。1 本目が失敗しても、ほかの PR を止めない。
    candidates = [pr for pr in fetch_pull_requests(repo, load_policy()) if is_candidate(pr)]
    for pr in candidates:
        subprocess.run(["git", "fetch", "--quiet", "--depth", "1", "origin", pr["head"]], check=True)
        reset_worktree()
        subprocess.run(["git", "worktree", "add", "--quiet", "--detach", str(WORKTREE), pr["head"]], check=True)
        try:
            changed = versions.sync(WORKTREE)
        except versions.VersionError as error:
            report_failure(repo, str(pr["number"]), error)
            reset_worktree()
            continue
        if changed:
            print(f"#{pr['number']}: .python-version などへ写したファイル: {changed}")
            write_output(number=str(pr["number"]), head=pr["head"])
            return
        reset_worktree()
    print("写す対象の PR はありません")
    write_output(number="")


def collect(number: str, head: str) -> None:
    paths = changed_files(WORKTREE)
    validate_paths(paths)
    errors = versions.check(WORKTREE)
    if errors:
        raise SyncError("写したあとも揃っていません: " + " / ".join(errors))
    files = {path: (WORKTREE / path).read_text() for path in paths}
    print(f"#{number}: 足すファイル: {paths}")
    write_output(payload=encode({"number": int(number), "head": head, "files": files}))


def push(repo: str, payload: dict) -> None:
    """渡されたファイルを、PR のブランチにコミットする。PR の中身は取り出さない。"""
    number, head, files = payload["number"], payload["head"], payload["files"]
    validate_paths(list(files))
    if not files:
        raise SyncError("足すファイルがありません")
    # 計算のあとで PR が変わっていないことを、もう一度確かめる。
    current = [pr for pr in fetch_pull_requests(repo, load_policy()) if pr["number"] == number]
    if not current or not is_candidate(current[0]) or current[0]["head"] != head:
        raise SyncError(f"#{number} は、計算したときの状態から変わっています")
    branch = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))["head"]["ref"]

    # トークンで行うのは、blob、tree、コミットを作り、ブランチを進めることだけ。どれも contents の権限で足りる。
    token = app_token(repo, os.environ["AUTOMERGE_APP_ID"], os.environ["AUTOMERGE_APP_PRIVATE_KEY"], PUSH_PERMISSIONS)
    commit = create_commit(repo, token, head, files, COMMIT_MESSAGE)
    # force を付けない。ブランチが進んでいたら失敗する。
    app_api(repo, token, f"git/refs/heads/{branch}", {"sha": commit, "force": False}, method="PATCH")
    print(f"#{number}: {commit[:7]} を足しました（{sorted(files)}）")


def app_api(repo: str, token: str, path: str, body: dict, method: str = "POST") -> dict:
    """App のトークンで GitHub の API を呼ぶ。"""
    result = subprocess.run(
        ["gh", "api", "-X", method, f"repos/{repo}/{path}", "--input", "-"],
        input=json.dumps(body), capture_output=True, text=True, check=False,
        env={**os.environ, "GH_TOKEN": token},
    )  # fmt: skip
    if result.returncode != 0:
        raise SyncError(f"{method} {path}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def create_commit(repo: str, token: str, parent: str, files: dict[str, str], message: str) -> str:
    """parent の上に、files の内容のコミットを作る。ブランチは動かさない。"""
    tree = [
        {
            "path": path,
            "mode": "100644",
            "type": "blob",
            "sha": app_api(repo, token, "git/blobs", {"content": content})["sha"],
        }
        for path, content in sorted(files.items())
    ]
    base_tree = json.loads(gh("api", f"repos/{repo}/git/commits/{parent}"))["tree"]["sha"]
    new_tree = app_api(repo, token, "git/trees", {"base_tree": base_tree, "tree": tree})["sha"]
    return app_api(repo, token, "git/commits", {"message": message, "tree": new_tree, "parents": [parent]})["sha"]


def already_reported(comments: list[dict], body: str) -> bool:
    """同じ文面の失敗の知らせを、この仕組みが既にコメントしたかどうか。

    comments は issues/<番号>/comments の応答を、ページをたどって全部集めたもの。
    最後のコメントだけを見ると、間にほかのコメント（自動マージの workflow の知らせなど）が入ったときに、同じ知らせを重ねてしまう。
    理由が変わったときは文面が変わるので、もう一度知らせる。
    """

    def text(value: str | None) -> str:
        # GitHub が改行を CRLF で返しても、同じ文面とみなす。
        return (value or "").replace("\r\n", "\n").strip()

    return any(
        (comment["user"] or {}).get("login") == NOTICE_AUTHOR and text(comment["body"]) == text(body)
        for comment in comments
    )


def report_failure(repo: str, number: str, error: Exception) -> None:
    """失敗を PR に残す。人が何を直せばよいかを書く。"""
    body = (
        f"{FAIL_MARKER}。この PR は、Dependabot 用の Dockerfile（`dependabot/Dockerfile`）と管理場所が食い違ったままです。\n\n"
        f"- 理由: {error}\n"
        "- 直し方: この PR のブランチで `uv run just sync` を動かし、結果をコミットしてください。"
        "スクリプトがバージョンの記述を見つけられない場合は、理由に出ているファイルを確かめてください"
    )
    try:
        if already_reported(api_list(f"repos/{repo}/issues/{number}/comments?per_page=100"), body):
            print(f"#{number}: 同じ失敗の知らせが既にあるので、重ねてコメントしません")
            return
        gh("pr", "comment", number, "--repo", repo, "--body", body)
    except RuntimeError as comment_error:
        print(f"::warning::#{number} にコメントできませんでした: {comment_error}")


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    repo = os.environ["GITHUB_REPOSITORY"]
    number = ""
    try:
        if mode == "prepare":
            prepare(repo)
        elif mode == "collect":
            number = os.environ["PR_NUMBER"]
            collect(number, os.environ["PR_HEAD"])
        elif mode == "push":
            payload = decode(os.environ["PAYLOAD"])
            number = str(payload["number"])
            push(repo, payload)
        elif mode == "notify":
            notify(repo)
        else:
            print("usage: version_sync.py [prepare|collect|push|notify]")
            return 2
    except (SyncError, versions.VersionError, RuntimeError) as error:
        print(f"::error::{error}")
        if number:
            report_failure(repo, number, error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
