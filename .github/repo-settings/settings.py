#!/usr/bin/env python3
"""GitHub の設定を、settings.json に書いた状態に合わせる。

使い方: .github/repo-settings/settings.py plan|apply <owner>/<repo>

- plan: 今の設定と settings.json の差を表示する。何も変えない。差があるか、手で登録するものが足りなければ、終了コード 2 を返す
- apply: 差を反映する。settings.json に書いていないラベル、変数、ruleset、組織の team は消す

扱うもの: リポジトリの設定、セキュリティの機能、Actions の権限、組織の Actions の権限と team、
environment、リポジトリ変数、ラベル、ruleset。
environment の変数と secret は、値を settings.json に置けないので、あるかどうかだけを確かめる。
environment は消さない。消すと中の secret も消えるため、settings.json に無いものは表示だけにする。

Python の標準ライブラリと gh だけで動く。
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
SETTINGS = HERE / "settings.json"


@dataclass(frozen=True)
class Op:
    """GitHub の API を 1 回呼ぶ操作。"""

    summary: str
    method: str
    path: str
    body: Any = None


class GhError(RuntimeError):
    def __init__(self, path: str, stderr: str):
        super().__init__(f"gh api {path}: {stderr.strip()}")
        self.not_found = "HTTP 404" in stderr


def gh(method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
    args = ["gh", "api", "-X", method, path]
    if paginate:
        args += ["--paginate", "--slurp"]
    if body is not None:
        args += ["--input", "-"]
    result = subprocess.run(
        args,
        input=json.dumps(body) if body is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GhError(path, result.stderr)
    if not result.stdout.strip():
        return None
    data = json.loads(result.stdout)
    # --slurp はページを配列に並べる。ページが配列ならつなぎ、オブジェクトならそのまま返す。
    if paginate and all(isinstance(page, list) for page in data):
        return [item for page in data for item in page]
    return data


def exists(path: str) -> bool:
    try:
        gh("GET", path)
    except GhError as error:
        if error.not_found:
            return False
        raise
    return True


# ここから下の diff_* は、取得した今の状態と、settings.json の内容から、操作の一覧を作る。GitHub は呼ばない。


def is_subset(want: Any, have: Any) -> bool:
    """want に書いた値が、have にすべて同じ値で入っているか。have にだけある値は問わない。"""
    if isinstance(want, dict):
        return isinstance(have, dict) and all(k in have and is_subset(v, have[k]) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(have, list) and len(want) == len(have) and all(map(is_subset, want, have))
    return want == have


def diff_fields(summary: str, method: str, path: str, want: dict, have: dict, body=None) -> list[Op]:
    changed = {k: v for k, v in want.items() if have.get(k) != v}
    if not changed:
        return []
    detail = ", ".join(f"{k}: {have.get(k)!r} → {v!r}" for k, v in changed.items())
    return [Op(f"~ {summary}（{detail}）", method, path, want if body is None else body)]


def diff_switch(summary: str, path: str, want: bool, have: bool) -> list[Op]:
    if want == have:
        return []
    return [Op(f"~ {summary}（{have} → {want}）", "PUT" if want else "DELETE", path)]


def diff_security_and_analysis(repo: str, want: dict, have: dict) -> list[Op]:
    changed = {k: v for k, v in want.items() if (have.get(k) or {}).get("status") != v}
    if not changed:
        return []
    detail = ", ".join(f"{k}: {(have.get(k) or {}).get('status')} → {v}" for k, v in changed.items())
    body = {"security_and_analysis": {k: {"status": v} for k, v in changed.items()}}
    return [Op(f"~ セキュリティの機能（{detail}）", "PATCH", f"repos/{repo}", body)]


def diff_named(
    kind: str,
    want: dict[str, Any],
    have: dict[str, Any],
    create: callable,
    update: callable,
    delete: callable,
    same: callable = lambda w, h: w == h,
) -> list[Op]:
    """名前で対応を取る集まり（ラベル、変数、ruleset、team）の差。"""
    ops = []
    for name, value in want.items():
        if name not in have:
            ops.append(Op(f"+ {kind} {name}", *create(name, value)))
        elif not same(value, have[name]):
            ops.append(Op(f"~ {kind} {name}", *update(name, value, have[name])))
    for name, value in have.items():
        if name not in want:
            ops.append(Op(f"- {kind} {name}", *delete(name, value)))
    return ops


def diff_labels(repo: str, want: dict[str, dict], have: dict[str, dict]) -> list[Op]:
    def norm(label: dict) -> tuple[str, str]:
        return (label["color"].lower(), label.get("description") or "")

    def quote(name: str) -> str:
        return urllib.parse.quote(name, safe="")

    return diff_named(
        "ラベル",
        want,
        have,
        create=lambda n, v: ("POST", f"repos/{repo}/labels", {"name": n, **v}),
        update=lambda n, v, h: ("PATCH", f"repos/{repo}/labels/{quote(n)}", v),
        delete=lambda n, h: ("DELETE", f"repos/{repo}/labels/{quote(n)}"),
        same=lambda w, h: norm(w) == norm(h),
    )


def diff_variables(repo: str, want: dict[str, str], have: dict[str, str]) -> list[Op]:
    return diff_named(
        "リポジトリ変数",
        want,
        have,
        create=lambda n, v: ("POST", f"repos/{repo}/actions/variables", {"name": n, "value": v}),
        update=lambda n, v, h: ("PATCH", f"repos/{repo}/actions/variables/{n}", {"name": n, "value": v}),
        delete=lambda n, h: ("DELETE", f"repos/{repo}/actions/variables/{n}"),
    )


def diff_rulesets(repo: str, want: dict[str, dict], have: dict[str, dict]) -> list[Op]:
    """have は名前から、取得した ruleset（id を含む）への対応。"""
    return diff_named(
        "ruleset",
        want,
        have,
        create=lambda n, v: ("POST", f"repos/{repo}/rulesets", v),
        update=lambda n, v, h: ("PUT", f"repos/{repo}/rulesets/{h['id']}", v),
        delete=lambda n, h: ("DELETE", f"repos/{repo}/rulesets/{h['id']}"),
        same=same_ruleset,
    )


def same_ruleset(want: dict, have: dict) -> bool:
    """規則は type で対応を取る。GitHub が足す既定値（required_reviewers: [] など）は問わない。"""

    def rules(ruleset: dict) -> dict[str, dict]:
        return {rule["type"]: rule for rule in ruleset.get("rules", [])}

    def actors(ruleset: dict) -> list[tuple]:
        found = ruleset.get("bypass_actors", [])
        return sorted((a["actor_id"], a["actor_type"], a["bypass_mode"]) for a in found)

    plain = {k: v for k, v in want.items() if k not in ("rules", "bypass_actors")}
    have_rules = rules(have)
    return (
        is_subset(plain, have)
        and actors(want) == actors(have)
        and rules(want).keys() == have_rules.keys()
        and all(is_subset(rule, have_rules[t]) for t, rule in rules(want).items())
    )


def diff_teams(org: str, want: list[str], have: list[str]) -> list[Op]:
    return diff_named(
        "組織の team",
        {name: None for name in want},
        {name: None for name in have},
        create=lambda n, v: ("POST", f"orgs/{org}/teams", {"name": n, "privacy": "closed"}),
        update=lambda n, v, h: ("GET", f"orgs/{org}/teams/{n}"),  # 中身は扱わないので、変わることはない
        delete=lambda n, h: ("DELETE", f"orgs/{org}/teams/{n}"),
    )


def diff_environment(repo: str, name: str, want: dict, have: dict | None, policies: list[str]) -> list[Op]:
    """have は取得した environment。無ければ None。policies は今の、使えるブランチの名前。"""
    base = f"repos/{repo}/environments/{name}"
    body = {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
    ops = []
    if have is None:
        ops.append(Op(f"+ environment {name}", "PUT", base, body))
    elif not is_subset(body["deployment_branch_policy"], have.get("deployment_branch_policy") or {}):
        ops.append(Op(f"~ environment {name}（使えるブランチを名前で決める）", "PUT", base, body))
    for branch in want["branches"]:
        if branch not in policies:
            ops.append(
                Op(
                    f"+ environment {name} を使えるブランチ {branch}",
                    "POST",
                    f"{base}/deployment-branch-policies",
                    {"name": branch, "type": "branch"},
                )
            )
    return ops


# ここから下は、今の状態の取得と、全体のまとめ。


def resolve_ruleset(path: Path) -> dict:
    """ruleset のファイルを読む。bypass_actors の app（App の名前）を、App の ID に置き換える。"""
    ruleset = json.loads(path.read_text())
    actors = []
    for actor in ruleset.get("bypass_actors", []):
        if "app" in actor:
            actor = dict(actor)
            slug = actor.pop("app")
            try:
                actor["actor_id"] = gh("GET", f"apps/{slug}")["id"]
            except GhError as error:
                if not error.not_found:
                    raise
                # App を作る前でも、保護は先に入れる。App を作ったあとで、もう一度 apply する。
                print(f"! App {slug} がまだありません。{ruleset['name']} は対象から外す主体なしで扱います")
                continue
        actors.append(actor)
    ruleset["bypass_actors"] = actors
    return ruleset


def plan(repo: str, settings: dict) -> tuple[list[Op], list[str]]:
    """操作の一覧と、手で行う作業の一覧を返す。"""
    org = repo.split("/")[0]
    ops: list[Op] = []
    manual: list[str] = []

    info = gh("GET", f"repos/{repo}")
    ops += diff_fields("リポジトリの設定", "PATCH", f"repos/{repo}", settings["repository"], info)

    security = settings["security"]
    ops += diff_switch(
        "Dependabot alerts",
        f"repos/{repo}/vulnerability-alerts",
        security["vulnerability_alerts"],
        exists(f"repos/{repo}/vulnerability-alerts"),
    )
    ops += diff_switch(
        "Dependabot のセキュリティアップデート",
        f"repos/{repo}/automated-security-fixes",
        security["automated_security_fixes"],
        gh("GET", f"repos/{repo}/automated-security-fixes")["enabled"],
    )
    analysis = {k: v for k, v in security.items() if k.startswith("secret_scanning")}
    ops += diff_security_and_analysis(repo, analysis, info.get("security_and_analysis") or {})

    actions = settings["actions"]
    want = {k: v for k, v in actions.items() if k != "workflow"}
    path = f"repos/{repo}/actions/permissions"
    ops += diff_fields("Actions の権限", "PUT", path, want, gh("GET", path))
    path = f"repos/{repo}/actions/permissions/workflow"
    ops += diff_fields("workflow の権限", "PUT", path, actions["workflow"], gh("GET", path))

    organization = settings["organization"]
    path = f"orgs/{org}/actions/permissions/workflow"
    ops += diff_fields("組織の workflow の権限", "PUT", path, organization["actions_workflow"], gh("GET", path))
    teams = [team["slug"] for team in gh("GET", f"orgs/{org}/teams", paginate=True)]
    ops += diff_teams(org, organization["teams"], teams)

    existing = {env["name"] for env in gh("GET", f"repos/{repo}/environments")["environments"]}
    for name, want in settings["environments"].items():
        base = f"repos/{repo}/environments/{name}"
        have = gh("GET", base) if name in existing else None
        policies = []
        if have is not None:
            found = gh("GET", f"{base}/deployment-branch-policies")["branch_policies"]
            policies = [policy["name"] for policy in found]
            variables = {v["name"] for v in gh("GET", f"{base}/variables")["variables"]}
            secrets = {s["name"] for s in gh("GET", f"{base}/secrets")["secrets"]}
        else:
            variables = secrets = set()
        ops += diff_environment(repo, name, want, have, policies)
        for variable in want.get("variables", []):
            if variable not in variables:
                manual.append(
                    f"environment {name} に変数 {variable} がありません。docs/github-app.md の手順で登録してください"
                )
        for secret in want.get("secrets", []):
            if secret not in secrets:
                manual.append(
                    f"environment {name} に secret {secret} がありません。docs/github-app.md の手順で登録してください"
                )
    for name in sorted(existing - settings["environments"].keys()):
        manual.append(
            f"environment {name} は settings.json にありません。消すと中の secret も消えるので、自動では消しません"
        )

    variables = gh("GET", f"repos/{repo}/actions/variables")["variables"]
    ops += diff_variables(repo, settings["variables"], {v["name"]: v["value"] for v in variables})

    labels = gh("GET", f"repos/{repo}/labels", paginate=True)
    have_labels = {label["name"]: label for label in labels}
    ops += diff_labels(repo, settings["labels"], have_labels)

    want_rulesets = {}
    for file in settings["rulesets"]:
        ruleset = resolve_ruleset(HERE / file)
        want_rulesets[ruleset["name"]] = ruleset
    have_rulesets = {}
    for summary in gh("GET", f"repos/{repo}/rulesets?includes_parents=false", paginate=True):
        have_rulesets[summary["name"]] = gh("GET", f"repos/{repo}/rulesets/{summary['id']}")
    ops += diff_rulesets(repo, want_rulesets, have_rulesets)

    return ops, manual


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("plan", "apply"):
        print("usage: settings.py plan|apply <owner>/<repo>", file=sys.stderr)
        return 1
    mode, repo = sys.argv[1], sys.argv[2]
    settings = json.loads(SETTINGS.read_text())
    ops, manual = plan(repo, settings)
    for op in ops:
        print(op.summary)
    for note in manual:
        print(f"! {note}")
    if not ops:
        print(f"{repo} の設定は settings.json と同じです")
    if mode == "plan":
        return 2 if ops or manual else 0
    for op in ops:
        gh(op.method, op.path, op.body)
    if ops:
        print(f"{len(ops)} 件を反映しました")
    return 1 if manual else 0


if __name__ == "__main__":
    sys.exit(main())
