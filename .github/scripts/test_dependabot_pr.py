import contextlib
import io
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import dependabot_pr
from dependabot_pr import Policy, fetch_pull_requests, normalize, parse_updated_dependencies

POLICY = Policy(ci_workflow="ci.yml")


def message(*deps: dict) -> str:
    lines = ["deps: bump the patch group", "", "Bumps the patch group.", "", "---", "updated-dependencies:"]
    for dep in deps:
        first = True
        for key, value in dep.items():
            lines.append(("- " if first else "  ") + f"{key}: {value}")
            first = False
    return "\n".join([*lines, "...", "", "Signed-off-by: dependabot[bot] <support@github.com>"])


def dep(name="zod", update="patch", group="patch", kind="direct:production") -> dict:
    data = {
        "dependency-name": name,
        "dependency-version": "1.2.3",
        "dependency-type": kind,
        "update-type": f"version-update:semver-{update}",
    }
    if group:
        data["dependency-group"] = group
    return data


class ParseTest(unittest.TestCase):
    def test_reads_every_dependency(self):
        deps = parse_updated_dependencies(message(dep("a"), dep("b", "minor", "minor")))
        self.assertEqual([d["dependency-name"] for d in deps], ["a", "b"])
        self.assertEqual(deps[1]["update-type"], "version-update:semver-minor")
        self.assertEqual(deps[1]["dependency-group"], "minor")

    def test_message_without_metadata(self):
        self.assertEqual(parse_updated_dependencies("fix: something"), [])


def node(author: str, signature: dict | None) -> dict:
    """GraphQL が返す PR の形（QUERY と同じ項目）。コミットの作者と署名を変えられる。"""
    commit = {"oid": "aaa", "message": message(dep()), "author": {"user": {"login": author}}, "signature": signature}
    return {
        "number": 1,
        "headRefOid": "aaa",
        "headRefName": "dependabot/uv/zod",
        "isCrossRepository": False,
        "author": {"__typename": "Bot", "login": "dependabot"},
        "commits": {"totalCount": 1, "nodes": [{"commit": commit}]},
        "files": {"totalCount": 1, "nodes": [{"path": "uv.lock"}]},
    }


class SignatureTest(unittest.TestCase):
    def signed(self, author: str, signature: dict | None) -> bool:
        return normalize(node(author, signature), {"aaa": ["dependabot[bot]"]})["commits"][0]["signed_by_github"]

    def test_commit_signed_by_github_counts(self):
        self.assertTrue(self.signed("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": True}))

    def test_commit_signed_with_a_personal_key_does_not_count(self):
        # 作者を Dependabot と偽り、人が自分の鍵で署名したコミット。署名は有効でも対象にしない。
        self.assertFalse(self.signed("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": False}))

    def test_unsigned_commit_does_not_count(self):
        self.assertFalse(self.signed("dependabot[bot]", None))

class NormalizeTest(unittest.TestCase):
    def test_commits_beyond_the_first_page_count_as_unsigned(self):
        target = node("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": True})
        target["commits"]["totalCount"] = 12
        commits = normalize(target, {})["commits"]
        self.assertEqual(len(commits), 12)
        self.assertFalse(commits[-1]["signed_by_github"])

    def test_more_files_than_one_page_is_marked(self):
        target = node("dependabot[bot]", None)
        target["files"]["totalCount"] = 101
        self.assertTrue(normalize(target, {})["files_truncated"])


def pr_node(branch: str) -> dict:
    """fetch_nodes が返す、Dependabot の PR の形。"""
    return {**node("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": True}), "headRefName": branch}


def workflow_run(branch: str, actor: str, repo: str = "owner/repo") -> dict:
    return {"head_branch": branch, "head_repository": {"full_name": repo}, "actor": {"login": actor}}


