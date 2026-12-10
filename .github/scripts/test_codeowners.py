"""CODEOWNERS で、すべてのファイルに個人のコード所有者がいることを確かめる。

コード所有者の無いファイルがあると、そのファイルだけを変える PR は、コード所有者のレビューなしで通る。
"""

import unittest
from pathlib import Path

CODEOWNERS = Path(__file__).resolve().parents[2] / ".github" / "CODEOWNERS"


def read_rules() -> list[tuple[str, list[str]]]:
    rules = []
    for line in CODEOWNERS.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            pattern, *owners = line.split()
            rules.append((pattern, owners))
    return rules


class CodeownersTest(unittest.TestCase):
    def test_every_file_has_an_owner(self):
        rules = read_rules()
        self.assertEqual(rules[0][0], "*")
        for pattern, owners in rules:
            self.assertTrue(owners, f"{pattern} にコード所有者がいません")

    def test_owners_are_individuals(self):
        # team（@org/team）は使わない。個人を書く。
        for _, owners in read_rules():
            for owner in owners:
                self.assertRegex(owner, r"^@[A-Za-z0-9-]+$")


if __name__ == "__main__":
    unittest.main()
