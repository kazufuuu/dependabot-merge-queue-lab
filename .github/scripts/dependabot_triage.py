"""Dependabot の PR が自動マージの条件を満たすかを確かめ、満たさない理由を 1 行ずつ出す。

何も出さなければ、自動マージの対象。ラベル、承認、マージは `.github/workflows/dependabot-merge.yml` が行う。

自動マージの条件（すべて満たすこと）
- PR の作成者が Dependabot で、コミットが 1 つだけ
- そのコミットの作者が Dependabot で、署名が確かめられている
- その head を push したのが Dependabot である（人が push し直したコミットは、中身が本物でも対象外）
- PR の base が、リポジトリの既定のブランチである
- 変わったファイルがロックファイルだけ
- 更新の種別がすべて patch（AUTOMERGE_DEV_MINOR が true なら、開発用の依存の minor も）

セキュリティアップデートも、同じ条件で扱う。メタデータに種別が書かれないので、
同じコミットメッセージに Dependabot が書く「from 旧 to 新」のバージョンから求める。
"""

from __future__ import annotations

import json
import os
import re
import sys

from dependabot_pr import DEPENDABOT_COMMITTER, DEV, MINOR, PATCH, gh, parse_updated_dependencies

LOCKFILES = ("uv.lock", "package-lock.json", ".terraform.lock.hcl")
PLAIN_VERSION = re.compile(r"\d+\.\d+\.\d+")


def update_type_of(dep: dict[str, str], message: str) -> str | None:
    """更新の種別を返す。分からなければ None。

    メタデータに種別があれば、それを使う。無ければ、本文の「from 旧 to 新」から求める。
    数字 3 つのバージョンどうしで、1 つ目と 2 つ目が同じ、3 つ目が上がっているときだけ patch とする。
    """
    if dep.get("update-type"):
        return dep["update-type"]
    name = re.escape(dep.get("dependency-name", ""))
    for pattern in (
        rf"^Updates `{name}` from (\S+) to (\S+)$",
        rf"^Bumps \[{name}\]\([^)\s]*\) from (\S+) to (\S+?)\.$",
    ):
        found = re.findall(pattern, message, re.MULTILINE)
        if len(found) != 1:
            continue
        old, new = found[0]
        if new != dep.get("dependency-version") or not all(PLAIN_VERSION.fullmatch(v) for v in (old, new)):
            return None
        before, after = ([int(part) for part in version.split(".")] for version in (old, new))
        return PATCH if before[:2] == after[:2] and after[2] > before[2] else None
    return None


def reasons(pr: dict, commits: list[dict], files: list[str], actor: str, dev_minor: bool) -> list[str]:
    """自動マージの条件を満たさない理由を返す。空なら、自動マージの対象。

    pr、commits は GitHub の REST API（pulls/<番号>、pulls/<番号>/commits）の応答。actor は head を push したアカウント。
    """
    out: list[str] = []
    if actor != DEPENDABOT_COMMITTER:
        out.append(f"head を push したのが Dependabot ではありません: {actor}")
    if len(commits) != 1 or pr["commits"] != 1:
        out.append(f"コミットが {pr['commits']} 個あります")
    for commit in commits:
        author = (commit.get("author") or {}).get("login")
        if author != DEPENDABOT_COMMITTER or not commit["commit"]["verification"]["verified"]:
            out.append("Dependabot の署名の無いコミットがあります")
            break
    default = pr["base"]["repo"]["default_branch"]
    if pr["base"]["ref"] != default:
        out.append(f"base が既定のブランチ（{default}）ではありません: {pr['base']['ref']}")
    others = [path for path in files if path.rsplit("/", 1)[-1] not in LOCKFILES]
    if not files or len(files) != pr["changed_files"]:
        out.append("変わったファイルの全部を確かめられません")
    elif others:
        out.append("ロックファイル以外が変わっています: " + ", ".join(others[:5]))
    message = commits[0]["commit"]["message"] if commits else ""
    deps = parse_updated_dependencies(message)
    if not deps:
        out.append("更新のメタデータを読めません")
    for dep in deps:
        kind = update_type_of(dep, message)
        name = dep.get("dependency-name", "?")
        if kind is None:
            out.append(f"{name}: 更新の種別を確かめられません。patch と確かめられた更新だけを自動で入れます")
        elif kind != PATCH and not (dev_minor and kind == MINOR and dep.get("dependency-type") == DEV):
            out.append(f"{name}: {kind.rsplit('-', 1)[-1]} は人が見ます")
    return list(dict.fromkeys(out))


def main() -> int:
    repo, number = os.environ["GITHUB_REPOSITORY"], os.environ["PR"]
    pr = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))
    if pr["head"]["sha"] != os.environ["HEAD"]:
        print("head が変わりました。新しい head の CI で、もう一度確かめます")
        return 0
    commits = json.loads(gh("api", f"repos/{repo}/pulls/{number}/commits?per_page=100"))
    files = [item["filename"] for item in json.loads(gh("api", f"repos/{repo}/pulls/{number}/files?per_page=100"))]
    dev_minor = os.environ.get("AUTOMERGE_DEV_MINOR", "").lower() == "true"
    print("\n".join(reasons(pr, commits, files, os.environ["ACTOR"], dev_minor)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
