import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import dependabot_merge
from dependabot_merge import (
    LABEL_AUTO,
    LABEL_HUMAN,
    Plan,
    Policy,
    apply_triage,
    check_state,
    classify,
    fetch_pull_requests,
    normalize,
    parse_updated_dependencies,
    plan_for,
    queue_removal,
)

POLICY = Policy(
    required_check="all-green",
    ci_workflow="ci.yml",
    lockfiles=("uv.lock", "package-lock.json", ".terraform.lock.hcl"),
)
DEV_MINOR = Policy(**{**POLICY.__dict__, "dev_minor": True})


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


def pr(**overrides) -> dict:
    base = {
        "id": "PR_1",
        "number": 1,
        "head": "aaa",
        "base": "main",
        "default_branch": "main",
        "head_pushers": ["dependabot[bot]"],
        "labels": [],
        "commits": [
            {"message": message(dep()), "author": "dependabot[bot]", "signed_by_github": True, "pushers": ["dependabot[bot]"]}
        ],
        "files": ["web/package-lock.json"],
        "files_truncated": False,
        "approved_commits": [],
        "check": "success",
        "in_merge_queue": False,
        "auto_merge_enabled": False,
        "queue_removal": None,
    }
    return {**base, **overrides}


def with_deps(*deps: dict, **overrides) -> dict:
    commit = {"message": message(*deps), "author": "dependabot[bot]", "signed_by_github": True}
    return pr(commits=[commit], **overrides)


class ParseTest(unittest.TestCase):
    def test_reads_every_dependency(self):
        deps = parse_updated_dependencies(message(dep("a"), dep("b", "minor", "minor")))
        self.assertEqual([d["dependency-name"] for d in deps], ["a", "b"])
        self.assertEqual(deps[1]["update-type"], "version-update:semver-minor")
        self.assertEqual(deps[1]["dependency-group"], "minor")

    def test_message_without_metadata(self):
        self.assertEqual(parse_updated_dependencies("fix: something"), [])


