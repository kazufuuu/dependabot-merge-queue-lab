import json
import unittest
from pathlib import Path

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
    """GitHub が返す形。id や既定値が足される。"""
    data = json.loads(json.dumps(want))
    data.update({"id": 7, "node_id": "x", "source": REPO, **extra})
    for rule in data["rules"]:
        if rule["type"] == "pull_request":
            rule["parameters"]["required_reviewers"] = []
    return data


class SubsetTest(unittest.TestCase):
    def test_extra_keys_in_have_are_ignored(self):
        self.assertTrue(settings.is_subset({"a": 1}, {"a": 1, "b": 2}))

    def test_different_value_is_not_subset(self):
        self.assertFalse(settings.is_subset({"a": {"b": 1}}, {"a": {"b": 2}}))

    def test_lists_must_have_the_same_length(self):
        self.assertFalse(settings.is_subset([1], [1, 2]))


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

    def test_undeclared_team_is_deleted(self):
        [op] = settings.diff_teams("o", [], ["reviewers"])
        self.assertEqual((op.method, op.path), ("DELETE", "orgs/o/teams/reviewers"))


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


class EnvironmentTest(unittest.TestCase):
    def test_missing_environment_and_branch_are_created(self):
        ops = settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, None, [])
        self.assertEqual([op.method for op in ops], ["PUT", "POST"])

    def test_existing_environment_has_no_ops(self):
        have = {"deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}}
        self.assertEqual(settings.diff_environment(REPO, "automerge", {"branches": ["main"]}, have, ["main"]), [])


class FilesTest(unittest.TestCase):
    def test_owners_ruleset_exempts_the_automerge_app(self):
        app = json.loads(POLICY.read_text())["app"]
        owners = json.loads((HERE / "ruleset-owners.json").read_text())
        self.assertEqual(owners["bypass_actors"], [{"app": app, "actor_type": "Integration", "bypass_mode": "exempt"}])

    def test_main_ruleset_has_no_bypass(self):
        self.assertEqual(json.loads((HERE / "ruleset.json").read_text())["bypass_actors"], [])

    def test_listed_ruleset_files_exist_and_names_are_unique(self):
        files = json.loads(settings.SETTINGS.read_text())["rulesets"]
        names = [json.loads((HERE / f).read_text())["name"] for f in files]
        self.assertEqual(len(names), len(set(names)))

    def test_triage_labels_are_declared(self):
        labels = json.loads(settings.SETTINGS.read_text())["labels"]
        self.assertIn("automerge", labels)
        self.assertIn("needs-review", labels)

    def test_no_team_is_declared(self):
        self.assertEqual(json.loads(settings.SETTINGS.read_text())["organization"]["teams"], [])


if __name__ == "__main__":
    unittest.main()
