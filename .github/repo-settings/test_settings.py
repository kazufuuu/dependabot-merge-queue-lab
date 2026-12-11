import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import settings

HERE = Path(__file__).resolve().parent
POLICY = HERE.parent / "scripts" / "policy.json"
REPO = "o/r"


def ruleset(**overrides) -> dict:
    data = {
        "name": "main",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {"type": "deletion"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": 1}},
        ],
    }
    return {**data, **overrides}


def fetched(want: dict, **extra) -> dict:
    """GitHub が返す形。id や作成日時など、GitHub が付ける情報が足される。"""
    data = json.loads(json.dumps(want))
    data.update(
        {
            "id": 7,
            "node_id": "x",
            "source": REPO,
            "source_type": "Repository",
            "created_at": "2026-01-01T00:00:00Z",
            "current_user_can_bypass": "never",
            "_links": {},
            **extra,
        }
    )
    return data


class DifferencesTest(unittest.TestCase):
    def test_same_values_have_no_differences(self):
        self.assertEqual(settings.differences({"a": [1]}, {"a": [1]}), [])

    def test_nested_paths_are_named(self):
        found = settings.differences({"a": {"b": 1, "c": 2}}, {"a": {"b": 2, "d": 3}})
        self.assertEqual(found, ["a.b", "a.c（GitHub に無い）", "a.d（GitHub にだけある）"])


class RulesetTest(unittest.TestCase):
    def test_same_ruleset_has_no_ops(self):
        want = ruleset()
        self.assertEqual(settings.diff_rulesets(REPO, {"main": want}, {"main": fetched(want)}), [])

    def test_changed_parameter_is_updated_by_id(self):
        want = ruleset()
        have = fetched(want)
        have["rules"][1]["parameters"]["required_approving_review_count"] = 0
        [op] = settings.diff_rulesets(REPO, {"main": want}, {"main": have})
        self.assertEqual((op.method, op.path), ("PUT", "repos/o/r/rulesets/7"))

    def test_removed_rule_is_updated(self):
        want = ruleset()
        have = fetched(want)
        have["rules"].append({"type": "non_fast_forward"})
        self.assertEqual(len(settings.diff_rulesets(REPO, {"main": want}, {"main": have})), 1)

    def test_added_bypass_actor_is_updated(self):
        want = ruleset()
        have = fetched(want, bypass_actors=[{"actor_id": 1, "actor_type": "Integration", "bypass_mode": "always"}])
        self.assertEqual(len(settings.diff_rulesets(REPO, {"main": want}, {"main": have})), 1)

    def test_parameter_only_on_github_is_updated(self):
        # 画面で足した引数（ファイルに書いていない引数）も、差として出す。
        want = ruleset()
        have = fetched(want)
        have["rules"][1]["parameters"]["dismissal_restriction"] = {"enabled": True, "allowed_actors": []}
        [op] = settings.diff_rulesets(REPO, {"main": want}, {"main": have})
        self.assertIn("rules.pull_request.parameters.dismissal_restriction（GitHub にだけある）", op.summary)

    def test_bypass_actor_order_is_ignored(self):
        actors = [
            {"actor_id": 1, "actor_type": "Integration", "bypass_mode": "exempt"},
            {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"},
        ]
        want = ruleset(bypass_actors=actors)
        have = fetched(want, bypass_actors=list(reversed(actors)))
        self.assertEqual(settings.diff_rulesets(REPO, {"main": want}, {"main": have}), [])

    def test_changed_bypass_mode_is_updated(self):
        actor = {"actor_id": 1, "actor_type": "Integration", "bypass_mode": "exempt"}
        want = ruleset(bypass_actors=[actor])
        have = fetched(want, bypass_actors=[{**actor, "bypass_mode": "always"}])
        self.assertEqual(len(settings.diff_rulesets(REPO, {"main": want}, {"main": have})), 1)

    def test_undeclared_ruleset_is_deleted(self):
        have = {"old": fetched(ruleset(name="old"))}
        [op] = settings.diff_rulesets(REPO, {}, have)
        self.assertEqual((op.method, op.path), ("DELETE", "repos/o/r/rulesets/7"))

    def test_missing_ruleset_is_created(self):
        [op] = settings.diff_rulesets(REPO, {"main": ruleset()}, {})
        self.assertEqual((op.method, op.path), ("POST", "repos/o/r/rulesets"))


class NamedTest(unittest.TestCase):
    def test_label_color_case_is_ignored(self):
        want = {"bug": {"color": "d73a4a", "description": "x"}}
        have = {"bug": {"color": "D73A4A", "description": "x"}}
        self.assertEqual(settings.diff_labels(REPO, want, have), [])

    def test_label_name_is_quoted_in_path(self):
        want = {"python:uv": {"color": "000000", "description": "new"}}
        have = {"python:uv": {"color": "000000", "description": "old"}}
        [op] = settings.diff_labels(REPO, want, have)
        self.assertEqual(op.path, "repos/o/r/labels/python%3Auv")

    def test_undeclared_variable_is_deleted(self):
        [op] = settings.diff_variables(REPO, {}, {"OLD": "1"})
        self.assertEqual((op.method, op.path), ("DELETE", "repos/o/r/actions/variables/OLD"))

    def test_variable_name_case_is_ignored(self):
        self.assertEqual(settings.diff_variables(REPO, {"app_id": "1"}, {"APP_ID": "1"}), [])

    def test_label_name_case_is_ignored(self):
        want = {"Bug": {"color": "d73a4a", "description": "x"}}
        have = {"bug": {"name": "bug", "color": "d73a4a", "description": "x"}}
        self.assertEqual(settings.diff_labels(REPO, want, have), [])

    def test_label_update_uses_the_current_name(self):
        want = {"Bug": {"color": "d73a4a", "description": "new"}}
        have = {"bug": {"name": "bug", "color": "d73a4a", "description": "old"}}
        [op] = settings.diff_labels(REPO, want, have)
        self.assertEqual((op.method, op.path, op.body), ("PATCH", "repos/o/r/labels/bug", want["Bug"]))

    def test_missing_label_is_created_with_its_name(self):
        want = {"bug": {"color": "d73a4a", "description": "x"}}
        [op] = settings.diff_labels(REPO, want, {})
        self.assertEqual(op.body, {"name": "bug", "color": "d73a4a", "description": "x"})


class FieldsTest(unittest.TestCase):
    def test_only_changed_fields_are_shown(self):
        [op] = settings.diff_fields("x", "PATCH", "p", {"a": True, "b": False}, {"a": True, "b": True})
        self.assertIn("b: True → False", op.summary)

    def test_switch_off_uses_delete(self):
        [op] = settings.diff_switch("x", "p", False, True)
        self.assertEqual(op.method, "DELETE")

    def test_secret_scanning_sends_only_changes(self):
        have = {"secret_scanning": {"status": "disabled"}, "secret_scanning_push_protection": {"status": "enabled"}}
        want = {"secret_scanning": "enabled", "secret_scanning_push_protection": "enabled"}
        [op] = settings.diff_security_and_analysis(REPO, want, have)
        self.assertEqual(op.body, {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}})


