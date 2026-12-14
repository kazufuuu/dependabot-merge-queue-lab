import contextlib
import io
import json
import unittest
from unittest import mock

import version_sync
import versions


def pr(**overrides) -> dict:
    base = {
        "number": 1,
        "head": "aaa",
        "head_pushers": ["dependabot[bot]"],
        "commits": [{"message": "", "author": "dependabot[bot]", "signed_by_github": True}],
        "files": [versions.SENTINEL],
        "files_truncated": False,
    }
    return {**base, **overrides}


class CandidateTest(unittest.TestCase):
    def test_sentinel_only_pr_from_dependabot_is_a_candidate(self):
        self.assertTrue(version_sync.is_candidate(pr()))

    def test_pr_touching_other_files_is_not(self):
        self.assertFalse(version_sync.is_candidate(pr(files=[versions.SENTINEL, ".python-version"])))
        self.assertFalse(version_sync.is_candidate(pr(files=["api/Dockerfile"])))

    def test_pr_already_synced_is_not(self):
        commit = {"message": "", "author": "dependabot[bot]", "signed_by_github": True}
        self.assertFalse(version_sync.is_candidate(pr(commits=[commit, commit])))

    def test_pr_pushed_by_human_is_not(self):
        self.assertFalse(version_sync.is_candidate(pr(head_pushers=["mallory"])))
        self.assertFalse(version_sync.is_candidate(pr(head_pushers=[])))

    def test_unsigned_commit_is_not(self):
        commit = {"message": "", "author": "dependabot[bot]", "signed_by_github": False}
        self.assertFalse(version_sync.is_candidate(pr(commits=[commit])))


def comment(login: str, body: str | None = None, user_type: str = "Bot") -> dict:
    """issues/<番号>/comments の要素。実物の #102 の形に合わせる。"""
    if body is None:
        body = (
            "A newer version of node exists, but since this PR has been edited by someone other than Dependabot "
            "I haven't updated it. You'll get a PR for the updated version as normal once this PR is merged."
        )
    return {"user": {"login": login, "type": user_type}, "created_at": "2026-11-23T00:40:34Z", "body": body}


TRIAGE = comment("github-actions[bot]", "自動マージの対象外です。レビューをお願いします。")
STALE = comment("dependabot[bot]")
NOTICE = comment("github-actions[bot]", version_sync.NOTICE)


class CommitMessageTest(unittest.TestCase):
    def test_commit_message_lets_dependabot_force_push(self):
        subject = version_sync.COMMIT_MESSAGE.splitlines()[0]
        self.assertTrue(subject.endswith("[dependabot skip]"))

    def test_synced_pr_is_still_not_a_candidate(self):
        # 目印を足しても、写したあとの PR はコミットが 2 つなので、もう一度写す対象にならない。
        dependabot = {"message": "", "author": "dependabot[bot]", "signed_by_github": True}
        synced = {"message": version_sync.COMMIT_MESSAGE, "author": "app[bot]", "signed_by_github": True}
        self.assertFalse(version_sync.is_candidate(pr(commits=[dependabot, synced])))


class NoticeTest(unittest.TestCase):
    def test_dependabot_saying_it_will_not_update_needs_a_notice(self):
        self.assertTrue(version_sync.needs_notice([TRIAGE, STALE]))

    def test_notice_is_given_only_once(self):
        self.assertFalse(version_sync.needs_notice([TRIAGE, STALE, NOTICE]))

    def test_new_dependabot_comment_after_the_notice_needs_another(self):
        self.assertTrue(version_sync.needs_notice([STALE, NOTICE, STALE]))

    def test_same_words_from_someone_else_do_not(self):
        self.assertFalse(version_sync.needs_notice([comment("mallory", user_type="User")]))
        self.assertFalse(version_sync.needs_notice([comment("github-actions[bot]")]))

    def test_other_comments_do_not(self):
        other = comment("dependabot[bot]", "Looks like this PR is already up-to-date with main!")
        self.assertFalse(version_sync.needs_notice([TRIAGE, other]))
        self.assertFalse(version_sync.needs_notice([]))

    def test_notice_text_from_someone_else_does_not_count(self):
        self.assertTrue(version_sync.needs_notice([STALE, comment("mallory", version_sync.NOTICE, "User")]))


class PayloadTest(unittest.TestCase):
    def test_payload_survives_the_round_trip(self):
        payload = {"number": 3, "head": "abc", "files": {".python-version": "3.13.99\n"}}
        self.assertEqual(version_sync.decode(version_sync.encode(payload)), payload)

    def test_allowed_files_pass(self):
        version_sync.validate_paths(sorted(version_sync.ALLOWED))

    def test_other_files_are_refused(self):
        for path in (".github/workflows/ci.yml", "pyproject.toml", "uv.lock", versions.SENTINEL, ".github/scripts/versions.py"):
            with self.assertRaises(version_sync.SyncError):
                version_sync.validate_paths([".python-version", path])



FAILURE = (
    f"{version_sync.FAIL_MARKER}。この PR は、Dependabot 用の Dockerfile（`dependabot/Dockerfile`）と管理場所が食い違ったままです。\n\n"
    "- 理由: x"
)


class FailureReportTest(unittest.TestCase):
    def test_same_report_after_other_comments_is_not_repeated(self):
        # 以前は最後のコメントだけを見ていたので、自動マージの workflow の知らせが後に入ると、同じ知らせを重ねていた。
        comments = [comment("github-actions[bot]", FAILURE), TRIAGE]
        self.assertTrue(version_sync.already_reported(comments, FAILURE))

    def test_line_endings_from_github_do_not_matter(self):
        comments = [comment("github-actions[bot]", FAILURE.replace("\n", "\r\n") + "\r\n")]
        self.assertTrue(version_sync.already_reported(comments, FAILURE))

    def test_new_reason_is_reported(self):
        comments = [comment("github-actions[bot]", FAILURE)]
        self.assertFalse(version_sync.already_reported(comments, FAILURE.replace("理由: x", "理由: y")))

    def test_same_text_from_someone_else_does_not_count(self):
        self.assertFalse(version_sync.already_reported([comment("mallory", FAILURE, "User")], FAILURE))
        self.assertFalse(version_sync.already_reported([], FAILURE))

    def test_report_reads_every_page_and_posts_once(self):
        posted = []

        def run(existing: list[dict]) -> list[tuple]:
            calls = []

            def fake_gh(*args, token=None):
                calls.append(args)
                if args[:2] == ("api", "--paginate"):
                    return "\n".join(json.dumps(c) for c in existing)
                posted.append(args[args.index("--body") + 1])
                return ""

            with mock.patch.object(version_sync, "gh", side_effect=fake_gh), contextlib.redirect_stdout(io.StringIO()):
                version_sync.report_failure("owner/repo", "5", Exception("x"))
            return calls

        first = run([TRIAGE])
        self.assertEqual(first[0][:3], ("api", "--paginate", "repos/owner/repo/issues/5/comments?per_page=100"))
        self.assertEqual(len(posted), 1)
        # 知らせのあとに、ほかのコメントが入っても、同じ知らせは重ねない。
        again = run([TRIAGE, comment("github-actions[bot]", posted[0]), TRIAGE])
        self.assertEqual(len(again), 1)
        self.assertEqual(len(posted), 1)

if __name__ == "__main__":
    unittest.main()
