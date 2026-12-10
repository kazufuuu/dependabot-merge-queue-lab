import contextlib
import io
import os
import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import security_release
import versions
from security_release import (
    changed_files,
    find,
    fixed_commits,
    image_published,
    node_security_release,
    open_pull_requests,
    pull_request_body,
    python_candidates,
    python_security_release,
    validate_target,
)
from version_sync import SyncError, decode

CURRENT = {"python": "3.13.16", "node": "24.20.0", "terraform": "1.16.5"}


def advisory(name: str, *commits: str, repo: str = "https://github.com/python/cpython") -> dict:
    events = [{"introduced": "0"}, *({"fixed": commit} for commit in commits)]
    return {"id": name, "affected": [{"ranges": [{"type": "GIT", "repo": repo, "events": events}]}]}


INDEX = [
    {"version": "v25.1.0", "security": True},
    {"version": "v24.22.3", "security": True},
    {"version": "v24.22.2", "security": False},
    {"version": "v24.22.1", "security": True},
    {"version": "v24.21.0", "security": False},
    {"version": "v24.20.0", "security": True},
    {"version": "v22.30.0", "security": True},
]


class NodeTest(unittest.TestCase):
    def test_newest_security_release_in_the_same_major_is_chosen(self):
        self.assertEqual(node_security_release((24, 20, 0), INDEX), (24, 22, 3))

    def test_release_after_the_last_security_release_is_not_chosen(self):
        index = [{"version": "v24.23.0", "security": False}, *INDEX]
        self.assertEqual(node_security_release((24, 20, 0), index), (24, 22, 3))

    def test_no_security_release_means_nothing_to_do(self):
        self.assertIsNone(node_security_release((24, 22, 3), INDEX))
        self.assertIsNone(node_security_release((24, 20, 0), [{"version": "v24.21.0", "security": False}]))

    def test_other_majors_are_ignored(self):
        self.assertIsNone(node_security_release((23, 0, 0), INDEX))

    def test_malformed_entries_are_ignored(self):
        index = [
            {"version": "v24.99.0-rc.1", "security": True},
            {"security": True},
            {"version": "v24.21.5", "security": "yes"},
        ]
        self.assertIsNone(node_security_release((24, 20, 0), index))


class PythonTest(unittest.TestCase):
    def test_candidates_are_newer_versions_of_the_same_minor(self):
        tags = ["v3.13.15", "v3.13.16", "v3.13.18", "v3.13.17", "v3.14.0", "v3.13.19rc1", "3.13.20"]
        self.assertEqual(python_candidates((3, 13, 16), tags), [(3, 13, 17), (3, 13, 18)])

    def test_fixed_commits_of_other_repositories_are_ignored(self):
        self.assertEqual(fixed_commits(advisory("A", "aaa", "bbb")), {"aaa", "bbb"})
        self.assertEqual(fixed_commits(advisory("A", "aaa", repo="https://github.com/example/fork")), set())

    def test_release_that_contains_a_fix_is_chosen(self):
        candidates = [(3, 13, 17), (3, 13, 18)]
        commits = {(3, 13, 17): {"x1"}, (3, 13, 18): {"fix1", "x2"}}
        found = python_security_release(candidates, [advisory("PSF-1", "fix1", "other")], commits)
        self.assertEqual(found, ((3, 13, 18), ["PSF-1"]))

    def test_release_without_a_fix_is_not_chosen(self):
        commits = {(3, 13, 17): {"x1"}}
        self.assertIsNone(python_security_release([(3, 13, 17)], [advisory("PSF-1", "fix1")], commits))

    def test_release_after_the_last_fix_is_not_chosen(self):
        candidates = [(3, 13, 17), (3, 13, 18)]
        commits = {(3, 13, 17): {"fix1"}, (3, 13, 18): {"x2"}}
        found = python_security_release(candidates, [advisory("PSF-1", "fix1")], commits)
        self.assertEqual(found, ((3, 13, 17), ["PSF-1"]))