def policy(name: str, type: str = "branch", id: int = 1) -> dict:
    """deployment-branch-policies の一覧の、1 件の形。"""
    return {"id": id, "node_id": "x", "name": name, "type": type}


ENVIRONMENT = {
    "can_admins_bypass": True,
    "protection_rules": [{"id": 1, "type": "branch_policy"}],
    "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
}


class EnvironmentTest(unittest.TestCase):
    def test_missing_environment_and_branch_are_created(self):
        ops = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, None, [])
        self.assertEqual([op.method for op in ops], ["PUT", "POST"])

    def test_existing_environment_has_no_ops(self):
        ops = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, ENVIRONMENT, [policy("main")])
        self.assertEqual(ops, [])

    def test_changed_admin_bypass_is_applied_with_the_other_values(self):
        # can_admins_bypass だけを変えるときも、PUT の本文に今の値（待ち時間、レビュアー、ブランチの制限）を入れる。
        have = {
            **ENVIRONMENT,
            "protection_rules": [
                {"type": "wait_timer", "wait_timer": 5},
                {"type": "required_reviewers", "reviewers": [{"type": "User", "reviewer": {"id": 3, "login": "a"}}]},
            ],
        }
        want = {"branches": [], "wait_timer": 5, "reviewers": [{"type": "User", "id": 3}], "can_admins_bypass": False}
        [op] = settings.diff_environment(REPO, "automerge", want, have, [])
        self.assertEqual((op.method, op.path), ("PUT", "repos/o/r/environments/automerge"))
        self.assertIn("can_admins_bypass", op.summary)
        self.assertEqual(
            op.body,
            {
                "wait_timer": 5,
                "reviewers": [{"type": "User", "id": 3}],
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True},
                "can_admins_bypass": False,
            },
        )

    def test_same_admin_bypass_has_no_ops(self):
        want = {"branches": ["main"], "can_admins_bypass": True}
        self.assertEqual(settings.diff_environment(REPO, "automerge", want, ENVIRONMENT, [policy("main")]), [])

    def test_admin_bypass_is_not_sent_unless_declared(self):
        # 宣言に無ければ、比べず、本文にも入れない。PUT が今の値を残す。
        have = {**ENVIRONMENT, "can_admins_bypass": False}
        want = {"branches": ["main"]}
        self.assertEqual(settings.diff_environment(REPO, "automerge", want, have, [policy("main")]), [])
        [op, _] = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, None, [])
        self.assertNotIn("can_admins_bypass", op.body)

    def test_new_environment_gets_declared_admin_bypass(self):
        want = {"branches": ["main"], "can_admins_bypass": False}
        [op, _] = settings.diff_environment(REPO, "automerge", want, None, [])
        self.assertIs(op.body["can_admins_bypass"], False)

    def test_wait_timer_and_reviewers_are_read_from_protection_rules(self):
        have = {
            **ENVIRONMENT,
            "protection_rules": [
                {"type": "wait_timer", "wait_timer": 5},
                {"type": "required_reviewers", "reviewers": [{"type": "User", "reviewer": {"id": 3, "login": "a"}}]},
            ],
        }
        want = {"branches": [], "wait_timer": 5, "reviewers": [{"type": "User", "id": 3}]}
        self.assertEqual(settings.diff_environment(REPO, "automerge", want, have, []), [])
        [op] = settings.diff_environment(REPO, "automerge", {"branches": []}, have, [])
        self.assertIn("wait_timer", op.summary)
        self.assertIn("reviewers", op.summary)

    def test_extra_branch_policy_is_deleted_by_id(self):
        policies = [policy("main"), policy("dependabot/*", id=9)]
        [op] = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, ENVIRONMENT, policies)
        path = "repos/o/r/environments/automerge/deployment-branch-policies/9"
        self.assertEqual((op.method, op.path), ("DELETE", path))

    def test_tag_policy_with_the_same_name_is_replaced(self):
        policies = [policy("main", type="tag", id=9)]
        ops = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, ENVIRONMENT, policies)
        self.assertEqual(
            [(op.method, op.body) for op in ops],
            [
                ("POST", {"name": "main", "type": "branch"}),
                ("DELETE", None),
            ],
        )


