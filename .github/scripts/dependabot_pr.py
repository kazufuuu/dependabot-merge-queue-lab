"""Dependabot の PR を読むための共通の部品。

ほかのスクリプト（version_sync、security_release、dependabot_stats、dependabot_limit）が使う。
自動マージの判定とマージは、ここではなく `.github/workflows/dependabot-merge.yml` が行う。

- Dependabot がコミットメッセージに書くメタデータを読む
- 開いている Dependabot の PR を、コミットの作者、署名、head を push したアカウント、変わったファイルとともに読む
- 専用の GitHub App のトークンを作る
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

POLICY_PATH = Path(__file__).with_name("policy.json")

LABEL_AUTO = "automerge"
LABEL_HUMAN = "needs-review"

PATCH = "version-update:semver-patch"
MINOR = "version-update:semver-minor"
DEV = "direct:development"

DEPENDABOT_AUTHOR = "dependabot"  # GraphQL での PR の作成者（Bot）
DEPENDABOT_COMMITTER = "dependabot[bot]"  # コミットの作者


@dataclass(frozen=True)
class Policy:
    ci_workflow: str


def load_policy() -> Policy:
    return Policy(ci_workflow=json.loads(POLICY_PATH.read_text())["ci_workflow"])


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


# ここから下は GitHub とのやり取り。

QUERY = """
query($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 50, after: $after, orderBy: {field: CREATED_AT, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number
        headRefOid
        headRefName
        isCrossRepository
        author { __typename login }
        commits(first: 10) {
          totalCount
          nodes { commit {
            oid message
            author { user { login } }
            signature { isValid wasSignedByGitHub }
          } }
        }
        files(first: 100) { totalCount nodes { path } }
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


def normalize(node: dict, pushers: dict[str, list[str]]) -> dict:
    """GraphQL の結果を、判定に使う形にする。pushers は、コミットごとの、CI を起こしたアカウント（actor）。"""
    commits = [c["commit"] for c in node["commits"]["nodes"]]
    return {
        "number": node["number"],
        "head": node["headRefOid"],
        "head_pushers": pushers.get(node["headRefOid"], []),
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
    return normalize(node, pushers)


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()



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
