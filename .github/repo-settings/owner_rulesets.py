#!/usr/bin/env python3
"""所有者のレビューを求める ruleset を作って、JSON で出す。

使い方: .github/repo-settings/owner_rulesets.py <owner>/<repo> <出力先のディレクトリ>

owners: すべての PR に、CODEOWNERS の所有者のレビューを求める。自動マージの App だけを対象から外す。
PR、承認 1 件、必須のチェック、マージキューは ruleset main が求め、App も外さない。
App が所有者のレビューなしで通せる PR を、ロックファイルだけの Dependabot の PR に絞るのは、
振り分けの判定（.github/scripts/dependabot_merge.py）が行う。
App の名前は .github/scripts/policy.json から読む。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

POLICY = Path(__file__).resolve().parent.parent / "scripts" / "policy.json"


def gh_id(path: str) -> int | None:
    """ID を返す。見つからなければ None。"""
    result = subprocess.run(["gh", "api", path, "--jq", ".id"], capture_output=True, text=True, check=False)
    return int(result.stdout) if result.returncode == 0 else None


def ruleset(exempt_app: int | None) -> dict:
    actors = [{"actor_id": exempt_app, "actor_type": "Integration", "bypass_mode": "exempt"}] if exempt_app else []
    return {
        "name": "owners",
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": actors,
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": 1,
                    "require_code_owner_review": True,
                    "require_last_push_approval": False,
                    "dismiss_stale_reviews_on_push": False,
                    "required_review_thread_resolution": False,
                    "allowed_merge_methods": ["squash"],
                },
            }
        ],
    }


def main() -> int:
    out = Path(sys.argv[2])
    app = json.loads(POLICY.read_text())["app"]
    app_id = gh_id(f"apps/{app}")
    if app_id is None:
        # App を作る前でも、保護は先に入れる。作ったあとで、もう一度動かす。
        print(f"App {app} がまだありません。対象から外す主体なしで作ります", file=sys.stderr)
    (out / "ruleset-owners.json").write_text(json.dumps(ruleset(app_id), indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