def gh_result(stdout: str = "", returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr=stderr)


class GhTest(unittest.TestCase):
    def test_wrapped_pages_are_joined(self):
        pages = [
            {"total_count": 3, "variables": [{"name": "A"}, {"name": "B"}]},
            {"total_count": 3, "variables": [{"name": "C"}]},
        ]
        with mock.patch("subprocess.run", return_value=gh_result(json.dumps(pages))):
            data = settings.gh("GET", "p", paginate=True)
        self.assertEqual([v["name"] for v in data["variables"]], ["A", "B", "C"])

    def test_list_pages_are_joined(self):
        with mock.patch("subprocess.run", return_value=gh_result(json.dumps([[1, 2], [3]]))):
            self.assertEqual(settings.gh("GET", "p", paginate=True), [1, 2, 3])


class ApplyTest(unittest.TestCase):
    def test_failed_op_does_not_stop_the_rest(self):
        ops = [settings.Op("a", "PUT", "a"), settings.Op("b", "PUT", "b"), settings.Op("c", "PUT", "c")]

        def run(method, path, body=None):
            if path == "b":
                raise settings.GhError(path, "HTTP 422")

        with mock.patch.object(settings, "gh", side_effect=run) as gh:
            failed = settings.apply(ops)
        self.assertEqual([call.args[1] for call in gh.call_args_list], ["a", "b", "c"])
        self.assertEqual([op.summary for op, _ in failed], ["b"])

    def test_delete_is_skipped_after_a_failure(self):
        ops = [settings.Op("+ new", "POST", "new"), settings.Op("- old", "DELETE", "old")]

        def run(method, path, body=None):
            if path == "new":
                raise settings.GhError(path, "HTTP 422")

        with mock.patch.object(settings, "gh", side_effect=run) as gh:
            failed = settings.apply(ops)
        self.assertEqual([call.args[1] for call in gh.call_args_list], ["new"])
        self.assertEqual([op.summary for op, _ in failed], ["+ new", "- old"])

    def test_delete_runs_when_nothing_failed(self):
        ops = [settings.Op("+ new", "POST", "new"), settings.Op("- old", "DELETE", "old")]
        with mock.patch.object(settings, "gh") as gh:
            self.assertEqual(settings.apply(ops), [])
        self.assertEqual([call.args[1] for call in gh.call_args_list], ["new", "old"])


