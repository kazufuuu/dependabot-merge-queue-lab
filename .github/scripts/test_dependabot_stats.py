import unittest
from datetime import UTC, datetime, timedelta
from unittest import mock

import dependabot_stats
from dependabot_stats import PAGE, bot_logins, collect, kind_of, render, work_of
from test_dependabot_merge import dep, message

BOTS = {"dependabot", "github-actions", "automerge-app"}


def commit(body: str = "", author: str = "dependabot[bot]") -> dict:
    return {"messageBody": body, "authors": [{"login": author}]}


def stats_pr(*commits: dict, **overrides) -> dict:
    """gh pr list --json が返す PR の形。"""
    base = {
        "number": 1,
        "state": "MERGED",
        "createdAt": "2026-11-14T00:00:00Z",
        "mergedBy": {"login": "app/automerge-app", "is_bot": True},
        "labels": [{"name": "automerge"}],
        "reviews": [{"author": {"login": "automerge-app"}}],
        "commits": list(commits) or [commit(message(dep()))],
    }
    return {**base, **overrides}


class KindTest(unittest.TestCase):
    def test_patch(self):
        self.assertEqual(kind_of(stats_pr()), "patch")

    def test_minor(self):
        self.assertEqual(kind_of(stats_pr(commit(message(dep(update="minor"))))), "minor")

    def test_dev_minor(self):
        body = message(dep(update="minor", kind="direct:development"), dep(kind="direct:development"))
        self.assertEqual(kind_of(stats_pr(commit(body))), "minor（開発用）")

    def test_minor_with_a_production_dependency_is_not_dev(self):
        body = message(dep(update="minor", kind="direct:development"), dep())
        self.assertEqual(kind_of(stats_pr(commit(body))), "minor")

    def test_major(self):
        self.assertEqual(kind_of(stats_pr(commit(message(dep(update="major"))))), "major")

    def test_metadata_without_update_type_is_security(self):
        security = {"dependency-name": "zod", "dependency-type": "direct:production"}
        self.assertEqual(kind_of(stats_pr(commit(message(security)))), "security")

    def test_no_metadata_is_unknown(self):
        self.assertEqual(kind_of(stats_pr(commit("deps: bump zod"))), "不明")

    def test_metadata_in_a_later_commit_is_read(self):
        self.assertEqual(kind_of(stats_pr(commit("同期"), commit(message(dep(update="major"))))), "major")


class WorkTest(unittest.TestCase):
    def test_open(self):
        self.assertEqual(work_of(stats_pr(state="OPEN", mergedBy=None), BOTS), "開いたまま")

    def test_closed(self):
        self.assertEqual(work_of(stats_pr(state="CLOSED", mergedBy=None), BOTS), "閉じた")

    def test_auto_merged(self):
        self.assertEqual(work_of(stats_pr(), BOTS), "自動マージ")

    def test_merged_by_bot_without_label(self):
        self.assertEqual(work_of(stats_pr(labels=[]), BOTS), "人の操作なし")

    def test_human_commit(self):
        pr = stats_pr(commit(message(dep())), commit("直す", author="someone"))
        self.assertEqual(work_of(pr, BOTS), "人がファイルを直した")

    def test_human_review(self):
        pr = stats_pr(reviews=[{"author": {"login": "someone"}}])
        self.assertEqual(work_of(pr, BOTS), "人が承認かマージだけした")

    def test_human_merge(self):
        pr = stats_pr(mergedBy={"login": "someone", "is_bot": False}, reviews=[])
        self.assertEqual(work_of(pr, BOTS), "人が承認かマージだけした")

    def test_human_commit_wins_over_human_review(self):
        pr = stats_pr(commit("直す", author="someone"), reviews=[{"author": {"login": "someone"}}])
        self.assertEqual(work_of(pr, BOTS), "人がファイルを直した")


class BotLoginsTest(unittest.TestCase):
    def test_collects_bots_that_merged(self):
        prs = [stats_pr(), stats_pr(mergedBy={"login": "someone", "is_bot": False}), stats_pr(mergedBy=None)]
        self.assertEqual(bot_logins(prs), {"dependabot", "github-actions", "automerge-app"})


class RenderTest(unittest.TestCase):
    def test_counts_every_pr_in_the_heading_and_total(self):
        prs = [stats_pr(number=n) for n in range(3)] + [stats_pr(state="OPEN", mergedBy=None)]
        text = render(prs, 7)
        self.assertIn("直近 7 日、4 本", text)
        self.assertIn("| 合計 | 4 | 3 |", text)


class CollectTest(unittest.TestCase):
    NOW = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)

    def run_collect(self, created: list[datetime], days: int = 30) -> tuple[list[dict], list[tuple]]:
        """created の時刻に作られた PR があるとして、collect を動かす。gh は呼ばない。"""
        calls = []

        def fake(repo, start, end):
            calls.append((start, end))
            hits = [{"number": i, "createdAt": f"{t:%Y-%m-%dT%H:%M:%SZ}"} for i, t in enumerate(created) if start <= t <= end]
            return sorted(hits, key=lambda pr: pr["createdAt"], reverse=True)[:PAGE]

        with mock.patch.object(dependabot_stats, "list_prs", side_effect=fake):
            return collect("owner/repo", days, self.NOW), calls

    def test_fewer_than_a_page_is_one_call(self):
        prs, calls = self.run_collect([self.NOW - timedelta(days=1)] * 3)
        self.assertEqual(len(prs), 3)
        self.assertEqual(calls, [(self.NOW - timedelta(days=30), self.NOW)])

    def test_more_than_a_page_is_counted_in_full(self):
        # 同じ日に PAGE 本を超える PR が作られても、全部を数える。
        created = [self.NOW - timedelta(days=5, minutes=i) for i in range(PAGE + 5)]
        created += [self.NOW - timedelta(days=20, minutes=i) for i in range(PAGE)]
        prs, calls = self.run_collect(created)
        self.assertEqual(sorted(pr["number"] for pr in prs), list(range(len(created))))
        self.assertGreater(len(calls), 1)

    def test_too_many_in_one_second_stops_loudly(self):
        with self.assertRaises(SystemExit):
            self.run_collect([self.NOW - timedelta(days=1)] * PAGE)


if __name__ == "__main__":
    unittest.main()