class TargetTest(unittest.TestCase):
    def test_newer_version_in_the_same_line_is_accepted(self):
        target = {"name": "python", "version": "3.13.18", "reasons": ["PSF-2026-42"]}
        self.assertEqual(validate_target(target, CURRENT), ("python", (3, 13, 18), ["PSF-2026-42"]))
        self.assertEqual(validate_target({"name": "node", "version": "24.22.3"}, CURRENT)[1], (24, 22, 3))

    def test_other_names_are_rejected(self):
        for name in ("terraform", "uv", "ruff", "../x", None):
            with self.assertRaises(SyncError):
                validate_target({"name": name, "version": "9.9.9"}, CURRENT)

    def test_other_lines_and_older_versions_are_rejected(self):
        for name, version in (("python", "3.14.0"), ("python", "3.13.16"), ("python", "3.13.1"), ("node", "25.0.0")):
            with self.assertRaises(SyncError):
                validate_target({"name": name, "version": version}, CURRENT)

    def test_malformed_versions_are_rejected(self):
        for version in ("3.13.18-slim", "3.13", "3.13.18\nFROM evil", ""):
            with self.assertRaises(ValueError):
                validate_target({"name": "python", "version": version}, CURRENT)

    def test_malformed_advisory_ids_are_rejected(self):
        target = {"name": "python", "version": "3.13.18", "reasons": ["[x](https://example.com)"]}
        with self.assertRaises(SyncError):
            validate_target(target, CURRENT)

    def test_body_names_the_basis(self):
        self.assertIn("PSF-2026-42", pull_request_body("python", "3.13.16", "3.13.18", ["PSF-2026-42"]))
        self.assertIn("security", pull_request_body("node", "24.20.0", "24.22.3", []))


class CopiedRepository(unittest.TestCase):
    """リポジトリの管理場所と Dockerfile を、一時ディレクトリに写して使う。"""

    def setUp(self):
        repo = Path(__file__).resolve().parents[2]
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        for path in (versions.SENTINEL, *set(versions.SOURCES.values()), "api/Dockerfile"):
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(repo / path, self.root / path)
        self.current = versions.read_sources(self.root)


class ChangedFilesTest(CopiedRepository):
    """Python と Node は、別々の PR にする。Python の PR に Node の変更が混ざらず、Node の PR に Python の変更が混ざらない。"""

    def test_each_runtime_changes_only_its_own_source_and_the_sentinel(self):
        before = {path: (self.root / path).read_text() for path in (versions.SENTINEL, *versions.SOURCES.values())}
        python = changed_files(self.root, "python", (3, 13, 99))
        node = changed_files(self.root, "node", (24, 99, 1))
        self.assertEqual(sorted(python), sorted([versions.PYTHON_VERSION_FILE, versions.SENTINEL]))
        self.assertEqual(sorted(node), sorted([versions.NODE_VERSION_FILE, versions.SENTINEL]))
        self.assertIn("python:3.13.99-slim", python[versions.SENTINEL])
        self.assertNotIn("24.99.1", python[versions.SENTINEL])
        self.assertNotIn("3.13.99", node[versions.SENTINEL])
        after = {path: (self.root / path).read_text() for path in before}
        self.assertEqual(after, before)


def newer(version: str, step: int = 1) -> str:
    """同じ系列の中で、patch を step だけ上げたバージョンを返す。"""
    major, minor, patch = version.split(".")
    return f"{major}.{minor}.{int(patch) + step}"


def http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://hub.docker.com/", code, "error", {}, None)