PLAN_SETTINGS = {
    "repository": {},
    "security": {"vulnerability_alerts": True, "automated_security_fixes": True},
    "actions": {"enabled": True, "workflow": {"default_workflow_permissions": "read"}},
    "organization": {"actions_workflow": {"default_workflow_permissions": "read"}},
    "environments": {},
    "variables": {"NEW": "1"},
    "labels": {},
    "rulesets": [],
}

APP = {
    "slug": "bot",
    "description": "x",
    "public": False,
    "webhook_active": False,
    "permissions": {"contents": "write", "metadata": "read", "pull_requests": "write"},
    "events": [],
    "installation": {"repository_selection": "selected", "repositories": ["r"]},
    "environment": "automerge",
    "id_variable": "AUTOMERGE_APP_ID",
    "key_secret": "AUTOMERGE_APP_PRIVATE_KEY",
}


class PlanTest(unittest.TestCase):
    """GitHub の応答を差し替えて、plan 全体を動かす。"""

    def setUp(self):
        self.overrides: dict = {}

    def responses(self, path: str, org_found: bool = True):
        if path in self.overrides:
            value = self.overrides[path]
            if isinstance(value, Exception):
                raise value
            return value
        if path == "users/o":
            return {"type": "Organization" if org_found else "User"}
        if path.startswith("orgs/o/packages/"):
            raise settings.GhError(path, "gh: You need at least read:packages scope (HTTP 403)")
        if path == "orgs/o/installations":
            return {"installations": [{"app_slug": "bot", "permissions": APP["permissions"], "events": [],
                                       "repository_selection": "selected", "suspended_at": None}]}  # fmt: skip
        if path == "orgs/o":
            return {"plan": {"name": "free"}, "two_factor_requirement_enabled": False}
        if path.startswith("orgs/"):
            return {"default_workflow_permissions": "write"}
        if path.startswith("repos/o/r/rulesets?"):
            return [{"name": "old", "id": 7}]
        if path == "repos/o/r/rulesets/7":
            return fetched(ruleset(name="old"))
        if path == "apps/bot":
            return {"id": 42, "permissions": APP["permissions"], "events": []}
        return {
            "repos/o/r": {"security_and_analysis": {}, "visibility": "public"},
            "repos/o/r/vulnerability-alerts": None,
            "repos/o/r/automated-security-fixes": {"enabled": True},
            "repos/o/r/actions/permissions": {"enabled": True},
            "repos/o/r/actions/permissions/workflow": {"default_workflow_permissions": "read"},
            "repos/o/r/environments": {"environments": []},
            "repos/o/r/actions/variables": {"variables": []},
            "repos/o/r/labels": [],
            "repos/o/r/branches?protected=true": [],
            "repos/o/r/collaborators?affiliation=all": [{"login": "a", "role_name": "admin"}],
            "repos/o/r/keys": [],
            "repos/o/r/hooks": [],
            "repos/o/r/actions/secrets": {"secrets": [{"name": "LEFT"}]},
            "repos/o/r/dependabot/secrets": {"secrets": []},
            "repos/o/r/codeowners/errors": {"errors": []},
        }[path]

    def plan(self, org_found: bool = True, **extra):
        def gh(method, path, body=None, paginate=False):
            self.assertEqual(method, "GET")
            return self.responses(path, org_found)

        with mock.patch.object(settings, "gh", side_effect=gh):
            return settings.plan(REPO, {**PLAN_SETTINGS, **extra})

    def test_ruleset_ops_come_first(self):
        result = self.plan()
        self.assertEqual(result.ops[0].summary, "- ruleset old")
        self.assertEqual(len(result.ops), 3)

    def test_user_owned_repository_skips_the_organization(self):
        result = self.plan(org_found=False, app=APP)
        self.assertIn("組織ではない", result.unread[0])
        self.assertFalse(any(op.path.startswith("orgs/") for op in result.ops))
        # インストールは読めないので比べない。「インストールされていません」を出さない。
        self.assertEqual(result.manual, [])

    def test_security_fixes_404_is_read_as_disabled(self):
        self.overrides["repos/o/r/automated-security-fixes"] = settings.GhError("p", "gh: Not Found (HTTP 404)")
        result = self.plan()
        self.assertIn("PUT", [op.method for op in result.ops if "セキュリティアップデート" in op.summary])

    def immutable_ops(self, have) -> list:
        self.overrides["repos/o/r/immutable-releases"] = have
        security = {**PLAN_SETTINGS["security"], "immutable_releases": True}
        return [op for op in self.plan(security=security).ops if "immutable" in op.summary]

    def test_immutable_releases_are_enabled_with_put(self):
        [op] = self.immutable_ops({"enabled": False, "enforced_by_owner": False})
        self.assertEqual((op.method, op.path, op.body), ("PUT", "repos/o/r/immutable-releases", None))

    def test_immutable_releases_404_is_read_as_disabled(self):
        # 文書には、無効のときに 404 を返すことがあるとある。
        [op] = self.immutable_ops(settings.GhError("p", "gh: Not Found (HTTP 404)"))
        self.assertEqual(op.method, "PUT")

    def test_enabled_immutable_releases_have_no_ops(self):
        self.assertEqual(self.immutable_ops({"enabled": True, "enforced_by_owner": False}), [])

    def test_existing_environment_is_compared(self):
        self.overrides.update(
            {
                "repos/o/r/environments": {"environments": [{"name": "automerge"}]},
                "repos/o/r/environments/automerge": ENVIRONMENT,
                "repos/o/r/environments/automerge/deployment-branch-policies": {"branch_policies": [policy("main")]},
                "repos/o/r/environments/automerge/variables": {"variables": [{"name": "AUTOMERGE_APP_ID", "value": "41"}]},
                "repos/o/r/environments/automerge/secrets": {"secrets": []},
            }
        )
        environments = {"automerge": {"branches": ["main"], "variables": ["AUTOMERGE_APP_ID"], "secrets": ["AUTOMERGE_APP_PRIVATE_KEY"]}}
        result = self.plan(environments=environments, app=APP)
        self.assertFalse(any("environment automerge" in op.summary for op in result.ops))
        self.assertEqual(len(result.manual), 2)
        self.assertIn("secret AUTOMERGE_APP_PRIVATE_KEY がありません", result.manual[0])
        self.assertIn("ID 42 と違います", result.manual[1])

    def test_forbidden_checks_are_unread(self):
        self.overrides["repos/o/r/keys"] = settings.GhError("p", "gh: Must have admin rights (HTTP 403)")
        result = self.plan(checks={"deploy_keys": []})
        self.assertEqual(result.manual, [])
        self.assertIn("checks.deploy_keys", result.unread[0])

    def test_app_is_compared_and_unreadable_items_are_listed(self):
        result = self.plan(app=APP)
        # environment が無いので、App の ID の変数とは比べない。違いは無い。
        self.assertEqual(result.manual, [])
        self.assertEqual(len(result.unread), 2)
        self.assertIn("公開でない", result.unread[0])

    def test_checks_report_differences_and_unreadable_packages(self):
        checks = {
            "repository": {"visibility": "public"},
            "collaborators": {"a": "admin"},
            "actions_secrets": [],
            "organization": {"plan": "free", "two_factor_requirement_enabled": False},
            "packages": {"r/api": {"visibility": "private", "repository": "r"}},
        }
        result = self.plan(checks=checks)
        [note] = result.manual
        self.assertIn("checks.actions_secrets", note)
        self.assertIn("read:packages", result.unread[0])


