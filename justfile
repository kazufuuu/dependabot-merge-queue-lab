# 人が手で打つ作業の入口。uv sync のあと、uv run just <レシピ> で動かす。レシピの一覧は uv run just --list で出る。
# CI も同じレシピを呼ぶ（.github/workflows/ci.yml）。手元と CI で、動かすコマンドを揃えるため。
# just は、ruff や pytest と同じ開発用の依存（rust-just）。バージョンは uv.lock が決める。

# レシピの引数を "$@" で安全に渡せるようにする（image に渡すタグなどを、シェルに再解釈させない）。
set positional-arguments

# レシピの一覧を出す
default:
    @{{ just_executable() }} --list --unsorted

# CI と同じテストを、手元で全部動かす（本番のイメージのビルドは除く）
test: workspace api web infra automation

# ワークスペース（packages/ と tests/）の lint とテスト
workspace:
    uv sync --locked --all-packages
    uv run --no-sync ruff check
    uv run --no-sync pytest

# API のテスト
[working-directory('api')]
api:
    uv sync --locked
    uv run --no-sync pytest

# web の型チェックとテスト
[working-directory('web')]
web:
    npm ci
    npm run typecheck
    npm test

# Terraform の書式、検証、テスト
[working-directory('infra')]
infra:
    terraform fmt -check -diff
    terraform init -backend=false -input=false -lockfile=readonly
    terraform validate
    terraform test

# 仕組み（Dependabot の PR の読み取り、バージョンの同期、GitHub の設定）のテストと、バージョンが揃っていることの確認
automation:
    python3 -m unittest discover -s .github/scripts
    python3 -m unittest discover -s .github/repo-settings
    python3 .github/scripts/versions.py check

# 依存の既知の脆弱性を調べる（Python と web）。CI では .github/workflows/audit.yml が動かす。必須のチェックには入れない
audit: audit-python audit-web

# uv.lock と api/uv.lock の既知の脆弱性を調べる（ロックファイルを読むだけで、作り直さない）
audit-python:
    #!/usr/bin/env bash
    set -uo pipefail
    # uv の audit は preview の機能なので、使うことを明示する。uv.lock で落ちても、api/uv.lock まで調べる。
    status=0
    uv audit --frozen --preview-features audit-command || status=1
    uv audit --frozen --preview-features audit-command --directory api || status=1
    exit "$status"

# web/package-lock.json の既知の脆弱性を調べる。開発用の依存も含め、深刻度を問わず、見つかったら落とす
[working-directory('web')]
audit-web:
    npm audit --package-lock-only

# 本番の API のイメージをビルドする（引数は docker build に渡る。例: just image -t api）
image *args:
    api/build.sh "$@"

# 使っているバージョン（Python、Node、Terraform、uv、just）を出す
versions:
    @python3 .github/scripts/versions.py show

# .python-version、.node-version、infra/versions.tf を書き換えたあとに動かす。Dependabot 用の Dockerfile を揃える
align:
    python3 .github/scripts/versions.py align
    python3 .github/scripts/versions.py check

# Dependabot の PR で、バージョンの同期が失敗したときに動かす。dependabot/Dockerfile のバージョンを、.python-version などへ写す
sync:
    python3 .github/scripts/versions.py sync

# pyproject.toml の範囲を書き換えたあとに動かす。uv.lock と api/uv.lock を作り直す
lock-python:
    uv lock
    uv lock --directory api

# web/package.json の範囲を書き換えたあとに動かす。web/package-lock.json を作り直す
# 新しく選ぶバージョンは、公開から 7 日たったものに限る（Dependabot の cooldown と同じ日数）。
# .npmrc には書かない。書くと、Dependabot のセキュリティアップデートが、公開直後の修正を入れられなくなる。
[working-directory('web')]
lock-web:
    npm install --package-lock-only --min-release-age=7

# infra/versions.tf の required_providers を書き換えたあとに動かす。infra/.terraform.lock.hcl を作り直す
[working-directory('infra')]
lock-infra:
    terraform init -upgrade -input=false

# workflow の uses: を書き換えたあとに動かす。.github/workflows/actions.lock を作り直す
lock-actions:
    gh actions-lock
    gh actions-lock --verify

# GitHub の設定と .github/repo-settings/settings.json の差を表示する。GitHub からは読むだけ（例: uv run just settings-plan owner/repo）
settings-plan repo:
    python3 .github/repo-settings/settings.py plan {{ repo }}

# GitHub の設定を .github/repo-settings/settings.json に合わせる。書いていないラベル、リポジトリ変数、ruleset と、environment を使える余分なブランチは消す（組織の所有者が動かす。例: uv run just settings-apply owner/repo）
settings-apply repo:
    python3 .github/repo-settings/settings.py apply {{ repo }}

# 自動マージ用の GitHub App を作り、鍵を environment に登録する。権限は settings.json の app から読む（組織の所有者が動かす。引数は create-app.py に渡る。例: uv run just settings-create-app owner/repo --name my-app）
settings-create-app repo *args:
    python3 .github/repo-settings/create-app.py "$@"

# リリースの SBOM から、パッケージのバージョンを調べる。例: uv run just sbom-find v0.0.2 openssl
# Release に添付した 2 つの SBOM の両方を見る。イメージの中身（OS と Python）と、フロントエンドの本番の依存。
# Release の添付は公開なので、イメージが非公開でも調べられる。証明の検証は、トークンに read:packages があるときだけ行う。
sbom-find tag package:
    #!/usr/bin/env bash
    set -euo pipefail
    repo=kazufuuu/dependabot-merge-queue-lab
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    gh release download "{{ tag }}" --repo "$repo" --dir "$tmp" --pattern 'sbom.spdx.json' --pattern 'web.sbom.spdx.json'
    for f in "$tmp/sbom.spdx.json" "$tmp/web.sbom.spdx.json"; do
      [ -f "$f" ] || continue
      echo "--- $(basename "$f") ---"
      jq -r --arg p "{{ package }}" '.packages[] | select((.name | ascii_downcase) | contains($p | ascii_downcase)) | "\(.name) \(.versionInfo // "")"' "$f"
    done
    if gh attestation verify "oci://ghcr.io/$repo/api:{{ tag }}" --repo "$repo" --signer-workflow "$repo/.github/workflows/release.yml" >/dev/null 2>&1; then
      echo "証明: 検証できました"
    else
      echo "証明: 検証は飛ばしました（read:packages の付いたトークンと docker login が要る）"
    fi