class FakeGitHub:
    """gh と App の API の偽物。--jq を通したあとの、実物と同じ形の文字列を返す。"""

    REPO = "owner/lab"

    def __init__(self, branches=(), open_heads=(), all_heads=()):
        self.branches = {f"refs/heads/{branch}" for branch in branches}
        self.open_heads = set(open_heads)
        self.all_heads = list(all_heads)
        self.commits: list[dict] = []
        self.calls: list[tuple[str, str, dict]] = []
        self.number = 200

    def gh(self, *args: str, token: str | None = None) -> str:
        path = next(arg for arg in args if arg.startswith("repos/"))
        prefix = f"repos/{self.REPO}/"
        if path == prefix + "git/ref/heads/main":
            return "base0\n"
        if path.startswith(prefix + "git/matching-refs/"):
            wanted = "refs/" + path.removeprefix(prefix + "git/matching-refs/")
            return "".join(f"{ref}\n" for ref in sorted(self.branches) if ref.startswith(wanted))
        if path.startswith(prefix + "git/ref/"):
            ref = "refs/" + path.removeprefix(prefix + "git/ref/")
            if ref not in self.branches:
                raise RuntimeError(f"gh api {path}: gh: Not Found (HTTP 404)")
            return f"{ref}\n"
        if path.startswith(prefix + "pulls?head="):
            head = path.split("head=")[1].split("&")[0].split(":", 1)[1]
            return "1\n" if head in self.open_heads else "0\n"
        if path.startswith(prefix + "pulls?state=all"):
            return "".join(f"{head}\n" for head in self.all_heads)
        raise AssertionError(f"想定していない呼び出しです: {args}")

    def create_commit(self, repo: str, token: str, parent: str, files: dict[str, str], message: str) -> str:
        self.commits.append({"parent": parent, "files": files, "message": message})
        return f"commit{len(self.commits)}"

    def app_api(self, repo: str, token: str, path: str, body: dict, method: str = "POST") -> dict | list:
        self.calls.append((method, path, body))
        if method == "POST" and path == "git/refs":
            if body["ref"] in self.branches:
                raise SyncError("POST git/refs: Reference already exists (HTTP 422)")
            self.branches.add(body["ref"])
            return {"ref": body["ref"], "object": {"sha": body["sha"], "type": "commit"}}
        if method == "PATCH" and path.startswith("git/refs/"):
            return {"ref": "refs/" + path.removeprefix("git/refs/"), "object": {"sha": body["sha"], "type": "commit"}}
        if path == "pulls":
            self.number += 1
            self.open_heads.add(body["head"])
            return {"number": self.number, "head": {"ref": body["head"]}}
        if path.endswith("/labels"):
            return [{"name": label} for label in body["labels"]]
        raise AssertionError(f"想定していない呼び出しです: {method} {path}")

    def patch(self, test: unittest.TestCase) -> None:
        for name in ("gh", "create_commit", "app_api"):
            patcher = mock.patch.object(security_release, name, getattr(self, name))
            patcher.start()
            test.addCleanup(patcher.stop)
        patcher = mock.patch.object(security_release, "app_token", lambda *args: "app-token")
        patcher.start()
        test.addCleanup(patcher.stop)


class OpenPullRequestsTest(CopiedRepository):
    def setUp(self):
        super().setUp()
        environ = mock.patch.dict(os.environ, {"AUTOMERGE_APP_ID": "1", "AUTOMERGE_APP_PRIVATE_KEY": "key"})
        environ.start()
        self.addCleanup(environ.stop)
        self.node = newer(self.current["node"], 4)
        self.python = newer(self.current["python"], 2)
        self.node_branch = f"security-release/node-{self.node}"
        self.python_branch = f"security-release/python-{self.python}"

    def run_open(self, github: FakeGitHub, targets: list[dict]) -> str:
        github.patch(self)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            open_pull_requests(FakeGitHub.REPO, self.root, targets)
        return out.getvalue()

    def test_missing_branch_is_created(self):
        # 名前が前方一致するだけのブランチは、同じブランチと見なさない。
        github = FakeGitHub(branches=[f"{self.node_branch}-old"])
        self.run_open(github, [{"name": "node", "version": self.node}])
        self.assertEqual(len(github.commits), 1)
        self.assertEqual(github.commits[0]["parent"], "base0")
        self.assertIn(("POST", "git/refs", {"ref": f"refs/heads/{self.node_branch}", "sha": "commit1"}), github.calls)
        self.assertFalse(any(method == "PATCH" for method, _, _ in github.calls))
        pulls = [body for _, path, body in github.calls if path == "pulls"]
        self.assertEqual([pull["head"] for pull in pulls], [self.node_branch])
        self.assertIn(("POST", "issues/201/labels", {"labels": ["dependencies", "needs-review"]}), github.calls)

    def test_leftover_branch_is_moved_to_the_new_commit(self):
        github = FakeGitHub(branches=[self.node_branch])
        self.run_open(github, [{"name": "node", "version": self.node}])
        self.assertIn(("PATCH", f"git/refs/heads/{self.node_branch}", {"sha": "commit1", "force": True}), github.calls)
        self.assertFalse(any(path == "git/refs" for _, path, _ in github.calls))
        self.assertEqual([body["head"] for _, path, body in github.calls if path == "pulls"], [self.node_branch])

    def test_open_pull_request_is_left_alone(self):
        github = FakeGitHub(branches=[self.node_branch], open_heads=[self.node_branch])
        out = self.run_open(github, [{"name": "node", "version": self.node}])
        self.assertIn("すでに開いています", out)
        self.assertEqual(github.commits, [])
        self.assertEqual(github.calls, [])

    def test_each_runtime_gets_its_own_pull_request(self):
        github = FakeGitHub()
        targets = [
            {"name": "python", "version": self.python, "reasons": ["PSF-2026-42"]},
            {"name": "node", "version": self.node},
        ]
        self.run_open(github, targets)
        self.assertEqual(len(github.commits), 2)
        self.assertEqual({commit["parent"] for commit in github.commits}, {"base0"})
        self.assertEqual(sorted(github.commits[0]["files"]), sorted([versions.PYTHON_VERSION_FILE, versions.SENTINEL]))
        self.assertEqual(sorted(github.commits[1]["files"]), sorted([versions.NODE_VERSION_FILE, versions.SENTINEL]))
        pulls = [body for _, path, body in github.calls if path == "pulls"]
        self.assertEqual([pull["head"] for pull in pulls], [self.python_branch, self.node_branch])
        self.assertIn("PSF-2026-42", pulls[0]["body"])