class AppTest(unittest.TestCase):
    def installation(self, **overrides) -> dict:
        return {"permissions": APP["permissions"], "events": [], "repository_selection": "selected",
                "suspended_at": None, **overrides}  # fmt: skip

    def app(self, **overrides) -> dict:
        return {"id": 42, "permissions": APP["permissions"], "events": [], **overrides}

    def test_same_app_has_no_notes(self):
        self.assertEqual(settings.diff_app(APP, self.app(), self.installation(), "42"), [])

    def test_missing_app_is_reported(self):
        [note] = settings.diff_app(APP, None, None, None)
        self.assertIn("ありません", note)

    def test_changed_permission_is_reported(self):
        app = self.app(permissions={**APP["permissions"], "issues": "write"})
        [note] = settings.diff_app(APP, app, self.installation(), "42")
        self.assertIn("issues（GitHub にだけある）", note)

    def test_installation_waiting_for_approval_is_reported(self):
        installation = self.installation(permissions={"contents": "read", "metadata": "read"})
        [note] = settings.diff_app(APP, self.app(), installation, "42")
        self.assertIn("承認", note)

    def test_all_repositories_installation_is_reported(self):
        [note] = settings.diff_app(APP, self.app(), self.installation(repository_selection="all"), "42")
        self.assertIn("Only select repositories", note)

    def test_app_id_variable_must_match(self):
        [note] = settings.diff_app(APP, self.app(), self.installation(), "41")
        self.assertIn("AUTOMERGE_APP_ID", note)

    def test_missing_installation_is_reported(self):
        [note] = settings.diff_app(APP, self.app(), None, "42")
        self.assertIn("インストールされていません", note)


