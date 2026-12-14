import unittest

from dependabot_triage import reasons
from test_dependabot_pr import dep, message

BOT = "dependabot[bot]"


def pull(commits=1, changed_files=1, base="main") -> dict:
    return {"commits": commits, "changed_files": changed_files, "base": {"ref": base, "repo": {"default_branch": "main"}}}


def commit(text: str, author=BOT, verified=True) -> dict:
    return {"author": {"login": author}, "commit": {"message": text, "verification": {"verified": verified}}}


def security(name: str, old: str, new: str) -> str:
    """セキュリティアップデートのコミットメッセージ。メタデータに種別が無い。"""
    item = {"dependency-name": name, "dependency-version": new, "dependency-type": "direct:production"}
    return message(item).replace("Bumps the patch group.", f"Bumps [{name}](https://example.com/{name}) from {old} to {new}.")


def check(text=None, files=("web/package-lock.json",), actor=BOT, dev_minor=False, **overrides) -> list[str]:
    commits = overrides.pop("commits", [commit(text or message(dep()))])
    return reasons(pull(changed_files=len(files), **overrides), commits, list(files), actor, dev_minor)


class ReasonsTest(unittest.TestCase):
    def test_patch_of_lockfile_only_is_auto(self):
        self.assertEqual(check(), [])

    def test_minor_goes_to_a_human(self):
        self.assertEqual(check(message(dep(update="minor"))), ["zod: minor は人が見ます"])

    def test_major_in_a_group_goes_to_a_human(self):
        self.assertEqual(check(message(dep("a"), dep("b", "major"))), ["b: major は人が見ます"])

    def test_dev_minor_is_auto_only_when_enabled(self):
        text = message(dep(update="minor", kind="direct:development"))
        self.assertEqual(check(text, dev_minor=True), [])
        self.assertTrue(check(text))
        self.assertTrue(check(message(dep(update="minor")), dev_minor=True))

    def test_other_files_go_to_a_human(self):
        found = check(files=("dependabot/Dockerfile", "infra/.terraform.lock.hcl"))
        self.assertEqual(found, ["ロックファイル以外が変わっています: dependabot/Dockerfile"])

    def test_files_that_cannot_all_be_read_go_to_a_human(self):
        self.assertTrue(reasons(pull(changed_files=101), [commit(message(dep()))], ["uv.lock"] * 100, BOT, False))
        self.assertTrue(check(files=()))

    def test_push_by_someone_else_goes_to_a_human(self):
        self.assertEqual(check(actor="someone"), ["head を push したのが Dependabot ではありません: someone"])

    def test_second_commit_goes_to_a_human(self):
        commits = [commit(message(dep())), commit("fix", author="someone")]
        found = reasons(pull(commits=2), commits, ["uv.lock"], BOT, False)
        self.assertEqual(found[:2], ["コミットが 2 個あります", "Dependabot の署名の無いコミットがあります"])

    def test_unverified_commit_goes_to_a_human(self):
        self.assertEqual(check(commits=[commit(message(dep()), verified=False)]), ["Dependabot の署名の無いコミットがあります"])

    def test_other_base_goes_to_a_human(self):
        self.assertEqual(check(base="release"), ["base が既定のブランチ（main）ではありません: release"])

    def test_message_without_metadata_goes_to_a_human(self):
        self.assertEqual(check("fix: something"), ["更新のメタデータを読めません"])

    def test_security_patch_is_auto(self):
        self.assertEqual(check(security("zod", "1.2.3", "1.2.4")), [])

    def test_security_minor_and_odd_versions_go_to_a_human(self):
        for old, new in (("1.2.3", "1.3.0"), ("1.2.3", "2.0.0"), ("1.2", "1.2.1"), ("1.2.3", "1.2.4rc1"), ("1.2.4", "1.2.3")):
            self.assertTrue(check(security("zod", old, new)), (old, new))


if __name__ == "__main__":
    unittest.main()