class ImagePublishedTest(unittest.TestCase):
    def test_tag_with_the_variant_is_looked_up(self):
        with mock.patch.object(
            security_release, "fetch_json", return_value={"name": versions.tag("python", "3.13.18")}
        ) as fetch:
            self.assertTrue(image_published("python", (3, 13, 18)))
        url = fetch.call_args.args[0]
        self.assertTrue(url.endswith(f"/library/python/tags/{versions.tag('python', '3.13.18')}"), url)

    def test_missing_tag_is_not_published(self):
        with mock.patch.object(security_release, "fetch_json", side_effect=http_error(404)):
            self.assertFalse(image_published("node", (24, 24, 0)))

    def test_other_failures_are_raised(self):
        for error in (http_error(429), http_error(503), TimeoutError("timed out")):
            with mock.patch.object(security_release, "fetch_json", side_effect=error), self.assertRaises(OSError):
                image_published("node", (24, 24, 0))
        for answer in ([], {"message": "unexpected"}):
            with mock.patch.object(security_release, "fetch_json", return_value=answer), self.assertRaises(ValueError):
                image_published("node", (24, 24, 0))


class FindTest(CopiedRepository):
    def setUp(self):
        super().setUp()
        self.python = newer(self.current["python"], 2)
        self.node = newer(self.current["node"], 4)
        self.outputs: list[dict] = []
        patches = [
            mock.patch.object(
                security_release, "find_python", lambda now: (security_release.parse(self.python), ["PSF-2026-42"])
            ),
            mock.patch.object(
                security_release, "find_node", lambda now: (security_release.parse(self.node), ["security"])
            ),
            mock.patch.object(security_release, "write_output", lambda **values: self.outputs.append(values)),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_find(self, hub, all_heads=()) -> tuple[list[dict], str]:
        """hub は、Docker Hub の、イメージの名前ごとの応答。True ならタグがあり、例外なら投げる。"""

        def fetch_json(url, body=None):
            answer = hub["python" if "/library/python/" in url else "node"]
            if isinstance(answer, BaseException):
                raise answer
            return {"name": url.rsplit("/", 1)[1], "tag_status": "active"} if answer is True else answer

        FakeGitHub(all_heads=all_heads).patch(self)
        out = io.StringIO()
        with mock.patch.object(security_release, "fetch_json", fetch_json), contextlib.redirect_stdout(out):
            find(FakeGitHub.REPO, self.root)
        payload = self.outputs[-1]["payload"]
        return (decode(payload)["targets"] if payload else []), out.getvalue()

    def test_both_runtimes_are_proposed(self):
        targets, _ = self.run_find({"python": True, "node": True})
        self.assertEqual([(t["name"], t["version"]) for t in targets], [("python", self.python), ("node", self.node)])

    def test_docker_hub_failure_skips_only_that_runtime(self):
        for failure in (http_error(429), http_error(502), TimeoutError("timed out"), ["not", "a", "dict"]):
            self.outputs.clear()
            targets, out = self.run_find({"python": failure, "node": True})
            self.assertEqual([(t["name"], t["version"]) for t in targets], [("node", self.node)], failure)
            self.assertIn("::warning::python:", out)

    def test_unpublished_image_and_proposed_version_are_skipped(self):
        targets, out = self.run_find(
            {"python": http_error(404), "node": True}, all_heads=[f"security-release/node-{self.node}"]
        )
        self.assertEqual(targets, [])
        self.assertEqual(self.outputs[-1], {"payload": ""})
        self.assertIn("::notice::python:", out)
        self.assertIn("すでに出しています", out)


if __name__ == "__main__":
    unittest.main()