class ChecksTest(unittest.TestCase):
    def test_same_values_have_no_notes(self):
        self.assertEqual(settings.diff_checks({"deploy_keys": []}, {"deploy_keys": []}), [])

    def test_unread_item_is_skipped(self):
        self.assertEqual(settings.diff_checks({"packages": {"a": {}}}, {}), [])

    def test_extra_collaborator_is_reported(self):
        [note] = settings.diff_checks({"collaborators": {"a": "admin"}}, {"collaborators": {"a": "admin", "b": "write"}})
        self.assertIn("collaborators.b", note)

    def test_secret_names_are_compared_without_case(self):
        notes = settings.diff_names("secret", ["key"], ["KEY", "OLD"], "登録する")
        self.assertEqual(notes, ["secret OLD は settings.json にありません。要らなければ画面で消してください"])


class ResolveRulesetTest(unittest.TestCase):
    def write(self, data: dict) -> Path:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "ruleset.json"
        path.write_text(json.dumps(data))
        return path

    def owners(self) -> Path:
        return self.write(ruleset(name="owners", bypass_actors=[{"app": "bot", "actor_type": "Integration", "bypass_mode": "exempt"}]))

    def test_app_name_is_replaced_with_its_id(self):
        result = settings.Plan()
        found = settings.resolve_ruleset(self.owners(), {"bot": 42}, None, result)
        self.assertEqual(found["bypass_actors"], [{"actor_id": 42, "actor_type": "Integration", "bypass_mode": "exempt"}])
        self.assertEqual(result.manual, [])

    def test_unreadable_app_keeps_the_current_exemption(self):
        # App を読めないトークンで apply しても、今の免除を消さない。「!」で知らせる。
        current = {"actor_id": 42, "actor_type": "Integration", "bypass_mode": "exempt"}
        have = fetched(ruleset(name="owners"), bypass_actors=[current])
        result = settings.Plan()
        found = settings.resolve_ruleset(self.owners(), {"bot": None}, have, result)
        self.assertEqual(found["bypass_actors"], [current])
        self.assertEqual(settings.diff_rulesets(REPO, {"owners": found}, {"owners": have}), [])
        self.assertIn("今のまま残します", result.manual[0])

    def test_unreadable_app_still_restores_a_disabled_ruleset(self):
        # main へ push するために無効にした ruleset は、App を読めなくても有効へ戻す。免除は残す。
        current = {"actor_id": 42, "actor_type": "Integration", "bypass_mode": "exempt"}
        have = fetched(ruleset(name="owners", enforcement="disabled"), bypass_actors=[current])
        result = settings.Plan()
        found = settings.resolve_ruleset(self.owners(), {"bot": None}, have, result)
        [op] = settings.diff_rulesets(REPO, {"owners": found}, {"owners": have})
        self.assertEqual(op.method, "PUT")
        self.assertEqual(op.body["enforcement"], "active")
        self.assertEqual(op.body["bypass_actors"], [current])

    def test_missing_app_drops_the_actor_and_is_reported(self):
        result = settings.Plan()
        found = settings.resolve_ruleset(self.owners(), {"bot": None}, None, result)
        self.assertEqual(found["bypass_actors"], [])
        self.assertIn("App bot が無いか読めない", result.manual[0])