class FetchPullRequestsTest(unittest.TestCase):
    def head_pushers(self, branch: str, *runs: dict) -> list[str]:
        response = json.dumps({"total_count": len(runs), "workflow_runs": list(runs)})
        with (
            mock.patch.object(dependabot_pr, "fetch_nodes", return_value=[pr_node(branch)]),
            mock.patch.object(dependabot_pr, "gh", return_value=response) as gh,
        ):
            pulls = fetch_pull_requests("owner/repo", POLICY)
        self.assertNotIn("--jq", gh.call_args.args)
        return pulls[0]["head_pushers"]

    def test_runs_on_the_pr_branch_are_used(self):
        self.assertEqual(self.head_pushers("dependabot/uv/zod", workflow_run("dependabot/uv/zod", "dependabot[bot]")), ["dependabot[bot]"])

    def test_same_sha_on_another_branch_is_ignored(self):
        # 同じ SHA を、人が別のブランチに push して CI を起こした。その実行は数えない。
        runs = [workflow_run("dependabot/uv/zod", "dependabot[bot]"), workflow_run("copy", "someone")]
        self.assertEqual(self.head_pushers("dependabot/uv/zod", *runs), ["dependabot[bot]"])

    def test_same_branch_name_in_a_fork_is_ignored(self):
        runs = [workflow_run("dependabot/uv/zod", "someone", repo="fork/repo")]
        self.assertEqual(self.head_pushers("dependabot/uv/zod", *runs), [])

    def test_branch_name_with_quotes_and_backslashes(self):
        branch = 'dependabot/x" or true or "\\'
        runs = [workflow_run(branch, "dependabot[bot]"), workflow_run("other", "someone")]
        self.assertEqual(self.head_pushers(branch, *runs), ["dependabot[bot]"])


class FetchErrorsTest(unittest.TestCase):
    def test_errors_are_collected_and_the_rest_is_read(self):
        nodes = [{**pr_node("dependabot/a"), "number": 1}, {**pr_node("dependabot/b"), "number": 2}]
        calls = []

        def fake_gh(*args, token=None):
            calls.append(args)
            if len(calls) == 1:
                raise RuntimeError("rate limited")
            return json.dumps({"total_count": 0, "workflow_runs": []})

        errors = []
        with (
            mock.patch.object(dependabot_pr, "fetch_nodes", return_value=nodes),
            mock.patch.object(dependabot_pr, "gh", side_effect=fake_gh),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            pulls = fetch_pull_requests("owner/repo", POLICY, errors)
        self.assertEqual([p["number"] for p in pulls], [2])
        self.assertEqual([(n, str(e)) for n, e in errors], [(1, "rate limited")])

    def test_without_an_error_list_the_error_is_raised(self):
        with (
            mock.patch.object(dependabot_pr, "fetch_nodes", return_value=[pr_node("dependabot/a")]),
            mock.patch.object(dependabot_pr, "gh", side_effect=RuntimeError("rate limited")),
            self.assertRaises(RuntimeError),
        ):
            fetch_pull_requests("owner/repo", POLICY)


class AppTokenTest(unittest.TestCase):
    def request_body(self, permissions: dict[str, str]) -> dict:
        requests = []

        def fake_urlopen(request, timeout):
            requests.append(request)
            body = {"id": 5} if request.get_method() == "GET" else {"token": "ghs_x"}
            return contextlib.nullcontext(io.BytesIO(json.dumps(body).encode()))

        signed = subprocess.CompletedProcess([], 0, stdout=b"sig")
        with (
            mock.patch.object(dependabot_pr.subprocess, "run", return_value=signed),
            mock.patch.object(dependabot_pr.urllib.request, "urlopen", side_effect=fake_urlopen),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(dependabot_pr.app_token("owner/repo", "1", "key", permissions), "ghs_x")
        self.assertEqual(requests[1].full_url, "https://api.github.com/app/installations/5/access_tokens")
        return json.loads(requests[1].data)

    def test_only_the_given_permissions_are_asked_for(self):
        body = self.request_body({"contents": "write", "metadata": "read"})
        self.assertEqual(body, {"repositories": ["repo"], "permissions": {"contents": "write", "metadata": "read"}})

    def test_empty_permissions_are_refused(self):
        with self.assertRaises(RuntimeError):
            dependabot_pr.app_token("owner/repo", "1", "key", {})

    def test_every_permission_set_is_within_what_the_app_has(self):
        # App が持たない権限を頼むと、トークンを作れない。settings.json の app と比べる。
        import security_release
        import version_sync

        settings = Path(__file__).resolve().parents[1] / "repo-settings" / "settings.json"
        granted = json.loads(settings.read_text())["app"]["permissions"]
        levels = {"read": 1, "write": 2}
        for permissions in (
            version_sync.PUSH_PERMISSIONS,
            security_release.OPEN_PERMISSIONS,
        ):
            for name, level in permissions.items():
                self.assertIn(name, granted)
                self.assertLessEqual(levels[level], levels[granted[name]], name)


if __name__ == "__main__":
    unittest.main()
