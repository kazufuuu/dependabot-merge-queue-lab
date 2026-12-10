#!/usr/bin/env python3
"""GitHub の設定を、settings.json に書いた状態に合わせる。

使い方: .github/repo-settings/settings.py plan|apply <owner>/<repo>

- plan: 今の設定と settings.json の差を表示する。GitHub からは読むだけで、何も変えない。
  差があるか、手で行う作業があれば、終了コード 2 を返す
- apply: 差を反映する。settings.json に書いていないラベル、変数、ruleset は消す。
  ruleset を最初に反映する。ほかの操作が失敗しても残りを続け、失敗した操作を最後にまとめて表示する

表示の行の頭の記号は、次の意味を持つ。

  + ~ -  apply が反映する操作（足す、変える、消す）
  !      apply では変えられない食い違い。手で直す。plan も apply も、これがあると 0 以外で終わる
  ?      今の認証では読めず、確かめられなかった項目。画面で確かめる。終了コードには効かない

apply が反映するもの: リポジトリの設定、セキュリティの機能、Actions の権限、組織の Actions の権限と
メンバーの基本の権限、environment、リポジトリ変数、ラベル、ruleset。
組織の設定は、組織の全リポジトリに効く。個人のリポジトリでは、組織の項目を飛ばす。

読んで比べるだけのもの（! で知らせる）: GitHub App とそのインストール、environment の変数と secret の名前、
settings.json の checks に書いた項目（visibility、collaborator、deploy key など）。
値を置けないもの（secret）と、API では変えられないもの（App の権限など）と、
変えると取り返しの付かないもの（visibility など）を、ここに入れている。
environment は消さない。消すと中の secret も消えるため、settings.json に無いものは表示だけにする。

Python の標準ライブラリと gh だけで動く。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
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


@dataclass
class Plan:
    """plan の結果。ops は apply が呼ぶ操作、manual は手で行う作業、unread は読めなかった項目。"""

    ops: list[Op] = field(default_factory=list)
    manual: list[str] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)


class GhError(RuntimeError):
    def __init__(self, path: str, stderr: str):
        super().__init__(f"gh api {path}: {stderr.strip()}")
        self.not_found = "HTTP 404" in stderr
        self.forbidden = "HTTP 403" in stderr or "HTTP 401" in stderr


def gh(method: str, path: str, body: Any = None, paginate: bool = False) -> Any:
    args = ["gh", "api", "-X", method, path]
    if paginate:
        args += ["--paginate", "--slurp"]
    if body is not None:
        args += ["--input", "-"]
    # 読むだけの GET は、GitHub の一時的な誤り（HTTP 5xx）のときに 2 回までやり直す。
    for attempt in range(3 if method == "GET" else 1):
        result = subprocess.run(
            args,
            input=json.dumps(body) if body is not None else None,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0 or not re.search(r"HTTP 5\d\d", result.stderr):
            break
        time.sleep(2 * (attempt + 1))
    if result.returncode != 0:
        raise GhError(path, result.stderr)
    if not result.stdout.strip():
        return None
    data = json.loads(result.stdout)
    if not paginate:
        return data
    # --slurp はページを配列に並べる。ページが配列ならつなぐ。
    # {"variables": [...]} のように包まれたページなら、中の配列をつないで 1 つのオブジェクトにする。
    if all(isinstance(page, list) for page in data):
        return [item for page in data for item in page]
    merged = dict(data[0])
    for page in data[1:]:
        for key, value in page.items():
            if isinstance(value, list):
                merged[key] = merged.get(key, []) + value
    return merged


def get_or_none(path: str, paginate: bool = False) -> Any:
    """GET する。404 なら None を返す。"""
    try:
        return gh("GET", path, paginate=paginate)
    except GhError as error:
        if error.not_found:
            return None
        raise


def exists(path: str) -> bool:
    try:
        gh("GET", path)
    except GhError as error:
        if error.not_found:
            return False
        raise
    return True


# この先の diff_* は、取得した今の状態と、settings.json の内容から、操作の一覧を作る。GitHub は呼ばない。


def differences(want: Any, have: Any, prefix: str = "") -> list[str]:
    """want と have の違う場所を、a.b.c の形で返す。一方にだけある鍵も、違いに数える。"""
    if isinstance(want, dict) and isinstance(have, dict):
        found = []
        for key in sorted(want.keys() | have.keys()):
            where = f"{prefix}.{key}" if prefix else str(key)
            if key not in want:
                found.append(f"{where}（GitHub にだけある）")
            elif key not in have:
                found.append(f"{where}（GitHub に無い）")
            else:
                found += differences(want[key], have[key], where)
        return found
    return [] if want == have else [prefix or "(全体)"]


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
    detail: callable = lambda w, h: "",
) -> list[Op]:
    """名前で対応を取る集まり（ラベル、変数、ruleset）の差。"""
    ops = []
    for name, value in want.items():
        if name not in have:
            ops.append(Op(f"+ {kind} {name}", *create(name, value)))
        elif not same(value, have[name]):
            ops.append(Op(f"~ {kind} {name}{detail(value, have[name])}", *update(name, value, have[name])))
    for name, value in have.items():
        if name not in want:
            ops.append(Op(f"- {kind} {name}", *delete(name, value)))
    return ops


def diff_labels(repo: str, want: dict[str, dict], have: dict[str, dict]) -> list[Op]:
    """ラベルの名前は大文字と小文字を区別しないので、casefold した名前で対応を取る。"""

    def norm(label: dict) -> tuple[str, str]:
        return (label["color"].lower(), label.get("description") or "")

    def quote(name: str) -> str:
        return urllib.parse.quote(name, safe="")

    # 値に元の名前を添えておき、API の path と本文には元の名前を使う。
    want = {n.casefold(): {**v, "name": n} for n, v in want.items()}
    have = {n.casefold(): {**v, "name": n} for n, v in have.items()}
    return diff_named(
        "ラベル",
        want,
        have,
        create=lambda n, v: ("POST", f"repos/{repo}/labels", v),
        update=lambda n, v, h: ("PATCH", f"repos/{repo}/labels/{quote(h['name'])}", without_name(v)),
        delete=lambda n, h: ("DELETE", f"repos/{repo}/labels/{quote(h['name'])}"),
        same=lambda w, h: norm(w) == norm(h),
    )


def without_name(label: dict) -> dict:
    return {k: v for k, v in label.items() if k != "name"}


def diff_variables(repo: str, want: dict[str, str], have: dict[str, str]) -> list[Op]:
    """GitHub は変数の名前を大文字にして持つので、大文字に揃えてから比べる。"""
    return diff_named(
        "リポジトリ変数",
        {n.upper(): v for n, v in want.items()},
        {n.upper(): v for n, v in have.items()},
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
        detail=lambda w, h: f"（{', '.join(differences(comparable_ruleset(w), comparable_ruleset(h)))}）",
    )


# ruleset のうち、比べる項目。id、source、作成日時、current_user_can_bypass などは、GitHub が付ける情報なので比べない。
RULESET_KEYS = ("name", "target", "enforcement", "conditions", "rules", "bypass_actors")


def comparable_ruleset(ruleset: dict) -> dict:
    """比べる形に直す。規則は type で、免除する相手は (ID, 種類) で並べる。

    規則の引数は、GitHub が返すものを全部比べる。ruleset のファイルにも、全部を書いておく。
    GitHub が引数を新しく足したときは、ここで差が出るので、ファイルに書き足す。
    """
    data = {key: ruleset.get(key) for key in RULESET_KEYS}
    data["rules"] = {rule["type"]: rule for rule in ruleset.get("rules", [])}
    data["bypass_actors"] = {
        f"{a['actor_type']}:{a.get('actor_id')}": a["bypass_mode"] for a in ruleset.get("bypass_actors", [])
    }
    return data


def same_ruleset(want: dict, have: dict) -> bool:
    return comparable_ruleset(want) == comparable_ruleset(have)


def environment_body(want: dict) -> dict:
    """environment を作るときと変えるときに送る本文。"""
    return {
        "wait_timer": want.get("wait_timer", 0),
        "reviewers": want.get("reviewers", []),
        "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
    }


def environment_state(have: dict) -> dict:
    """取得した environment を、environment_body と同じ形に直す。"""
    rules = {rule["type"]: rule for rule in have.get("protection_rules") or []}
    reviewers = (rules.get("required_reviewers") or {}).get("reviewers") or []
    return {
        "wait_timer": (rules.get("wait_timer") or {}).get("wait_timer", 0),
        "reviewers": [{"type": r["type"], "id": r["reviewer"]["id"]} for r in reviewers],
        "deployment_branch_policy": have.get("deployment_branch_policy"),
    }


def diff_environment(repo: str, name: str, want: dict, have: dict | None, policies: list[dict]) -> list[Op]:
    """have は取得した environment。無ければ None。

    policies は今の、使えるブランチ（id、name、type を持つ）。(name, type) の組で比べ、
    settings.json に無いものは消す。settings.json の branches は、type が branch のものとして扱う。
    """
    base = f"repos/{repo}/environments/{name}"
    body = environment_body(want)
    ops = []
    if have is None:
        ops.append(Op(f"+ environment {name}", "PUT", base, body))
    else:
        found = differences(body, environment_state(have))
        if found:
            ops.append(Op(f"~ environment {name}（{', '.join(found)}）", "PUT", base, body))
    current = {(policy["name"], policy["type"]) for policy in policies}
    for branch in want["branches"]:
        if (branch, "branch") not in current:
            ops.append(
                Op(
                    f"+ environment {name} を使えるブランチ {branch}",
                    "POST",
                    f"{base}/deployment-branch-policies",
                    {"name": branch, "type": "branch"},
                )
            )
    for policy in policies:
        if policy["type"] != "branch" or policy["name"] not in want["branches"]:
            ops.append(
                Op(
                    f"- environment {name} を使える {policy['type']} {policy['name']}",
                    "DELETE",
                    f"{base}/deployment-branch-policies/{policy['id']}",
                )
            )
    return ops


def check_admin_bypass(name: str, want: dict, have: dict | None) -> list[str]:
    """管理者の免除（can_admins_bypass）を比べる。

    GET の応答にはあるが、PUT の本文の引数として公式の文書に載っていないので、apply では変えない。
    """
    if have is None or "can_admins_bypass" not in want or have.get("can_admins_bypass") == want["can_admins_bypass"]:
        return []
    note = (
        f"environment {name} の can_admins_bypass が {have.get('can_admins_bypass')} です。"
        f"environment の画面の Allow administrators to bypass configured protection rules を"
        f" {want['can_admins_bypass']} に合わせてください"
    )
    return [note]


def diff_names(kind: str, want: list[str], have: list[str], how: str) -> list[str]:
    """名前だけを比べる（secret など）。手で行う作業の一覧を返す。"""
    want_set = {n.upper() for n in want}
    have_set = {n.upper() for n in have}
    notes = [f"{kind} {n} がありません。{how}" for n in sorted(want_set - have_set)]
    notes += [f"{kind} {n} は settings.json にありません。要らなければ画面で消してください" for n in sorted(have_set - want_set)]
    return notes


def diff_checks(want: dict, have: dict) -> list[str]:
    """checks の項目を比べる。apply では変えないので、違いは手で行う作業として返す。

    have に無い項目は、読めなかったものとして呼び出し側が扱う。ここでは比べない。
    """
    notes = []
    for key, value in want.items():
        if key not in have:
            continue
        found = differences(value, have[key], f"checks.{key}")
        if found:
            now = json.dumps(have[key], ensure_ascii=False)
            notes.append(f"{', '.join(found)} が GitHub と違います。今の値: {now}")
    return notes


def diff_app(
    want: dict,
    app: dict | None,
    installation: dict | None,
    app_id_variable: str | None,
    installation_readable: bool = True,
) -> list[str]:
    """GitHub App とインストールを比べる。App の権限は API では変えられないので、手で行う作業として返す。

    app は GET apps/{slug} の結果、installation は組織のインストールの一覧から選んだもの。無ければ None。
    app_id_variable は environment の変数に登録された App の ID。
    installation_readable が False なら（個人のリポジトリなど）、インストールは比べない。
    """
    slug = want["slug"]
    if app is None:
        return [f"App {slug} がありません。docs/github-app.md の手順で作ってください"]
    notes = []
    screen = "App の設定画面の Permissions & events で直し、インストールの側で変更を承認してください"
    if app.get("permissions") != want["permissions"]:
        found = ", ".join(differences(want["permissions"], app.get("permissions") or {}))
        notes.append(f"App {slug} の権限が違います（{found}）。{screen}")
    if sorted(app.get("events") or []) != sorted(want["events"]):
        notes.append(f"App {slug} の購読するイベントが違います（{app.get('events')}）。{screen}")
    if app_id_variable is not None and app_id_variable != str(app["id"]):
        notes.append(
            f"environment {want['environment']} の変数 {want['id_variable']} が {app_id_variable} で、"
            f"App {slug} の ID {app['id']} と違います"
        )
    if not installation_readable:
        return notes
    if installation is None:
        notes.append(f"App {slug} がインストールされていません。docs/github-app.md の手順でインストールしてください")
        return notes
    if installation.get("permissions") != want["permissions"]:
        found = ", ".join(differences(want["permissions"], installation.get("permissions") or {}))
        notes.append(
            f"App {slug} のインストールの権限が違います（{found}）。"
            "組織の Settings、GitHub Apps の Configure で、権限の変更を承認してください"
        )
    if sorted(installation.get("events") or []) != sorted(want["events"]):
        notes.append(f"App {slug} のインストールのイベントが違います（{installation.get('events')}）")
    selection = want["installation"]["repository_selection"]
    if installation.get("repository_selection") != selection:
        notes.append(
            f"App {slug} のインストール先が {installation.get('repository_selection')} です。"
            f"{selection}（Only select repositories）にしてください"
        )
    if installation.get("suspended_at"):
        notes.append(f"App {slug} のインストールが止められています（{installation['suspended_at']}）")
    return notes


# ここから下は、今の状態の取得と、全体のまとめ。


def resolve_ruleset(path: Path, app_ids: dict[str, int | None], have: dict | None, result: Plan) -> dict:
    """ruleset のファイルを読む。bypass_actors の app（App の名前）を、App の ID に置き換える。

    app_ids は App の名前から ID への対応。App が無いか読めなければ None。have は同じ名前の今の ruleset。
    App を読めず、今の ruleset に免除があるときは、今の免除をそのまま使う（免除を消さない）。
    """
    ruleset = json.loads(path.read_text())
    actors = []
    for actor in ruleset.get("bypass_actors", []):
        if "app" in actor:
            actor = dict(actor)
            slug = actor.pop("app")
            if slug not in app_ids:
                app_ids[slug] = (get_or_none(f"apps/{slug}") or {}).get("id")
            if app_ids[slug] is None:
                kept = [a for a in (have or {}).get("bypass_actors", []) if a["actor_type"] == actor["actor_type"]]
                if kept:
                    # 今の ruleset に同じ種類の免除がある。App を読めないトークンで反映すると免除が消えるので、
                    # 今の免除をそのまま使う。ほかの項目（無効にした enforcement など）は、ファイルのとおりに戻す。
                    result.manual.append(
                        f"App {slug} を読めないので、ruleset {ruleset['name']} の免除する相手は、今のまま残します。"
                        "App を読めるトークン（App を持つ組織の所有者）で、もう一度動かしてください"
                    )
                    actors += [{key: a.get(key) for key in ("actor_id", "actor_type", "bypass_mode")} for a in kept]
                    continue
                # App を作る前でも、保護は先に入れる。App を作ったあとで、もう一度 apply する。
                result.manual.append(
                    f"App {slug} が無いか読めないので、ruleset {ruleset['name']} は免除する相手なしで扱います。"
                    "App を作ったあとで、もう一度 apply してください"
                )
                continue
            actor["actor_id"] = app_ids[slug]
        actors.append(actor)
    ruleset["bypass_actors"] = actors
    return ruleset


def read_checks(repo: str, owner: str, is_org: bool, info: dict, want: dict, result: Plan) -> dict:
    """checks に書いた項目の、今の値を読む。

    info は GET repos/{repo} の結果。読めない項目（HTTP 403）は result.unread に書き、返す値には入れない。
    """
    have: dict[str, Any] = {"repository": {k: info.get(k) for k in want.get("repository", {})}}

    def read(key: str, how: str, where: str, read_value: callable) -> None:
        if key not in want:
            return
        try:
            have[key] = read_value()
        except GhError as error:
            if not error.forbidden:
                raise
            result.unread.append(f"checks.{key} は、今のトークンでは読めません（{how}）。{where}で確かめてください")

    def protected() -> list[str]:
        # main は ruleset で守る。古い branch protection が残っていれば、二重の規則になるので知らせる。
        branches = gh("GET", f"repos/{repo}/branches?protected=true", paginate=True)
        quote = urllib.parse.quote
        return [b["name"] for b in branches if get_or_none(f"repos/{repo}/branches/{quote(b['name'])}/protection")]

    def names(path: str, key: str) -> list[str]:
        return [s["name"] for s in gh("GET", path, paginate=True)[key]]

    def codeowners() -> list[str]:
        errors = (get_or_none(f"repos/{repo}/codeowners/errors") or {}).get("errors", [])
        return [f"{e.get('path')}:{e.get('line')} {e.get('message')}" for e in errors]

    def organization() -> dict:
        org = gh("GET", f"orgs/{owner}")
        return {
            "plan": (org.get("plan") or {}).get("name"),
            "two_factor_requirement_enabled": org.get("two_factor_requirement_enabled"),
        }

    def packages() -> dict:
        found = {}
        for name in want["packages"]:
            base = f"orgs/{owner}" if is_org else f"users/{owner}"
            package = get_or_none(f"{base}/packages/container/{urllib.parse.quote(name, safe='')}")
            found[name] = package and {
                "visibility": package.get("visibility"),
                "repository": (package.get("repository") or {}).get("name"),
            }
        return found

    admin = "リポジトリの管理者の権限が要る"
    settings = "リポジトリの Settings の"
    read("branch_protection", admin, f"{settings} Branches ", protected)
    read(
        "collaborators",
        admin,
        f"{settings} Collaborators and teams ",
        lambda: {c["login"]: c["role_name"] for c in gh("GET", f"repos/{repo}/collaborators?affiliation=all", paginate=True)},
    )
    read("deploy_keys", admin, f"{settings} Deploy keys ", lambda: [k["title"] for k in gh("GET", f"repos/{repo}/keys", paginate=True)])
    read("webhooks", admin, f"{settings} Webhooks ", lambda: [h["config"].get("url") for h in gh("GET", f"repos/{repo}/hooks", paginate=True)])
    read("actions_secrets", admin, f"{settings} Secrets and variables ", lambda: names(f"repos/{repo}/actions/secrets", "secrets"))
    read("dependabot_secrets", admin, f"{settings} Secrets and variables ", lambda: names(f"repos/{repo}/dependabot/secrets", "secrets"))
    read("codeowners_errors", admin, "リポジトリの CODEOWNERS のファイルの画面", codeowners)
    if is_org:
        read("organization", "組織の所有者の権限が要る", "組織の Settings ", organization)
    read("packages", "read:packages が要る", "リポジトリの Packages の画面", packages)
    return have


def find_installation(owner: str, slug: str) -> dict | None:
    found = gh("GET", f"orgs/{owner}/installations", paginate=True)["installations"]
    return next((i for i in found if i.get("app_slug") == slug), None)


def plan(repo: str, settings: dict) -> Plan:
    """操作の一覧と、手で行う作業の一覧と、読めなかった項目の一覧を返す。GitHub には GET だけを送る。"""
    owner = repo.split("/")[0]
    result = Plan()
    ops = result.ops
    manual = result.manual

    # ruleset を最初に置く。apply が途中で失敗しても、手で無効にした ruleset が先に有効へ戻る。
    app_ids: dict[str, int | None] = {}
    have_rulesets = {}
    for summary in gh("GET", f"repos/{repo}/rulesets?includes_parents=false", paginate=True):
        have_rulesets[summary["name"]] = gh("GET", f"repos/{repo}/rulesets/{summary['id']}")
    want_rulesets = {}
    for file in settings["rulesets"]:
        name = json.loads((HERE / file).read_text())["name"]
        ruleset = resolve_ruleset(HERE / file, app_ids, have_rulesets.get(name), result)
        want_rulesets[ruleset["name"]] = ruleset
    ops += diff_rulesets(repo, want_rulesets, have_rulesets)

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
        # Dependabot alerts が無効のときは 404 が返る。そのときは無効として扱う。
        (get_or_none(f"repos/{repo}/automated-security-fixes") or {"enabled": False})["enabled"],
    )
    for key, summary, path in (
        ("private_vulnerability_reporting", "脆弱性の非公開の報告", f"repos/{repo}/private-vulnerability-reporting"),
        ("immutable_releases", "immutable releases", f"repos/{repo}/immutable-releases"),
    ):
        if key in security:
            ops += diff_switch(summary, path, security[key], gh("GET", path)["enabled"])
    analysis = {k: v for k, v in security.items() if k.startswith("secret_scanning")}
    ops += diff_security_and_analysis(repo, analysis, info.get("security_and_analysis") or {})

    actions = settings["actions"]
    want = {k: actions[k] for k in ("enabled", "allowed_actions", "sha_pinning_required") if k in actions}
    path = f"repos/{repo}/actions/permissions"
    ops += diff_fields("Actions の権限", "PUT", path, want, gh("GET", path))
    path = f"repos/{repo}/actions/permissions/workflow"
    ops += diff_fields("workflow の権限", "PUT", path, actions["workflow"], gh("GET", path))
    if "fork_pr_approval_policy" in actions:
        path = f"repos/{repo}/actions/permissions/fork-pr-contributor-approval"
        want = {"approval_policy": actions["fork_pr_approval_policy"]}
        ops += diff_fields("fork の PR の workflow の承認", "PUT", path, want, gh("GET", path))
    if "retention_days" in actions:
        path = f"repos/{repo}/actions/permissions/artifact-and-log-retention"
        want = {"days": actions["retention_days"]}
        ops += diff_fields("artifact とログの保持日数", "PUT", path, want, gh("GET", path))

    is_org = gh("GET", f"users/{owner}").get("type") == "Organization"
    if not is_org:
        # 個人のリポジトリには組織が無い。組織の項目と、組織のインストールの一覧は飛ばす。
        result.unread.append(f"{owner} は組織ではないので、組織の設定と App のインストールは比べません")
    else:
        org = settings["organization"]
        if "actions" in org:
            path = f"orgs/{owner}/actions/permissions"
            ops += diff_fields("組織の Actions の権限", "PUT", path, org["actions"], gh("GET", path))
        path = f"orgs/{owner}/actions/permissions/workflow"
        ops += diff_fields("組織の workflow の権限", "PUT", path, org["actions_workflow"], gh("GET", path))
        if "settings" in org:
            path = f"orgs/{owner}"
            ops += diff_fields("組織の設定", "PATCH", path, org["settings"], gh("GET", path))

    found = gh("GET", f"repos/{repo}/environments", paginate=True)["environments"]
    existing = {env["name"] for env in found}
    env_variables: dict[str, dict[str, str]] = {}
    for name, want in settings["environments"].items():
        base = f"repos/{repo}/environments/{name}"
        have = gh("GET", base) if name in existing else None
        policies = []
        variables: dict[str, str] = {}
        secrets: list[str] = []
        if have is not None:
            policies = gh("GET", f"{base}/deployment-branch-policies", paginate=True)["branch_policies"]
            variables = {v["name"]: v["value"] for v in gh("GET", f"{base}/variables", paginate=True)["variables"]}
            secrets = [s["name"] for s in gh("GET", f"{base}/secrets", paginate=True)["secrets"]]
        env_variables[name] = variables
        ops += diff_environment(repo, name, want, have, policies)
        manual += check_admin_bypass(name, want, have)
        how = "docs/github-app.md の手順で登録してください"
        manual += diff_names(f"environment {name} の変数", want.get("variables", []), list(variables), how)
        manual += diff_names(f"environment {name} の secret", want.get("secrets", []), secrets, how)
    for name in sorted(existing - settings["environments"].keys()):
        manual.append(
            f"environment {name} は settings.json にありません。消すと中の secret も消えるので、自動では消しません"
        )

    variables = gh("GET", f"repos/{repo}/actions/variables", paginate=True)["variables"]
    ops += diff_variables(repo, settings["variables"], {v["name"]: v["value"] for v in variables})

    labels = gh("GET", f"repos/{repo}/labels", paginate=True)
    have_labels = {label["name"]: label for label in labels}
    ops += diff_labels(repo, settings["labels"], have_labels)

    if "app" in settings:
        want_app = settings["app"]
        app = get_or_none(f"apps/{want_app['slug']}")
        installation = None
        readable = is_org
        if is_org and app:
            try:
                installation = find_installation(owner, want_app["slug"])
            except GhError as error:
                if not error.forbidden:
                    raise
                readable = False
                result.unread.append(
                    f"App {want_app['slug']} のインストールは、今のトークンでは読めません（組織の所有者の権限が要る）。"
                    "組織の Settings、GitHub Apps で確かめてください"
                )
        variable = env_variables.get(want_app["environment"], {}).get(want_app["id_variable"])
        manual += diff_app(want_app, app, installation, variable, installation_readable=readable)
        result.unread.append(
            f"App {want_app['slug']} が公開でないこと（public: {json.dumps(want_app['public'])}）と、"
            f"Webhook が有効でないこと（webhook_active: {json.dumps(want_app['webhook_active'])}）は、"
            "App の秘密鍵が無いと読めません。App の設定画面の General と Advanced で確かめてください"
        )
        if installation is not None:
            repositories = ", ".join(want_app["installation"]["repositories"])
            result.unread.append(
                f"App {want_app['slug']} のインストール先のリポジトリ（{repositories}）は、App の秘密鍵が無いと読めません。"
                "組織の Settings、GitHub Apps の Configure で確かめてください"
            )

    if "checks" in settings:
        have_checks = read_checks(repo, owner, is_org, info, settings["checks"], result)
        manual += diff_checks(settings["checks"], have_checks)

    return result


def apply(ops: list[Op]) -> list[tuple[Op, GhError]]:
    """操作を順に呼ぶ。失敗しても残りを続け、失敗した操作とその誤りを返す。

    どれかが失敗したあとは、消す操作を呼ばない。作り直しの途中で作成が失敗したのに、
    古いほう（ruleset など）だけが消えるのを防ぐ。
    """
    failed = []
    for op in ops:
        if failed and op.method == "DELETE":
            failed.append((op, GhError(op.path, "先の操作が失敗したので、消さずに残しました")))
            continue
        try:
            gh(op.method, op.path, op.body)
        except GhError as error:
            failed.append((op, error))
    return failed


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("plan", "apply"):
        print("usage: settings.py plan|apply <owner>/<repo>", file=sys.stderr)
        return 1
    mode, repo = sys.argv[1], sys.argv[2]
    settings = json.loads(SETTINGS.read_text())
    result = plan(repo, settings)
    for op in result.ops:
        print(op.summary)
    for note in result.manual:
        print(f"! {note}")
    for note in result.unread:
        print(f"? {note}")
    if not result.ops and not result.manual:
        print(f"{repo} の設定は settings.json と同じです")
    if mode == "plan":
        return 2 if result.ops or result.manual else 0
    failed = apply(result.ops)
    if result.ops:
        print(f"{len(result.ops) - len(failed)} 件を反映しました")
    for op, error in failed:
        print(f"! 失敗しました: {op.summary}: {error}")
    return 1 if result.manual or failed else 0


if __name__ == "__main__":
    sys.exit(main())