class MainTest(unittest.TestCase):
    def run_main(self, mode: str, result: settings.Plan, failed=()) -> tuple[int, str]:
        with (
            mock.patch.object(settings, "plan", return_value=result),
            mock.patch.object(settings, "apply", return_value=list(failed)),
            mock.patch.object(sys, "argv", ["settings.py", mode, REPO]),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            return settings.main(), out.getvalue()

    def test_plan_with_only_unread_items_exits_zero(self):
        code, out = self.run_main("plan", settings.Plan(unread=["x"]))
        self.assertEqual(code, 0)
        self.assertIn("? x", out)
        self.assertIn("o/r の設定は settings.json と同じです", out)

    def test_plan_with_ops_exits_two(self):
        self.assertEqual(self.run_main("plan", settings.Plan(ops=[settings.Op("~ a", "PUT", "a")]))[0], 2)

    def test_plan_with_manual_items_exits_two(self):
        self.assertEqual(self.run_main("plan", settings.Plan(manual=["x"]))[0], 2)

    def test_apply_with_manual_items_exits_one(self):
        self.assertEqual(self.run_main("apply", settings.Plan(manual=["x"]))[0], 1)

    def test_apply_with_a_failure_exits_one(self):
        op = settings.Op("~ a", "PUT", "a")
        code, out = self.run_main("apply", settings.Plan(ops=[op]), [(op, settings.GhError("a", "HTTP 422"))])
        self.assertEqual(code, 1)
        self.assertIn("! 失敗しました", out)


def load_create_app():
    spec = importlib.util.spec_from_file_location("create_app", HERE / "create-app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.settings = json.loads(settings.SETTINGS.read_text())

    def test_owners_ruleset_exempts_the_automerge_app(self):
        app = json.loads(POLICY.read_text())["app"]
        owners = json.loads((HERE / "ruleset-owners.json").read_text())
        self.assertEqual(owners["bypass_actors"], [{"app": app, "actor_type": "Integration", "bypass_mode": "exempt"}])

    def test_app_slug_matches_the_triage_policy(self):
        self.assertEqual(self.settings["app"]["slug"], json.loads(POLICY.read_text())["app"])

    def test_app_key_lives_in_a_declared_environment(self):
        app = self.settings["app"]
        environment = self.settings["environments"][app["environment"]]
        self.assertIn(app["id_variable"], environment["variables"])
        self.assertIn(app["key_secret"], environment["secrets"])
        self.assertEqual(environment["branches"], ["main"])

    def test_create_app_listens_on_loopback_by_default(self):
        source = (HERE / "create-app.py").read_text()
        self.assertIn('default="127.0.0.1"', source)

    def test_create_app_sends_the_declared_permissions(self):
        manifest = load_create_app().manifest_for("o/r", "bot", 8765)
        app = self.settings["app"]
        self.assertEqual(manifest["default_permissions"], app["permissions"])
        self.assertEqual(manifest["default_events"], app["events"])
        self.assertEqual(manifest["public"], app["public"])
        self.assertEqual(manifest["hook_attributes"]["active"], app["webhook_active"])

    def test_pull_request_rules_declare_every_parameter(self):
        # GitHub が返す引数を全部書いておく。書き漏らすと、plan が毎回差を出す。
        keys = {
            "required_approving_review_count",
            "require_code_owner_review",
            "require_last_push_approval",
            "dismiss_stale_reviews_on_push",
            "required_review_thread_resolution",
            "allowed_merge_methods",
            "required_reviewers",
            "dismissal_restriction",
            "require_extra_approval_for_unattributed_changes",
        }
        for file in self.settings["rulesets"]:
            for rule in json.loads((HERE / file).read_text())["rules"]:
                if rule["type"] == "pull_request":
                    self.assertEqual(rule["parameters"].keys(), keys, file)

    def test_main_ruleset_has_no_bypass(self):
        self.assertEqual(json.loads((HERE / "ruleset.json").read_text())["bypass_actors"], [])

    def test_listed_ruleset_files_exist_and_names_are_unique(self):
        names = [json.loads((HERE / f).read_text())["name"] for f in self.settings["rulesets"]]
        self.assertEqual(len(names), len(set(names)))

    def test_triage_labels_are_declared(self):
        self.assertIn("automerge", self.settings["labels"])
        self.assertIn("needs-review", self.settings["labels"])


if __name__ == "__main__":
    unittest.main()