class ClassifyTest(unittest.TestCase):
    def test_patch_group_with_lockfile_only_is_auto(self):
        self.assertTrue(classify(pr(), POLICY).auto)

    def test_nested_lockfiles_are_lockfiles(self):
        files = ["uv.lock", "api/uv.lock", "infra/.terraform.lock.hcl"]
        self.assertTrue(classify(pr(files=files), POLICY).auto)

    def test_manifest_change_is_human(self):
        decision = classify(pr(files=["web/package-lock.json", "web/package.json"]), POLICY)
        self.assertFalse(decision.auto)
        self.assertIn("web/package.json", decision.reasons[0])

    def test_minor_is_human(self):
        self.assertFalse(classify(with_deps(dep(update="minor", group="minor")), POLICY).auto)

    def test_minor_inside_patch_group_is_human(self):
        self.assertFalse(classify(with_deps(dep(), dep("b", update="minor")), POLICY).auto)

    def test_ungrouped_patch_with_update_type_is_auto(self):
        self.assertTrue(classify(with_deps(dep(group=None)), POLICY).auto)

    def test_ungrouped_major_is_human(self):
        self.assertFalse(classify(with_deps(dep(update="major", group=None)), POLICY).auto)

    def test_group_name_does_not_decide(self):
        # グループは PR のまとめ方。範囲は、種別と依存の種類で決める。
        self.assertTrue(classify(with_deps(dep(group="everything")), POLICY).auto)
        self.assertFalse(classify(with_deps(dep(update="minor", group="patch")), POLICY).auto)

    def test_dev_minor_is_human_by_default(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        self.assertFalse(classify(target, POLICY).auto)

    def test_dev_minor_is_auto_when_enabled(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        self.assertTrue(classify(target, DEV_MINOR).auto)

    def test_production_minor_is_human_even_when_dev_minor_enabled(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:production"))
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_indirect_minor_is_human_even_when_dev_minor_enabled(self):
        target = with_deps(dep(update="minor", group=None, kind="indirect"))
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_major_is_human_even_when_dev_minor_enabled(self):
        target = with_deps(dep(update="major", group=None, kind="direct:development"))
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_dev_minor_with_manifest_change_is_human(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        target["files"] = ["web/package.json", "web/package-lock.json"]
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_dev_minor_metadata_in_an_unsigned_commit_is_human(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        target["commits"][0].update(author="mallory", signed_by_github=False)
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_dev_minor_metadata_pushed_by_a_person_is_human(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        target["head_pushers"] = ["mallory"]
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_dev_minor_with_a_second_commit_is_human(self):
        target = with_deps(dep(update="minor", group=None, kind="direct:development"))
        target["commits"].append({"message": "", "author": "mallory", "signed_by_github": False, "pushers": ["mallory"]})
        self.assertFalse(classify(target, DEV_MINOR).auto)

    def test_commit_by_someone_else_is_human(self):
        commit = {"message": message(dep()), "author": "mallory", "signed_by_github": True}
        self.assertFalse(classify(pr(commits=[commit]), POLICY).auto)

    def test_unsigned_commit_is_human(self):
        commit = {"message": message(dep()), "author": "dependabot[bot]", "signed_by_github": False}
        self.assertFalse(classify(pr(commits=[commit]), POLICY).auto)

    def test_extra_commit_is_human(self):
        good = {"message": message(dep()), "author": "dependabot[bot]", "signed_by_github": True}
        self.assertFalse(classify(pr(commits=[good, good]), POLICY).auto)

    def test_dependabot_commit_pushed_by_human_is_human(self):
        decision = classify(pr(head_pushers=["mallory"]), POLICY)
        self.assertFalse(decision.auto)
        self.assertIn("mallory", decision.reasons[0])

    def test_reopened_by_human_is_human(self):
        self.assertFalse(classify(pr(head_pushers=["dependabot[bot]", "mallory"]), POLICY).auto)

    def test_unknown_pusher_with_finished_check_is_human(self):
        self.assertFalse(classify(pr(head_pushers=[]), POLICY).auto)

    def test_unknown_pusher_while_check_is_pending_waits(self):
        self.assertTrue(classify(pr(head_pushers=[], check="pending"), POLICY).auto)

    def test_missing_metadata_is_human(self):
        commit = {"message": "bump", "author": "dependabot[bot]", "signed_by_github": True}
        self.assertFalse(classify(pr(commits=[commit]), POLICY).auto)

    def test_too_many_files_is_human(self):
        self.assertFalse(classify(pr(files_truncated=True), POLICY).auto)

    def test_base_other_than_default_branch_is_human(self):
        # 書き込み権限のある人が base を替えた PR。App がそのブランチへ承認とマージをしない。
        decision = classify(pr(base="release"), POLICY)
        self.assertFalse(decision.auto)
        self.assertIn("release", decision.reasons[0])


def node(author: str, signature: dict | None, timeline: list[dict] | None = None) -> dict:
    """GraphQL が返す PR の形（QUERY と同じ項目）。コミットの作者と署名、タイムラインを変えられる。"""
    commit = {"oid": "aaa", "message": message(dep()), "author": {"user": {"login": author}}, "signature": signature}
    return {
        "id": "PR_1",
        "number": 1,
        "headRefOid": "aaa",
        "headRefName": "dependabot/uv/zod",
        "baseRefName": "main",
        "baseRepository": {"defaultBranchRef": {"name": "main"}},
        "isCrossRepository": False,
        "author": {"__typename": "Bot", "login": "dependabot"},
        "labels": {"nodes": []},
        "latestReviews": {"nodes": []},
        "commits": {"totalCount": 1, "nodes": [{"commit": commit}]},
        "statusCheckRollup": None,
        "files": {"totalCount": 1, "nodes": [{"path": "uv.lock"}]},
        "mergeQueueEntry": None,
        "autoMergeRequest": None,
        "timelineItems": {"nodes": timeline or []},
    }


class SignatureTest(unittest.TestCase):
    def signed(self, author: str, signature: dict | None) -> bool:
        return normalize(node(author, signature), POLICY, {"aaa": ["dependabot[bot]"]})["commits"][0]["signed_by_github"]

    def test_commit_signed_by_github_counts(self):
        self.assertTrue(self.signed("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": True}))

    def test_commit_signed_with_a_personal_key_does_not_count(self):
        # 作者を Dependabot と偽り、人が自分の鍵で署名したコミット。署名は有効でも対象にしない。
        self.assertFalse(self.signed("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": False}))

    def test_unsigned_commit_does_not_count(self):
        self.assertFalse(self.signed("dependabot[bot]", None))


class NormalizeTest(unittest.TestCase):
    def test_base_and_queue_removal_are_read(self):
        target = node("dependabot[bot]", None, [added(), removed("ci_failure")])
        target["baseRefName"] = "release"
        result = normalize(target, POLICY, {})
        self.assertEqual((result["id"], result["base"], result["default_branch"]), ("PR_1", "release", "main"))
        self.assertEqual(result["queue_removal"], "ci_failure")


def force_pushed() -> dict:
    return {"__typename": "HeadRefForcePushedEvent"}


def added() -> dict:
    return {"__typename": "AddedToMergeQueueEvent"}


def removed(reason: str | None) -> dict:
    return {"__typename": "RemovedFromMergeQueueEvent", "reason": reason}


class QueueRemovalTest(unittest.TestCase):
    """タイムラインから、今の head がキューから外されたままかを読む。"""

    def test_no_queue_events(self):
        self.assertIsNone(queue_removal([]))
        self.assertIsNone(queue_removal([force_pushed()]))

    def test_still_in_queue(self):
        self.assertIsNone(queue_removal([added()]))

    def test_removed_after_added(self):
        self.assertEqual(queue_removal([force_pushed(), added(), removed("ci_failure")]), "ci_failure")

    def test_reason_is_lowered(self):
        self.assertEqual(queue_removal([added(), removed("CI_TIMEOUT")]), "ci_timeout")

    def test_missing_reason_still_counts(self):
        self.assertEqual(queue_removal([added(), removed(None)]), "不明")

    def test_manual_removal(self):
        self.assertEqual(queue_removal([added(), removed("manual")]), "manual")

    def test_merged_is_not_a_removal(self):
        # 実物のタイムラインで、マージされた PR に残る形。
        self.assertIsNone(queue_removal([added(), removed("merged")]))

    def test_removal_of_an_earlier_head_is_ignored(self):
        self.assertIsNone(queue_removal([added(), removed("ci_failure"), force_pushed()]))

    def test_removal_before_adding_the_current_head_is_ignored(self):
        # push で前の head がキューから外れた記録が、force push の後に並んでも、今の head のものにしない。
        self.assertIsNone(queue_removal([added(), force_pushed(), removed("manual")]))

    def test_added_again_after_removal(self):
        self.assertIsNone(queue_removal([added(), removed("manual"), added()]))

    def test_removed_again_after_readding(self):
        self.assertEqual(queue_removal([added(), removed("manual"), added(), removed("ci_failure")]), "ci_failure")


def runtime_pr(**overrides) -> dict:
    """Dependabot が Dependabot 用の Dockerfile の python を上げ、バージョンの同期が管理場所の変更を足した PR。"""
    first = {
        "message": message(dep("python")),
        "author": "dependabot[bot]",
        "signed_by_github": True,
        "pushers": ["dependabot[bot]"],
    }
    second = {"message": "バージョンの管理場所を合わせる", "author": "sync-app[bot]", "signed_by_github": True, "pushers": ["sync-app[bot]"]}
    base = {
        "commits": [first, second],
        "head_pushers": ["sync-app[bot]"],
        "files": ["dependabot/Dockerfile", ".python-version"],
    }
    return pr(**{**base, **overrides})


class RuntimeTest(unittest.TestCase):
    """Python と Node のランタイムの更新は、patch でも人が判断する。"""

    def test_patch_with_sync_commit_is_human(self):
        self.assertFalse(classify(runtime_pr(), POLICY).auto)

    def test_patch_before_sync_is_human(self):
        target = runtime_pr()
        target["commits"] = target["commits"][:1]
        target["files"] = ["dependabot/Dockerfile"]
        target["head_pushers"] = ["dependabot[bot]"]
        self.assertFalse(classify(target, POLICY).auto)


def security_message(*changes: tuple[str, str, str], kind="direct:production") -> str:
    """セキュリティアップデートのコミットメッセージ。グループも種別も書かれない。"""
    if len(changes) == 1:
        name, old, new = changes[0]
        prose = [f"Bumps [{name}](https://github.com/example/{name}) from {old} to {new}."]
    else:
        prose = ["Bumps several dependencies. These dependencies need to be updated together.", ""]
        for name, old, new in changes:
            prose += [f"Updates `{name}` from {old} to {new}", "- [Release notes](https://example.com)", ""]
    lines = ["Bump something", "", *prose, "", "---", "updated-dependencies:"]
    for name, _, new in changes:
        lines += [f'- dependency-name: "{name}"', f"  dependency-version: {new}", f"  dependency-type: {kind}"]
    return "\n".join([*lines, "...", "", "Signed-off-by: dependabot[bot] <support@github.com>"])


def security_pr(*changes: tuple[str, str, str], **overrides) -> dict:
    target = pr(**overrides)
    target["commits"][0]["message"] = security_message(*changes)
    return target


class SecurityUpdateTest(unittest.TestCase):
    """セキュリティアップデートは、通常の更新と同じ条件で扱う。違いは cooldown だけ。"""

    def test_patch_is_auto(self):
        self.assertTrue(classify(security_pr(("jinja2", "3.1.4", "3.1.6")), POLICY).auto)

    def test_several_patches_are_auto(self):
        target = security_pr(("@vitest/mocker", "5.0.0", "5.0.3"), ("vitest", "5.0.0", "5.0.3"))
        self.assertTrue(classify(target, POLICY).auto)

    def test_minor_is_human(self):
        self.assertFalse(classify(security_pr(("vitest", "5.0.0", "5.1.0")), POLICY).auto)

    def test_major_is_human(self):
        self.assertFalse(classify(security_pr(("vitest", "5.0.9", "6.0.0")), POLICY).auto)

    def test_one_minor_among_patches_is_human(self):
        target = security_pr(("a", "1.0.0", "1.0.1"), ("b", "1.0.0", "1.1.0"))
        self.assertFalse(classify(target, POLICY).auto)

    def test_downgrade_is_human(self):
        self.assertFalse(classify(security_pr(("jinja2", "3.1.6", "3.1.4")), POLICY).auto)

    def test_version_that_is_not_three_numbers_is_human(self):
        self.assertFalse(classify(security_pr(("a", "1.0.0", "1.0.1rc1")), POLICY).auto)
        self.assertFalse(classify(security_pr(("a", "1.0", "1.0.1")), POLICY).auto)

    def test_prose_that_disagrees_with_metadata_is_human(self):
        target = security_pr(("jinja2", "3.1.4", "3.1.6"))
        target["commits"][0]["message"] = target["commits"][0]["message"].replace(
            "dependency-version: 3.1.6", "dependency-version: 4.0.0"
        )
        self.assertFalse(classify(target, POLICY).auto)

    def test_missing_prose_is_human(self):
        target = security_pr(("jinja2", "3.1.4", "3.1.6"))
        target["commits"][0]["message"] = target["commits"][0]["message"].replace("Bumps [jinja2]", "Raises [jinja2]")
        self.assertFalse(classify(target, POLICY).auto)

    def test_manifest_change_is_human(self):
        target = security_pr(("jinja2", "3.1.4", "3.1.6"), files=["api/pyproject.toml", "api/uv.lock"])
        self.assertFalse(classify(target, POLICY).auto)

    def test_message_copied_into_an_unsigned_commit_is_human(self):
        target = security_pr(("jinja2", "3.1.4", "3.1.6"))
        target["commits"][0].update(author="mallory", signed_by_github=False)
        self.assertFalse(classify(target, POLICY).auto)

    def test_message_copied_and_pushed_by_a_person_is_human(self):
        target = security_pr(("jinja2", "3.1.4", "3.1.6"), head_pushers=["mallory"])
        self.assertFalse(classify(target, POLICY).auto)

    def test_failed_check_goes_to_human(self):
        plan = plan_for(security_pr(("jinja2", "3.1.4", "3.1.6"), check="failure"), POLICY)
        self.assertFalse(plan.approve or plan.enqueue)


class PlanTest(unittest.TestCase):
    def test_auto_with_green_check_is_approved_labeled_and_enqueued(self):
        plan = plan_for(pr(), POLICY)
        self.assertTrue(plan.approve and plan.enqueue)
        self.assertEqual(plan.add_labels, [LABEL_AUTO])

    def test_auto_with_pending_check_waits(self):
        self.assertTrue(plan_for(pr(check="pending"), POLICY).is_noop())

    def test_auto_with_failed_check_goes_to_human(self):
        plan = plan_for(pr(check="failure"), POLICY)
        self.assertFalse(plan.approve or plan.enqueue)
        self.assertEqual(plan.add_labels, [LABEL_HUMAN])
        self.assertIn("必須のチェックが落ちました", plan.comment)

    def test_queued_pr_is_left_alone(self):
        target = pr(labels=[LABEL_AUTO], approved_commits=["aaa"], in_merge_queue=True)
        self.assertTrue(plan_for(target, POLICY).is_noop())

    def test_reserved_pr_with_approved_head_is_left_alone(self):
        target = pr(labels=[LABEL_AUTO], approved_commits=["aaa"], auto_merge_enabled=True)
        self.assertTrue(plan_for(target, POLICY).is_noop())

    def test_reserved_pr_rebased_is_approved_again(self):
        # auto-merge の予約だけが残ったまま rebase された。予約を外し、承認からやり直す。
        target = pr(head="bbb", labels=[LABEL_AUTO], approved_commits=["aaa"], auto_merge_enabled=True)
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.disable_auto_merge and plan.approve and plan.enqueue)

    def test_reserved_pr_rebased_waits_for_ci(self):
        target = pr(head="bbb", approved_commits=["aaa"], auto_merge_enabled=True, check="pending")
        self.assertTrue(plan_for(target, POLICY).is_noop())

    def test_human_pr_in_queue_is_dequeued(self):
        # キューに入ったあとで、Dependabot 以外が head を押した。予約を外すだけでは、キューに残る。
        target = pr(head_pushers=["mallory"], labels=[LABEL_AUTO], in_merge_queue=True, auto_merge_enabled=True)
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.dequeue)
        self.assertFalse(plan.approve or plan.enqueue)
        self.assertEqual(plan.add_labels, [LABEL_HUMAN])

    def test_human_pr_with_reservation_only_disables_auto_merge(self):
        target = pr(head_pushers=["mallory"], auto_merge_enabled=True)
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.disable_auto_merge)
        self.assertFalse(plan.dequeue)

    def test_approved_but_unqueued_pr_is_requeued(self):
        # 承認済みで、キューにも auto-merge にも入っていない（投入が失敗した／外れた）。
        # CI は success なので、人に回さず、もう一度キューへの投入をやり直す。
        plan = plan_for(pr(labels=[LABEL_AUTO], approved_commits=["aaa"]), POLICY)
        self.assertTrue(plan.approve and plan.enqueue)

    def test_requeue_happens_even_after_a_human_label(self):
        # 一度 human のラベルが付いても、App の承認があり head が同じなら、やり直す。
        target = pr(labels=[LABEL_HUMAN], approved_commits=["aaa"])
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.approve and plan.enqueue)
        self.assertEqual(plan.remove_labels, [LABEL_HUMAN])

    def test_removed_by_queue_ci_goes_to_human(self):
        # マージキューの CI は別の SHA で動くので、キューで落ちても head のチェックは success のまま。
        # タイムラインの外された記録を見て、入れ直さずに人に回す。
        target = pr(labels=[LABEL_AUTO], approved_commits=["aaa"], queue_removal="ci_failure")
        plan = plan_for(target, POLICY)
        self.assertFalse(plan.approve or plan.enqueue)
        self.assertEqual(plan.add_labels, [LABEL_HUMAN])
        self.assertIn("ci_failure", plan.comment)

    def test_removed_by_hand_goes_to_human(self):
        target = pr(labels=[LABEL_AUTO], approved_commits=["aaa"], queue_removal="manual")
        plan = plan_for(target, POLICY)
        self.assertFalse(plan.approve or plan.enqueue)
        self.assertIn("手で外されました", plan.comment)

    def test_readded_after_removal_is_left_alone(self):
        # 人が外して入れ直した。キューに入っている間は、そのままにする。
        target = pr(labels=[LABEL_AUTO], approved_commits=["aaa"], in_merge_queue=True, queue_removal=None)
        self.assertTrue(plan_for(target, POLICY).is_noop())

    def test_new_head_after_rebase_starts_over(self):
        target = pr(head="bbb", labels=[LABEL_HUMAN], approved_commits=["aaa"])
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.approve and plan.enqueue)
        self.assertEqual(plan.remove_labels, [LABEL_HUMAN])

    def test_human_pr_gets_label_and_comment_once(self):
        target = with_deps(dep(update="minor", group="minor"))
        plan = plan_for(target, POLICY)
        self.assertEqual(plan.add_labels, [LABEL_HUMAN])
        self.assertIsNotNone(plan.comment)
        again = with_deps(dep(update="minor", group="minor"), labels=[LABEL_HUMAN])
        self.assertTrue(plan_for(again, POLICY).is_noop())

    def test_push_by_human_cancels_reserved_merge(self):
        commit = {"message": message(dep()), "author": "mallory", "signed_by_github": False}
        target = pr(commits=[commit], labels=[LABEL_AUTO], auto_merge_enabled=True)
        plan = plan_for(target, POLICY)
        self.assertTrue(plan.disable_auto_merge)
        self.assertEqual(plan.remove_labels, [LABEL_AUTO])
        self.assertFalse(plan.approve or plan.enqueue)



