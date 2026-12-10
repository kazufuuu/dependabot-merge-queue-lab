"""実験用の仮のテスト。実験が終わったら消す。

マージキューの CI（merge_group）でだけ落ちる PR を作り、キューから外れた PR が人に回るかを実物で確かめる。
ruff のロックを 0.17.5 に下げてある。Dependabot が出す ruff の patch の PR は、PR の CI は通り、キューの CI で落ちる。
"""

import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class QueueExperimentTest(unittest.TestCase):
    def test_ruff_stays_at_the_lowered_version_in_the_merge_queue(self):
        if os.environ.get("GITHUB_EVENT_NAME") != "merge_group":
            self.skipTest("マージキューの CI でだけ確かめる")
        found = re.search(r'name = "ruff"\nversion = "([^"]+)"', (ROOT / "uv.lock").read_text())
        self.assertEqual(found.group(1), "0.17.5", "実験: キューの CI で、ruff の更新を落とす")


if __name__ == "__main__":
    unittest.main()
