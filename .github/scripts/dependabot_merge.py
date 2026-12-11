"""Dependabot の PR を、自動マージするものと人が見るものに振り分ける。

開いている Dependabot の PR を毎回すべて見直し、あるべき状態に寄せる。
何度動かしても結果が変わらないように作ってある。

自動マージの条件（すべて満たすこと）
- PR の作成者が Dependabot で、コミットが 1 つだけ
- そのコミットの作者が Dependabot で、GitHub 自身の鍵で署名されている
- その head を push したのが Dependabot である（人が push し直したコミットは、中身が本物でも対象外）
- 変わったファイルがロックファイルだけ
- 更新の種別がすべて patch（設定で、開発用の依存の minor も足せる）
- PR の base が、リポジトリの既定のブランチである
- 必須のチェックが、その head で成功している
- その head が、マージキューから外されていない（マージキューの CI で落ちた PR を、入れ直し続けない）

セキュリティアップデートも、同じ条件で扱う。通常の更新との違いは、cooldown が無いことだけ。
セキュリティアップデートはグループに属さず、メタデータに種別も書かれない。
種別は、同じコミットメッセージに Dependabot が書く「from 旧 to 新」のバージョンから求める。

開発用の依存の minor は、設定（AUTOMERGE_DEV_MINOR）で足せる。既定では無効。
Terraform 本体と、Python と Node のランタイムの更新は、ロックファイル以外が変わるので、patch でも人が判断する。
Python と Node は今、Dependabot が無視する。それより前に出た PR のために、扱いを残す。

条件を満たさない PR には、`needs-review` ラベルと理由のコメントを付ける。レビューの依頼は CODEOWNERS が付ける。
承認とマージキューへの投入は、専用の GitHub App のトークンで行う。
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

POLICY_PATH = Path(__file__).with_name("policy.json")

LABEL_AUTO = "automerge"
LABEL_HUMAN = "needs-review"

PATCH = "version-update:semver-patch"
MINOR = "version-update:semver-minor"
DEV = "direct:development"

DEPENDABOT_AUTHOR = "dependabot"  # GraphQL での PR の作成者（Bot）
DEPENDABOT_COMMITTER = "dependabot[bot]"  # コミットの作者

# マージキューから外された記録の reason のうち、マージされて外れたことを示すもの。
# 実物のタイムラインでは "merged" が返る。webhook の文書は MERGE と ALREADY_MERGED を挙げる。
MERGED_REASONS = {"merged", "merge", "already_merged"}
# 人や API が手で外したことを示す reason。実物のタイムラインでは "manual" が返る。
MANUAL_REASON = "manual"


@dataclass(frozen=True)
class Policy:
    required_check: str
    ci_workflow: str
    lockfiles: tuple[str, ...]
    dev_minor: bool = False


@dataclass(frozen=True)
class Decision:
    auto: bool
    reasons: tuple[str, ...] = ()


@dataclass
class Plan:
    """1 本の PR に対して行う操作。"""

    number: int
    summary: str
    approve: bool = False
    enqueue: bool = False
    disable_auto_merge: bool = False
    dequeue: bool = False
    add_labels: list[str] = field(default_factory=list)
    remove_labels: list[str] = field(default_factory=list)
    comment: str | None = None

    def is_noop(self) -> bool:
        return not (
            self.approve
            or self.enqueue
            or self.disable_auto_merge
            or self.dequeue
            or self.add_labels
            or self.remove_labels
            or self.comment
        )


def load_policy(env: dict[str, str] | None = None) -> Policy:
    env = os.environ if env is None else env
    raw = json.loads(POLICY_PATH.read_text())
    return Policy(
        required_check=raw["required_check"],
        ci_workflow=raw["ci_workflow"],
        lockfiles=tuple(raw["lockfiles"]),
        dev_minor=env.get("AUTOMERGE_DEV_MINOR", "").lower() == "true",
    )


def parse_updated_dependencies(message: str) -> list[dict[str, str]]:
    """Dependabot がコミットメッセージに書くメタデータを読む。"""
    lines = message.splitlines()
    try:
        start = lines.index("updated-dependencies:")
    except ValueError:
        return []
    items: list[dict[str, str]] = []
    for line in lines[start + 1 :]:
        if line.strip() == "...":
            break
        if line.startswith("- "):
            items.append({})
            line = "  " + line[2:]
        if not line.startswith("  ") or not items or ":" not in line:
            continue
        key, _, value = line.strip().partition(":")
        items[-1][key.strip()] = value.strip().strip("'\"")
    return items


PLAIN_VERSION = re.compile(r"\d+\.\d+\.\d+")


def version_change(message: str, name: str) -> tuple[str, str] | None:
    """コミットメッセージの本文から、依存の旧いバージョンと新しいバージョンを読む。

    Dependabot は、1 つの依存なら「Bumps [名前](URL) from 旧 to 新.」と書く。
    複数なら、依存ごとに「Updates `名前` from 旧 to 新」と書く。
    """
    quoted = re.escape(name)
    for pattern in (
        rf"^Updates `{quoted}` from (\S+) to (\S+)$",
        rf"^Bumps \[{quoted}\]\([^)\s]*\) from (\S+) to (\S+?)\.$",
    ):
        found = re.findall(pattern, message, re.MULTILINE)
        if len(found) == 1:
            return found[0]
    return None


def update_type_of(dep: dict[str, str], message: str) -> str | None:
    """更新の種別を返す。分からなければ None。

    メタデータに種別があれば、それを使う。無ければ（セキュリティアップデート）、バージョンの数字から求める。
    数字 3 つのバージョンどうしで、1 つ目と 2 つ目が同じ、3 つ目が上がっているときだけ patch とする。
    """
    if dep.get("update-type"):
        return dep["update-type"]
    change = version_change(message, dep.get("dependency-name", ""))
    if change is None or change[1] != dep.get("dependency-version"):
        return None
    old, new = change
    if not PLAIN_VERSION.fullmatch(old) or not PLAIN_VERSION.fullmatch(new):
        return None
    before, after = ([int(part) for part in version.split(".")] for version in (old, new))
    if before[:2] == after[:2] and after[2] > before[2]:
        return PATCH
    return None


def in_auto_scope(dep: dict[str, str], update_type: str | None, policy: Policy) -> bool:
    """更新が、自動マージの範囲に入るかを返す。

    種別と、依存の種類だけで決める。どちらも、Dependabot が署名したコミットのメッセージから読む。
    グループの名前は見ない。グループは PR のまとめ方で、範囲の決まりではない。
    """
    if update_type == PATCH:
        return True
    return policy.dev_minor and update_type == MINOR and dep.get("dependency-type") == DEV


def classify(pr: dict, policy: Policy) -> Decision:
    """CI の結果を見る前に、自動マージの候補かどうかを決める。"""
    reasons: list[str] = []

    commits = pr["commits"]
    if len(commits) != 1:
        reasons.append(f"コミットが {len(commits)} 個あります")
    for commit in commits:
        if commit["author"] != DEPENDABOT_COMMITTER or not commit["signed_by_github"]:
            reasons.append("Dependabot の署名の無いコミットがあります")
            break

    # head の CI を起こしたアカウントは、その head を push したアカウントと同じになる。
    # 過去の本物のコミットを人が別のブランチへ持ってきた場合を、ここで弾く。
    pushers = set(pr["head_pushers"])
    if pushers - {DEPENDABOT_COMMITTER}:
        reasons.append("head を push したのが Dependabot ではありません: " + ", ".join(sorted(pushers)))
    elif not pushers and pr["check"] != "pending":
        reasons.append("head を push したアカウントを確かめられません")

    if pr["base"] != pr["default_branch"]:
        reasons.append(f"base が既定のブランチ（{pr['default_branch']}）ではありません: {pr['base']}")

    other_files = [p for p in pr["files"] if p.rsplit("/", 1)[-1] not in policy.lockfiles]
    if pr["files_truncated"]:
        reasons.append("変更されたファイルが多く、全部を確かめられません")
    elif not pr["files"]:
        reasons.append("変更されたファイルがありません")
    elif other_files:
        reasons.append("ロックファイル以外が変わっています: " + ", ".join(other_files[:5]))

    deps = parse_updated_dependencies(commits[-1]["message"]) if commits else []
    if not deps:
        reasons.append("更新のメタデータを読めません")
    for dep in deps:
        name = dep.get("dependency-name", "?")
        update_type = update_type_of(dep, commits[-1]["message"])
        if update_type is None:
            reasons.append(f"{name}: 更新の種別を確かめられません。patch と確かめられた更新だけを自動で入れます")
        elif not in_auto_scope(dep, update_type, policy):
            reasons.append(f"{name}: {update_type.rsplit(':', 1)[-1]} は人が見ます")

    return Decision(auto=not reasons, reasons=tuple(dict.fromkeys(reasons)))


def plan_for(pr: dict, policy: Policy) -> Plan:
    """PR の今の状態から、行う操作を決める。"""
    number = pr["number"]
    labels = set(pr["labels"])
    decision = classify(pr, policy)
    waiting = pr["in_merge_queue"] or pr["auto_merge_enabled"]

    def to_human(reasons: tuple[str, ...]) -> Plan:
        plan = Plan(number, "人が見る: " + " / ".join(reasons))
        if LABEL_AUTO in labels:
            plan.remove_labels.append(LABEL_AUTO)
        # キューに入った PR は、auto-merge の予約を外してもキューに残り、そのままマージされる。
        if pr["in_merge_queue"]:
            plan.dequeue = True
        elif pr["auto_merge_enabled"]:
            plan.disable_auto_merge = True
        if LABEL_HUMAN not in labels:
            plan.add_labels.append(LABEL_HUMAN)
            plan.comment = "自動マージの対象外です。レビューをお願いします。\n\n" + "\n".join(
                f"- {reason}" for reason in reasons
            )
        return plan

    if not decision.auto:
        return to_human(decision.reasons)

    check = pr["check"]
    if check == "failure":
        return to_human(("必須のチェックが落ちました",))
    if check != "success":
        return Plan(number, "自動マージの候補。CI の結果を待っています")
    # auto-merge の予約だけが残ったまま Dependabot が rebase すると、App の承認は今の head に無い。
    # 予約を外し、承認からやり直す。そのままでは、承認が無いのでキューに入らず、止まり続ける。
    rebased = pr["auto_merge_enabled"] and not pr["in_merge_queue"] and pr["head"] not in pr["approved_commits"]
    if waiting and not rebased:
        return Plan(number, "自動マージの候補。マージの順番を待っています")
    # マージキューの CI は、キューが作るブランチの SHA で動く。キューで落ちても、head のチェックは
    # success のまま残る。そのため、キューから外された記録をタイムラインから読んで、人に回す。
    # ほかの PR が落ちた巻き添えでは、キューは組み直すだけで、外された記録は残らない。
    removal = pr["queue_removal"]
    if removal == MANUAL_REASON:
        return to_human(("マージキューから手で外されました",))
    if removal is not None:
        reason = f"マージキューから外されました（reason: {removal}）。マージキューの CI で落ちた可能性があります"
        return to_human((reason,))
    # 承認が付いていて、キューにも auto-merge にも入っていない。前回のキューへの投入が
    # 失敗したときは、もう一度キューへの投入をやり直す。
    plan = Plan(number, "自動マージ: 承認してマージキューに入れます", approve=True, enqueue=True)
    if rebased:
        plan.summary = "自動マージ: head が変わったので、auto-merge の予約を外し、承認し直してマージキューに入れます"
        plan.disable_auto_merge = True
    if LABEL_AUTO not in labels:
        plan.add_labels.append(LABEL_AUTO)
    if LABEL_HUMAN in labels:
        plan.remove_labels.append(LABEL_HUMAN)
    return plan


# ここから下は GitHub とのやり取り。

QUERY = """
query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 50, after: $after, orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        id
        number
        headRefOid
        headRefName
        baseRefName
        baseRepository { defaultBranchRef { name } }
        isCrossRepository
        author { __typename login }
        labels(first: 30) { nodes { name } }
        latestReviews(first: 30) { nodes { state author { __typename login } commit { oid } } }
        commits(first: 10) {
          totalCount
          nodes { commit {
            oid message
            author { user { login } }
            signature { isValid wasSignedByGitHub }
          } }
        }
        statusCheckRollup { contexts(first: 60) { nodes { __typename ... on CheckRun { name status conclusion } } } }
        files(first: 100) { totalCount nodes { path } }
        mergeQueueEntry { state }
        autoMergeRequest { enabledAt }
        timelineItems(last: 30, itemTypes: [HEAD_REF_FORCE_PUSHED_EVENT, ADDED_TO_MERGE_QUEUE_EVENT, REMOVED_FROM_MERGE_QUEUE_EVENT]) {
          nodes { __typename ... on RemovedFromMergeQueueEvent { reason } }
        }
      }
    }
  }
}
"""


def gh(*args: str, token: str | None = None) -> str:
    env = {**os.environ, "GH_TOKEN": token} if token else None
    result = subprocess.run(["gh", *args], capture_output=True, text=True, check=False, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:4])}: {result.stderr.strip()}")
    return result.stdout


def check_state(rollup: dict | None, required_check: str) -> str:
    """head のコミットでの、必須のチェックの結果を返す。"""
    nodes = rollup["contexts"]["nodes"] if rollup else []
    runs = [run for run in nodes if run["__typename"] == "CheckRun" and run["name"] == required_check]
    if not runs or any(run["status"] != "COMPLETED" for run in runs):
        return "pending"
    return "success" if all(run["conclusion"] == "SUCCESS" for run in runs) else "failure"


def queue_removal(timeline: list[dict]) -> str | None:
    """今の head が、マージキューから外されたままなら、その reason を返す。

    タイムラインは古い順に並ぶ。Dependabot は rebase のたびに force push するので、
    最後の force push より後の記録が、今の head の記録になる。
    その中で、キューに入れたあとに外され、そのあと入れ直されていなければ、外されたままである。
    キューに入れる前の外された記録は、push で外れた前の head のものとして数えない。
    RemovedFromMergeQueueEvent の beforeCommit は PR の head ではない（実物では base のコミット）ので、使わない。
    """
    added = False
    last = None
    for item in timeline:
        kind = item["__typename"]
        if kind == "HeadRefForcePushedEvent":
            added, last = False, None
        elif kind == "AddedToMergeQueueEvent":
            added, last = True, item
        elif kind == "RemovedFromMergeQueueEvent" and added:
            last = item
    if not last or last["__typename"] != "RemovedFromMergeQueueEvent":
        return None
    reason = (last.get("reason") or "").lower()
    if reason in MERGED_REASONS:
        return None
    return reason or "不明"


def normalize(node: dict, policy: Policy, pushers: dict[str, list[str]]) -> dict:
    """GraphQL の結果を、判定に使う形にする。pushers は、コミットごとの、CI を起こしたアカウント（actor）。"""
    commits = [c["commit"] for c in node["commits"]["nodes"]]
    reviews = node["latestReviews"]["nodes"]
    return {
        "id": node["id"],
        "number": node["number"],
        "head": node["headRefOid"],
        "base": node["baseRefName"],
        "default_branch": ((node["baseRepository"] or {}).get("defaultBranchRef") or {}).get("name"),
        "head_pushers": pushers.get(node["headRefOid"], []),
        "labels": [label["name"] for label in node["labels"]["nodes"]],
        "commits": [
            {
                "message": c["message"],
                "pushers": pushers.get(c["oid"], []),
                "author": ((c["author"] or {}).get("user") or {}).get("login"),
                "signed_by_github": bool(
                    c["signature"] and c["signature"]["isValid"] and c["signature"]["wasSignedByGitHub"]
                ),
            }
            for c in commits
        ]
        + [{"message": "", "pushers": [], "author": None, "signed_by_github": False}]
        * (node["commits"]["totalCount"] - len(commits)),
        "files": [f["path"] for f in node["files"]["nodes"]],
        "files_truncated": node["files"]["totalCount"] > len(node["files"]["nodes"]),
        "approved_commits": [
            r["commit"]["oid"]
            for r in reviews
            if r["state"] == "APPROVED" and r["author"] and r["author"]["__typename"] == "Bot" and r["commit"]
        ],
        "check": check_state(node["statusCheckRollup"], policy.required_check),
        "in_merge_queue": node["mergeQueueEntry"] is not None,
        "auto_merge_enabled": node["autoMergeRequest"] is not None,
        "queue_removal": queue_removal(node["timelineItems"]["nodes"]),
    }


def fetch_nodes(repo: str) -> list[dict]:
    """開いている PR を、ページをたどって全部取る。40 本で切れない。"""
    owner, name = repo.split("/")
    nodes: list[dict] = []
    after = ""
    while True:
        args = ["api", "graphql", "-f", f"query={QUERY}", "-f", f"owner={owner}", "-f", f"name={name}"]
        if after:
            args += ["-f", f"after={after}"]
        page = json.loads(gh(*args))["data"]["repository"]["pullRequests"]
        nodes += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return nodes
        after = page["pageInfo"]["endCursor"]


def fetch_pull_requests(repo: str, policy: Policy, errors: list[tuple[int, Exception]] | None = None) -> list[dict]:
    """開いている Dependabot の PR を、判定に使う形で返す。

    errors を渡すと、1 本の PR を読むのに失敗しても止めず、(番号, 例外) を errors に足して残りを続ける。
    渡さなければ、その場で例外を上げる。
    """
    pulls = []
    for node in fetch_nodes(repo):
        try:
            pull = read_pull_request(node, repo, policy)
        except Exception as error:
            if errors is None:
                raise
            errors.append((node.get("number", 0), error))
            print(f"::error::#{node.get('number', 0)}: PR を読めませんでした: {error}")
            continue
        if pull is not None:
            pulls.append(pull)
    return pulls


def read_pull_request(node: dict, repo: str, policy: Policy) -> dict | None:
    """1 本の PR を、判定に使う形にする。Dependabot の PR でなければ None。"""
    author = node["author"]
    if not author or author["__typename"] != "Bot" or author["login"] != DEPENDABOT_AUTHOR:
        return None
    if node["isCrossRepository"]:
        return None  # フォークからの PR は、本体のブランチを指さないので対象にしない
    branch = node["headRefName"]
    pushers = {}
    for commit in node["commits"]["nodes"][-2:]:
        oid = commit["commit"]["oid"]
        # この PR 自身のブランチで、この head を起こした CI の実行だけを見る。
        # 別の PR の同じ SHA の実行（actor が Dependabot でも）を、取り違えない。
        # ブランチ名は --jq の式に埋めず、Python の中で比べる。名前に " や \ があっても式が変わらない。
        runs = json.loads(gh(
            "api", f"repos/{repo}/actions/workflows/{policy.ci_workflow}/runs?event=pull_request&head_sha={oid}",
        ))  # fmt: skip
        pushers[oid] = [
            run["actor"]["login"]
            for run in runs["workflow_runs"]
            if run["head_branch"] == branch and (run.get("head_repository") or {}).get("full_name") == repo
        ]
    return normalize(node, policy, pushers)


DEQUEUE = """
mutation($id: ID!) {
  dequeuePullRequest(input: {id: $id}) { clientMutationId }
}
"""


def apply_triage(plan: Plan, pr: dict, repo: str) -> None:
    """ラベルとコメントを付ける。GITHUB_TOKEN で行う。

    レビューの依頼は、GitHub が CODEOWNERS のコード所有者に付ける。ここからは依頼しない。
    """
    number = str(plan.number)
    dequeue_error = None
    if plan.dequeue:
        # gh ではキューから外せない（GitHub の文書）。GraphQL の dequeuePullRequest を使う。
        # GITHUB_TOKEN で外せるかは、実物で確かめていない。失敗しても、ラベルとコメントは付ける。
        try:
            gh("api", "graphql", "-f", f"query={DEQUEUE}", "-f", f"id={pr['id']}")
        except RuntimeError as error:
            dequeue_error = error
    for label in plan.remove_labels:
        gh("pr", "edit", number, "--repo", repo, "--remove-label", label)
    if plan.disable_auto_merge:
        gh("pr", "merge", number, "--repo", repo, "--disable-auto")
    for label in plan.add_labels:
        if label != LABEL_AUTO:
            gh("pr", "edit", number, "--repo", repo, "--add-label", label)
    if plan.comment:
        gh("pr", "comment", number, "--repo", repo, "--body", plan.comment)
    if dequeue_error:
        raise RuntimeError(f"マージキューから外せませんでした: {dequeue_error}")


def apply_merge(plan: Plan, pr: dict, repo: str, token: str) -> None:
    """承認してマージキューに入れる。専用の GitHub App のトークンで行う。

    GITHUB_TOKEN でキューに入れると、merge_group の CI が起動せず、キューが止まる。
    """
    number = str(plan.number)
    # 承認、ラベル、auto-merge の順。この順で実物のマージの実績がある（#70、#79 など）。
    # App の承認が先に付くので、gh pr merge --auto を呼ぶ時点で条件がそろい、その場でキューに入る。
    gh(
        "api", "-X", "POST", f"repos/{repo}/pulls/{number}/reviews",
        "-f", "event=APPROVE", "-f", f"commit_id={pr['head']}",
        "-f", "body=patch の更新で、CI が通っています。自動で承認します。",
        token=token,
    )  # fmt: skip
    gh("pr", "edit", number, "--repo", repo, "--add-label", LABEL_AUTO, token=token)
    gh("pr", "merge", number, "--repo", repo, "--auto", "--match-head-commit", pr["head"], token=token)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


# App のトークンに付ける権限。使う所ごとに、要る分だけを渡す。App が持つ権限より広くは頼めない。
# 承認（reviews の POST）、ラベル（gh pr edit）、gh pr merge --auto。マージの予約は、マージする権限として contents が要る。
MERGE_PERMISSIONS = {"contents": "write", "pull_requests": "write", "metadata": "read"}


def app_token(repo: str, app_id: str, private_key: str, permissions: dict[str, str]) -> str:
    """GitHub App の、このリポジトリだけに効くトークンを作る。

    permissions は、トークンに付ける権限（例 {"contents": "write"}）。App が持つ権限のうち、
    ここに書いたものだけがトークンに付く。書かないと App の権限が全部付くので、必ず渡す。
    """
    if not permissions:
        raise RuntimeError("App のトークンに付ける権限を指定してください")
    now = int(time.time())
    unsigned = ".".join(
        b64url(json.dumps(part, separators=(",", ":")).encode())
        for part in ({"alg": "RS256", "typ": "JWT"}, {"iat": now - 60, "exp": now + 300, "iss": app_id})
    )
    with tempfile.NamedTemporaryFile("w", suffix=".pem") as key_file:
        key_file.write(private_key)
        key_file.flush()
        result = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", key_file.name],
            input=unsigned.encode(), capture_output=True, check=False,
        )  # fmt: skip
        if result.returncode != 0:
            raise RuntimeError("openssl で鍵の署名に失敗しました（鍵の形を確かめてください）")
        signature = result.stdout
    jwt = f"{unsigned}.{b64url(signature)}"

    def call(method: str, path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            f"https://api.github.com{path}",
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {jwt}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)

    try:
        installation = call("GET", f"/repos/{repo}/installation")
        token = call(
            "POST",
            f"/app/installations/{installation['id']}/access_tokens",
            {"repositories": [repo.split("/")[1]], "permissions": permissions},
        )["token"]
    except (urllib.error.URLError, OSError, KeyError) as error:
        raise RuntimeError(f"App のトークンを作れませんでした（鍵や App の状態を確かめてください）: {error}") from error
    print(f"::add-mask::{token}")
    return token


def main() -> int:
    """triage はラベルとコメントを付け、merge は承認とキューへの投入を行う。

    merge は、鍵を持つ別の job から呼ぶ。対象の PR は、その場で判定し直す。
    1 本の PR で失敗しても、残りの PR は続ける。失敗は最後にまとめて出し、0 以外で終わる。
    """
    mode = sys.argv[1] if len(sys.argv) > 1 else "dry-run"
    if mode not in ("triage", "merge", "dry-run"):
        print("usage: dependabot_merge.py [triage|merge|dry-run]")
        return 2
    repo = os.environ["GITHUB_REPOSITORY"]
    policy = load_policy()
    print(f"policy: dev_minor={policy.dev_minor}")
    errors: list[tuple[int, Exception]] = []
    token = None
    to_merge = 0
    for pr in fetch_pull_requests(repo, policy, errors):
        number = pr.get("number", 0)
        try:
            plan = plan_for(pr, policy)
            print(f"#{plan.number}: {plan.summary}" + (" (変更なし)" if plan.is_noop() else ""))
            to_merge += plan.enqueue
            if mode == "triage" and not plan.is_noop():
                apply_triage(plan, pr, repo)
            elif mode == "merge" and plan.enqueue:
                token = token or app_token(
                    repo, os.environ["AUTOMERGE_APP_ID"], os.environ["AUTOMERGE_APP_PRIVATE_KEY"], MERGE_PERMISSIONS
                )
                apply_merge(plan, pr, repo, token)
        # 想定外の例外（応答の形が違うなど）でも、残りの PR を止めない。失敗は最後にまとめて出す。
        except Exception as error:  # noqa: BLE001
            errors.append((number, error))
            print(f"::error::#{number}: {error}")
    # 失敗した PR があっても、merge の job が動けるように、数は必ず書く。
    if mode == "triage" and "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            output.write(f"to_merge={to_merge}\n")
    if errors:
        print(f"{len(errors)} 本の PR で失敗しました:")
        for number, error in errors:
            print(f"- #{number}: {type(error).__name__}: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