def rollup(*contexts):
    return {"contexts": {"nodes": list(contexts)}}


def check_run(status, conclusion, name="all-green"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion}


def status_context(name="all-green"):
    return {"__typename": "StatusContext", "name": name}


class CheckStateTest(unittest.TestCase):
    def test_no_rollup_is_pending(self):
        self.assertEqual(check_state(None, "all-green"), "pending")

    def test_no_matching_check_run_is_pending(self):
        # 名前の合う CheckRun が無い。StatusContext は数えない。
        self.assertEqual(check_state(rollup(status_context(), check_run("COMPLETED", "SUCCESS", "other")), "all-green"), "pending")

    def test_in_progress_is_pending(self):
        self.assertEqual(check_state(rollup(check_run("IN_PROGRESS", None)), "all-green"), "pending")

    def test_completed_success_is_success(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "SUCCESS")), "all-green"), "success")

    def test_completed_failure_is_failure(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "FAILURE")), "all-green"), "failure")

    def test_neutral_is_not_success(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "NEUTRAL")), "all-green"), "failure")

    def test_several_runs_all_success(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "SUCCESS"), check_run("COMPLETED", "SUCCESS")), "all-green"), "success")

    def test_several_runs_one_failure(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "SUCCESS"), check_run("COMPLETED", "FAILURE")), "all-green"), "failure")

    def test_one_run_still_running_makes_it_pending(self):
        self.assertEqual(check_state(rollup(check_run("COMPLETED", "SUCCESS"), check_run("IN_PROGRESS", None)), "all-green"), "pending")

    def test_status_context_with_same_name_is_ignored(self):
        # 同じ名前の StatusContext（人が貼れる commit status）は、判定に使わない。
        self.assertEqual(check_state(rollup(status_context(), check_run("COMPLETED", "SUCCESS")), "all-green"), "success")


def pr_node(branch: str) -> dict:
    """fetch_nodes が返す、Dependabot の PR の形。"""
    return {**node("dependabot[bot]", {"isValid": True, "wasSignedByGitHub": True}), "headRefName": branch}


def workflow_run(branch: str, actor: str, repo: str = "owner/repo") -> dict:
    return {"head_branch": branch, "head_repository": {"full_name": repo}, "actor": {"login": actor}}


class FetchPullRequestsTest(unittest.TestCase):
    def head_pushers(self, branch: str, *runs: dict) -> list[str]:
        response = json.dumps({"total_count": len(runs), "workflow_runs": list(runs)})
        with (
            mock.patch.object(dependabot_merge, "fetch_nodes", return_value=[pr_node(branch)]),
            mock.patch.object(dependabot_merge, "gh", return_value=response) as gh,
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


class ApplyTriageTest(unittest.TestCase):
    def test_dequeue_failure_does_not_stop_labels_and_comment(self):
        plan = Plan(1, "人が見る", dequeue=True, remove_labels=[LABEL_AUTO], add_labels=[LABEL_HUMAN], comment="c")
        calls = []

        def fake_gh(*args, token=None):
            calls.append(args)
            if args[:2] == ("api", "graphql"):
                raise RuntimeError("forbidden")
            return ""

        with mock.patch.object(dependabot_merge, "gh", side_effect=fake_gh), self.assertRaises(RuntimeError):
            apply_triage(plan, pr(), "owner/repo")
        self.assertIn("dequeuePullRequest", calls[0][3])
        self.assertIn("id=PR_1", calls[0])
        self.assertEqual([c[1] for c in calls[1:]], ["edit", "edit", "comment"])



class MainTest(unittest.TestCase):
    """1 本の PR で失敗しても、残りの PR を続け、最後に 0 以外で終わる。"""

    def run_main(self, mode: str, pulls: list[dict], errors=(), apply=None, token=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        output = Path(directory.name) / "output.txt"
        output.touch()

        def fake_fetch(repo, policy, errors_out=None):
            errors_out.extend(errors)
            return pulls

        env = {
            "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_OUTPUT": str(output),
            "AUTOMERGE_APP_ID": "1",
            "AUTOMERGE_APP_PRIVATE_KEY": "key",
        }
        with (
            mock.patch.dict(os.environ, env),
            mock.patch.object(sys, "argv", ["dependabot_merge.py", mode]),
            mock.patch.object(dependabot_merge, "fetch_pull_requests", side_effect=fake_fetch),
            mock.patch.object(dependabot_merge, "apply_triage", side_effect=apply) as triage,
            mock.patch.object(dependabot_merge, "apply_merge", side_effect=apply) as merge,
            mock.patch.object(dependabot_merge, "app_token", side_effect=token or (lambda *a: "t")) as app,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            code = dependabot_merge.main()
        return code, output.read_text(), triage, merge, app, stdout.getvalue()

    def human(self, number: int) -> dict:
        return pr(number=number, head_pushers=["mallory"])

    def test_one_failing_pr_does_not_stop_the_rest(self):
        def apply(plan, pr, repo, *rest):
            if plan.number == 1:
                raise RuntimeError("boom")

        pulls = [self.human(1), self.human(2), pr(number=3)]
        code, output, triage, _, _, stdout = self.run_main("triage", pulls, apply=apply)
        self.assertEqual(code, 1)
        self.assertEqual([c.args[0].number for c in triage.call_args_list], [1, 2, 3])
        self.assertEqual(output, "to_merge=1\n")
        self.assertIn("#1: RuntimeError: boom", stdout)

    def test_unexpected_error_in_one_pr_is_caught_too(self):
        broken = pr(number=1)
        del broken["commits"]  # 判定の途中で KeyError になる
        code, output, triage, _, _, stdout = self.run_main("triage", [broken, self.human(2)])
        self.assertEqual(code, 1)
        self.assertEqual([c.args[0].number for c in triage.call_args_list], [2])
        self.assertEqual(output, "to_merge=0\n")
        self.assertIn("#1: KeyError", stdout)

    def test_pr_that_could_not_be_read_fails_the_run(self):
        code, output, triage, _, _, stdout = self.run_main("triage", [self.human(2)], errors=[(7, RuntimeError("gh"))])
        self.assertEqual(code, 1)
        self.assertEqual(triage.call_count, 1)
        self.assertEqual(output, "to_merge=0\n")
        self.assertIn("#7: RuntimeError: gh", stdout)

    def test_merge_continues_after_a_failure(self):
        def apply(plan, pr, repo, *rest):
            if plan.number == 1:
                raise RuntimeError("boom")

        code, _, _, merge, app, _ = self.run_main("merge", [pr(number=1), pr(number=2)], apply=apply)
        self.assertEqual(code, 1)
        self.assertEqual([c.args[0].number for c in merge.call_args_list], [1, 2])
        self.assertEqual(app.call_args.args[3], dependabot_merge.MERGE_PERMISSIONS)

    def test_no_failure_is_zero(self):
        code, output, *_ = self.run_main("triage", [self.human(1), pr(number=2)])
        self.assertEqual(code, 0)
        self.assertEqual(output, "to_merge=1\n")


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
            mock.patch.object(dependabot_merge, "fetch_nodes", return_value=nodes),
            mock.patch.object(dependabot_merge, "gh", side_effect=fake_gh),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            pulls = fetch_pull_requests("owner/repo", POLICY, errors)
        self.assertEqual([p["number"] for p in pulls], [2])
        self.assertEqual([(n, str(e)) for n, e in errors], [(1, "rate limited")])

    def test_without_an_error_list_the_error_is_raised(self):
        with (
            mock.patch.object(dependabot_merge, "fetch_nodes", return_value=[pr_node("dependabot/a")]),
            mock.patch.object(dependabot_merge, "gh", side_effect=RuntimeError("rate limited")),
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
            mock.patch.object(dependabot_merge.subprocess, "run", return_value=signed),
            mock.patch.object(dependabot_merge.urllib.request, "urlopen", side_effect=fake_urlopen),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(dependabot_merge.app_token("owner/repo", "1", "key", permissions), "ghs_x")
        self.assertEqual(requests[1].full_url, "https://api.github.com/app/installations/5/access_tokens")
        return json.loads(requests[1].data)

    def test_only_the_given_permissions_are_asked_for(self):
        body = self.request_body({"contents": "write", "metadata": "read"})
        self.assertEqual(body, {"repositories": ["repo"], "permissions": {"contents": "write", "metadata": "read"}})

    def test_empty_permissions_are_refused(self):
        with self.assertRaises(RuntimeError):
            dependabot_merge.app_token("owner/repo", "1", "key", {})

    def test_every_permission_set_is_within_what_the_app_has(self):
        # App が持たない権限を頼むと、トークンを作れない。settings.json の app と比べる。
        import security_release
        import version_sync

        settings = Path(__file__).resolve().parents[1] / "repo-settings" / "settings.json"
        granted = json.loads(settings.read_text())["app"]["permissions"]
        levels = {"read": 1, "write": 2}
        for permissions in (
            dependabot_merge.MERGE_PERMISSIONS,
            version_sync.PUSH_PERMISSIONS,
            security_release.OPEN_PERMISSIONS,
        ):
            for name, level in permissions.items():
                self.assertIn(name, granted)
                self.assertLessEqual(levels[level], levels[granted[name]], name)


if __name__ == "__main__":
    unittest.main()
