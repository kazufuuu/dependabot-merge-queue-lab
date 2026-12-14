# dependabot-merge-queue-lab

Dependabot の更新を、人の手間を抑えながら安全に取り込む運用の実物です。
patch の更新はテストが通れば自動でマージし、それ以外は人が判断します。

使い方は [docs/manual.md](docs/manual.md) にあります。メンバーが行うことと、仕組みを保つ人が行うことを、手順で書いています。
要件の一覧は [docs/requirements.md](docs/requirements.md) にあります。
要件ごとの達成の状況は [docs/status.md](docs/status.md) にあります。

## ディレクトリの見取り図

`.github` の下と `dependabot/` が仕組みで、ほかは見本のコードです。

| 場所 | 中身 | 仕組みとの関係 |
|---|---|---|
| `.github/workflows/`、`.github/dependabot.yml`、`.github/CODEOWNERS` | 仕組みの設定と workflow | 仕組みそのもの |
| `.github/scripts/` | 仕組みを動かすスクリプトと、そのテスト。uv のプロジェクトではない。python3 だけで動く | 仕組みそのもの |
| `.github/repo-settings/` | GitHub の設定（ruleset、environment、ラベル、権限など）のあるべき値を書いたファイルと、それを反映するスクリプト。GitHub が自動で読むわけではない。組織の所有者が `uv run just settings-apply` を動かして反映する。ふだんの開発では触らない | 仕組みそのもの |
| `dependabot/Dockerfile` | Dependabot 用の Dockerfile。バージョンを管理する場所ではない。`.github` の下には置けない（Dependabot が、`.github` の下の Dockerfile を変える PR を作れなかった） | 仕組みそのもの |
| `justfile`、`docs/` | 作業の入口と文書 | 仕組みそのもの |
| `.python-version`、`.node-version`、`infra/versions.tf`、`uv.lock`、`api/uv.lock` | バージョンの管理場所とロックファイル。開発者が見るファイル | 見本の値だが仕組みが決まったパスで読む。`.github/scripts/versions.py` が参照する |
| `api/Dockerfile`、`api/build.sh` | 本番の API のイメージ | 見本の一部だが仕組みの CI（`image` の job）が使う |
| `tests/test_toolchain.py`、`web/src/toolchain.test.js` | 手元のバージョンの照合 | 見本の一部だが仕組みの一部（要件 11） |
| `packages/`、`api/`、`web/`、`infra/`、`tests/` の残り | 更新される側の、見本のコード | 見本 |

この仕組みをほかのリポジトリへ広げることは、要件の対象外です（[requirements.md](docs/requirements.md)）。この表を見ると、このリポジトリの中で、どれが仕組みで、どれが見本かを見分けられます。仕組みは、`.python-version`、`.node-version`、`infra/versions.tf`、`uv.lock`、`api/Dockerfile` を決まったパスで読みます。これらを欠くと、CI が落ちます（仕組みのテストを、`infra/versions.tf` と `api/Dockerfile` を欠いた状態で動かすと、21 本が失敗します）。

`.github/scripts/` のスクリプトは、Python の標準ライブラリだけで書いてあります。`version-sync` と `security-release` では、App の鍵を持つ job の中で動くので、外部のパッケージを入れない形にしています。鍵を渡す `gh` と、署名に使う `openssl` は、runner のイメージに入っているものを使います。テストも同じ理由で unittest です。
`dependabot-merge` の鍵を持つ job では、スクリプトを動かしません。トークンは GitHub 公式の action（`actions/create-github-app-token`）で作り、あとは `gh` を呼ぶだけです（「自動マージの workflow」）。

## バージョンの管理場所

バージョンを確かめるときと、変えるときに見るファイルは、次のとおりです。範囲と実際のバージョンが分かれるものは、「範囲 → 実際のバージョン」の順に書いています。

| 対象 | ファイル |
|---|---|
| Python のランタイム | `.python-version` |
| Node のランタイム | `.node-version` |
| Terraform 本体 | `infra/versions.tf` の `required_version` |
| Python のライブラリ | 各 `pyproject.toml` → `uv.lock`、`api/uv.lock` |
| npm のライブラリ | `web/package.json` → `web/package-lock.json` |
| Terraform のプロバイダ | `infra/versions.tf` の `required_providers` → `infra/.terraform.lock.hcl` |
| GitHub Actions | `.github/workflows/*.yml` の `uses:` → `.github/workflows/actions.lock` |

Dependabot 用の Dockerfile（`dependabot/Dockerfile`）は、バージョンを管理する場所ではありません。新しいバージョンを PR にするためのファイルです。Terraform 本体は Dependabot が、Python と Node は `security-release` の workflow が上げます。中身は、機械が `.python-version`、`.node-version`、`infra/versions.tf` に揃えます（「バージョンの更新の流れ」）。

## 運用の決まり

| 更新 | 変わるファイル | 扱い |
|---|---|---|
| 範囲の中の patch | ロックファイルだけ | PR の CI が動き出した時点で App が承認し、auto-merge を予約する。CI が通ると、GitHub がマージキューに入れる |
| 範囲の中の minor | ロックファイルだけ | 人が判断する。コード所有者の承認が要る |
| 範囲を超える更新、major | manifest も変わる | 人が判断する。コード所有者の承認が要る |
| Terraform 本体のバージョン | 管理場所（`infra/versions.tf`）と、Dependabot 用の Dockerfile | 人が判断する。コード所有者の承認が要る。patch、minor、major の全部の PR が出る |
| Python と Node のランタイム | 管理場所（`.python-version`、`.node-version`）と、Dependabot 用の Dockerfile | workflow が、セキュリティアップデートの PR だけを cooldown なしで出す。人が判断する。コード所有者の承認が要る |
| 固定したバージョン（Actions の `uses:`、`==` で書いた依存。ビルドバックエンドの hatchling を含む） | バージョンを書いたファイル | 人が判断する。コード所有者の承認が要る |
| Dependabot のセキュリティアップデート | 通常の更新と同じ | cooldown なしで、依存ごとに出る。自動マージの条件は、通常の更新と同じ。patch でロックファイルだけなら、CI が通れば自動でマージする |
| CI が落ちた patch | ロックファイルだけ | マージされず、開いたまま残る。App の承認と `automerge` ラベルは残り、`needs-review` は付かない。人が見つけて判断する |

自動マージの条件は、semver の種別と、変わるファイルの 2 つです。
種別が patch で、変わるファイルがロックファイルだけのときに限って、自動でマージします。
patch、minor、major は、更新の対象として名指しされた依存（直接の依存）の上がり幅で決めます。その更新に伴ってロックファイルの中で変わる間接の依存（子、孫）の上がり幅は、判定に使いません。間接の依存が互換性を保つ責任は、直接の依存の作者にあります。壊れる更新はテスト（本番のイメージのビルドを含む）で止めます。

## 仕組み

### バージョンの書き方

バージョンは範囲で書きます（`>=9.0,<10`、`^4.6.0`、`~> 3.3.0`）。
範囲の中の更新ではロックファイルだけが変わります。範囲を超える更新では manifest も変わります。

- npm は `versioning-strategy: increase-if-necessary` を指定します
- uv は `versioning-strategy` を指定しません。`pyproject.toml` の `[project]` に `description` を書き、PyPI に無い名前を付けます。Dependabot がライブラリとみなし、範囲を広げる方針を選びます
- Terraform のプロバイダは `~>` で書きます

uv に `versioning-strategy: increase-if-necessary` を書いても、効きません。
2026-12-11 に、`/api` の設定へ一時的に入れて確かめました（#151）。
Dependabot の実行のログでは、渡された値が `"requirements-update-strategy":null` のままでした（[実行 48806846031](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48806846031)）。
方針は、指定が無いときと同じ `widen_ranges` でした。npm の実行では、同じ欄に `bump_versions_if_necessary` が入ります。

同じ動きが、Dependabot の本体のリポジトリに報告されています（[dependabot-core #16112](https://github.com/dependabot/dependabot-core/issues/16112)。2026-08-31 に起票、2026-12-11 の時点で未解決）。
この issue のコメントで、コントリビューターが原因を調べています。uv では job の定義の `requirements-update-strategy` が `null` になり、値が updater に届く前に落ちている、という内容です。
updater に `bump_versions_if_necessary` を直接渡すと、uv でも指定どおりに動いた、とも書いています。`versioning-strategy: increase` でも同じことが起きる、という別の利用者の報告もあります。
GitHub の文書は、`versioning-strategy` に対応するエコシステムとして uv を挙げています。uv で効かない値があることは、文書には書かれていません。
GitHub の担当者による説明は、見つかっていません。issue が解決されたら、uv でも `increase-if-necessary` を指定する形に戻せます。

### コード所有者

`.github/CODEOWNERS` で、すべてのファイルに個人のコード所有者（`kazufusa`）を付けています。ロックファイルも含みます。
コード所有者のレビューは ruleset `owners` で必須にしています。

| ruleset | 求めること | 免除する相手（bypass） |
|---|---|---|
| `main` | PR、承認 1 件、必須のチェック、マージキュー | なし |
| `owners` | コード所有者のレビュー | 自動マージの App |
| `tags` | タグの保護 | リポジトリの管理者の役 |

App は CODEOWNERS のコード所有者になれません。そのため、コード所有者のレビューの規則で、App を免除しています。
App がコード所有者のレビューなしで通すのは、ロックファイルだけを変える Dependabot の PR です。
この絞り込みは `dependabot-merge` の workflow の判定で行います。ruleset でファイルごとにレビューを求める規則（`required_reviewers`）には、team しか指定できません。これは GitHub の文書で確かめました。個人のコード所有者では使えないので、GitHub 側の歯止めはありません。
人が出した PR は、ロックファイルだけの変更でも、コード所有者の承認が要ります。
必須のチェック、マージキュー、承認 1 件には、免除する相手がいません。App もこの 3 つを通します。

免除の指定は、`exempt`（その相手には規則を当てない）です。
`always`（迂回を許す）では、マージキューに入れる操作が承認待ちで拒否されました（作り替える前の仕組みで見た）。

### PR のまとめ方

PR にまとめるのはバージョンが連動するライブラリ群だけです。それ以外は、patch も minor も major も、依存ごとに 1 本ずつ出します。

- まとめている群は npm の `vitest` と `@vitest/...` です。同じバージョンでないと動かないので、`.github/dependabot.yml` の `vitest` のグループで一緒に上げます（[PR #77](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/77)。2 件が 1 本にまとまった）
- 群の PR に patch と minor が混ざったときは、いちばん大きい種別で扱います。minor が 1 つでも入っていれば、人が判断します
- GitHub Actions だけは例外で、patch、minor、major を 1 本にまとめます。人が判断するためです

更新の種別（patch、minor）でまとめるグループは、作りません。作ると、自動マージが止まります。

- 種別のグループの PR が開いていると、Dependabot は、そのディレクトリの全部の依存を処理済みとみなし、ほかの更新を出しません
- minor のグループの PR が人の判断を待っている間、patch の PR が出なくなりました。エラーは出ません（[実行 43682150672](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43682150672)）。ログには「Adding dependencies as handled」と「Skipping hashicorp/null in group patch as it has already been handled by a previous group」が出ます
- グループをやめると、minor の PR が開いたままでも、patch の PR が出て、自動でマージされました（[PR #79](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/79)、[PR #85](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/85)、[PR #87](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/87)）

開発用の依存の minor を自動マージの対象に足すときは、リポジトリ変数 `AUTOMERGE_DEV_MINOR` を `true` にします。変数は `.github/repo-settings/settings.json` の `variables` に書きます。反映は `uv run just settings-apply <owner>/<repo>` で行います。
workflow はグループの名前を見ません。種別と依存の種類は、`.github/scripts/dependabot_triage.py` が、Dependabot が署名したコミットのメッセージから読みます。

セキュリティアップデートのメタデータには、種別が書かれません。
`dependabot_triage.py` は、Dependabot が同じコミットメッセージに書く「from 旧いバージョン to 新しいバージョン」から種別を求めます。
数字 3 つのバージョンどうしで、1 つ目と 2 つ目が同じで、3 つ目が上がっているときだけ patch とみなします。それ以外は、種別を確かめられないとして人が判断します。

### 同時に開く PR の上限

`open-pull-requests-limit` は、設定（エコシステムとディレクトリの組）ごとに 10 本です。
開いている PR が上限に達すると、Dependabot は新しい PR を作りません。patch の PR も出なくなり、自動マージが止まります。

- 実物で確かめました。上限を 3 に下げ、人の判断待ちが 4 本ある状態にすると、patch の PR は作られませんでした。Dependabot の実行は成功し、ログには PR を作ったと読める行（created）が出ますが、PR は作られません。理由は分かっていません（[実行 43684334942](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43684334942)）。エラーは出ません
- 上限を 10 に戻すと、同じ PR が出て、自動でマージされました（[PR #87](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/87)）
- 気づき方: 残りが 2 本以下になると、「Dependabot の PR が上限に近づいています」という Issue が 1 件立ちます。`dependabot-merge` の workflow の `triage` の job が、Dependabot の PR で CI が動き出すたびに、設定ごとの本数を数えます（`.github/scripts/dependabot_limit.py`）。本数が減ると、Issue は自動で閉じます
- 直し方: 人の判断待ちの PR（`needs-review` ラベル）を、マージするか閉じます。`automerge` ラベルのまま開いて残る PR（CI やマージキューで落ちたもの）も、本数に入ります
- セキュリティアップデートの PR は、GitHub の文書では、この上限とは別に数えます。このリポジトリでは確かめていません

### PR の本数と CI の回数

種別でまとめるのをやめたあと、Dependabot が 1 回の実行で出した PR は 13 本でした（2026-11-15）。

| 測ったもの | 数字 |
|---|---|
| 同時に開いている Dependabot の PR | 14 本（uv の直下 3、`/api` 3、npm 3、Terraform 1、Dependabot 用の Dockerfile 3、Actions 1）。2026-11-15 の終わりの時点 |
| 自動でマージされた PR | 今の仕組みで実物で確かめた例は [#162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)（PR から約 2 分）。作り替える前の仕組みの例は、仕組みのファイルを `.github` の下へ移す前の #85、#87、#93 など、移したあとの [#108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108)、[#109](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/109)、[#129](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/129)、[#131](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/131)。Dependabot の push からマージまで 2〜4 分。累計の本数は、手で書くと古くなるので `dependabot-stats` の出力（週 1 回）で見る |
| CI の回数 | PR 1 本につき 1 回。自動でマージされる PR は、マージキューの CI が 1 回と、main に入ったあとの CI が 1 回加わる（作り替える前の PR #79 では、合わせて 3 回）。バージョンの同期がコミットを足す PR は、もう 1 回 |
| 同じロックファイルを変える PR どうしの衝突 | 起きなかった。`uv.lock` を変える PR が 4 本開いた状態で 1 本が入っても、残りは作り直されず、CI も走り直さなかった |

人が判断する PR の本数は、次のとおりです。2026-12-11 19:28（JST）の時点の記録です。

| 種類 | 開いている本数（2026-12-11） | ふだんの出方 |
|---|---|---|
| ライブラリの minor | 6 本（vitest の群の 1 本を含む） | 依存ごとに、新しい minor が出た週に 1 本 |
| ライブラリの major | 2 本 | 依存ごとに、新しい major が出た週に 1 本 |
| ライブラリの patch で、人に回ったもの | 1 本（テストが落ちた phonenumbers。作り替える前の仕組みが `needs-review` を付けた） | `==` で固定した依存など、自動マージの条件を満たさないとき。今の仕組みでは、テストが落ちた patch に `needs-review` は付かず、`automerge` ラベルのまま開いて残る |
| Python と Node のランタイム、Terraform 本体 | 3 本（Dependabot の Python の #101 と Terraform 本体の #144、`security-release` の Node の #132） | 2026-12-11 から、Python と Node はセキュリティアップデートの PR だけになった。これから出る Dependabot の PR は、Terraform 本体の 1 本。新しいバージョンが出ると、同じ PR が作り直される作り（新しいバージョンでは未確認。「バージョンの更新の流れ」）。main のバージョンが変わったときは、新しい PR に置き換わるか、同じ PR のまま作り直された。目印の無いコミットが残る Terraform 本体の #103 を閉じると、新しいバージョンの PR が出た。セキュリティアップデートは、別の 1 本を出す作り |
| GitHub Actions | 1 本 | 週に 1 本 |

2026-12-11 19:28（JST）の時点で開いている PR は、13 本です。
00:42 の時点は 15 本でした。02:35 までに、[PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134) と [PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135) が閉じ、[PR #140](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/140) が開きました。
11:32 までに、Terraform 本体の [PR #103](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/103) を人が閉じ、[PR #144](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/144)（1.16.5 から 1.17.3）が開きました（「目印の有無による違い」）。
19:28 に、人が Node の #140 を閉じました。ランタイムの PR を、セキュリティアップデートだけにしたためです（「バージョンの更新の流れ」）。
#135 は、実験の変更を戻して main の ruff が上がったあと、Dependabot が閉じました。#134 は、実験で Node の新しいバージョンを無視させたときに、#140 に置き換わりました（「バージョンの更新の流れ」）。
今開いているランタイムの PR は、Dependabot の Python の #101 と、`security-release` の Node の [PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132) です。#144 を除く 12 本は、実験の前から開いている更新です。
2026-12-10 の時点では 15 本でした。pytest の minor の 2 本が入り（[PR #82](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/82)、[PR #84](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/84)）、Node のセキュリティアップデートが 1 本出ました（[PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)）。
本数が多いのは、このリポジトリを古いバージョンから始めたためです。溜まっていた更新が、2026-11-15 の 1 回目の実行でまとめて出ました。人が PR を判断したのは、2026-11-17 のあと、2026-12-10 の #82 と #84 だけです。ほかの PR は開いたままです。
2 週目以降に、週に何本出るかは、測っていません。週に出る本数の上限は、依存の数（ライブラリ 17、Terraform 本体 1、Actions 1）です。Python と Node のセキュリティアップデートは、これとは別に出ます。

種別でまとめていたときは、patch の PR はディレクトリごとに 1 本、CI も 1 回でした。依存ごとに出す形では、patch の更新がある依存の数だけ、PR と CI が増えます。
同じロックファイルの patch が 3 本以上重なった場合は、測れていません。このリポジトリには、同時に patch の更新がある依存が、ロックファイルごとに 1 つしかありませんでした。

### 自動マージの workflow

`.github/workflows/dependabot-merge.yml` が、Dependabot の PR を、自動でマージするものと人が見るものに分けます。
動くのは、Dependabot の PR で CI（workflow `ci`）が動き出したときです（`workflow_run` の `requested`）。
PR が開いたときと、head が変わったときに CI が動くので、そのたびに判定し直します。PR が閉じたときは動きません。
予約実行と手動の起動はありません。

自動マージの条件は、次の全部です。判定は `.github/scripts/dependabot_triage.py` にあり、`triage` の job が動かします。

- PR の作成者が Dependabot で、コミットが 1 つだけであること
- そのコミットの作者が Dependabot で、署名が確かめられていること（GitHub の API の `verification.verified`）
- その head を push したのが Dependabot であること
- PR の base が、リポジトリの既定のブランチであること
- 変わったファイルが、ロックファイル（`uv.lock`、`package-lock.json`、`.terraform.lock.hcl`）だけであること
- 更新の種別がすべて patch であること。変数 `AUTOMERGE_DEV_MINOR` が `true` なら、開発用の依存の minor も含めます

判定と、そのあとの動きは次のとおりです。

- workflow は main のバージョンで動きます。`triage` の job は main を checkout し、PR の中身は checkout しません
- 種別と依存の種類は、Dependabot がコミットメッセージに書くメタデータから読みます
- head を push したアカウントは、その head で CI を起こしたアカウント（CI の実行の actor）で見ます。作者の欄は自由に書けるので、判断に使いません
- 判定の前に head が変わっていたら、何もせずに終わります。新しい head の CI で、もう一度判定します
- 条件を満たす PR は、App が承認し、`automerge` ラベルを付けて、auto-merge を予約します（`gh pr merge --auto`）。CI の結果は待ちません
- CI を待つのは GitHub です。CI が通ると、GitHub が PR をマージキューに入れます
- 承認は、判定した head のコミットに付けます。予約も同じ head に限ります（`--match-head-commit`）
- 条件を満たさない PR には、`needs-review` ラベルと理由のコメントを付けます。前の head の予約と `automerge` ラベルが残っていれば、外します。レビューの依頼は GitHub が CODEOWNERS から付けます
- Dependabot 以外のアカウントが push すると、App の承認は消えます（ruleset `main` の `dismiss_stale_reviews_on_push`）。その push で CI が動くと、workflow は予約とラベルを外し、`needs-review` を付けます
- Dependabot が rebase すると、CI とこの workflow がもう一度動き、新しい head に承認し直します
- `triage` の job の最後に、開いている PR の本数が上限に近いかを確かめます（「同時に開く PR の上限」）

CI が落ちた PR は、マージされずに開いたまま残ります。App の承認、予約、`automerge` ラベルも残ります。
マージキューの CI で落ちた PR も、キューから外れて、開いたまま残ります。
どちらにも、workflow は `needs-review` を付けません。`automerge` ラベルのまま開いている PR を、一覧で見つけます（「見落とさないための一覧」）。
キューの CI はキューが作るブランチで動きます。そのため、キューで落ちても、PR の head のチェックは成功のまま残ります（作り替える前の仕組みの [PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135) で見た）。

#### 実物での確認

今の workflow で、自動マージが実物で通りました（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)。uv を 0.13.12 から 0.13.13 に上げる patch で、変わったのは `uv.lock` だけ）。
時刻は JST で、2026-12-15 です。

| 時刻 | 起きたこと |
|---|---|
| 00:20:47 | Dependabot が PR を出す |
| 00:20:57 | `dependabot-merge` の実行が始まる（[実行 49320450194](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49320450194)）。`triage` が「#162: 自動マージの対象です」と判定する |
| 00:21:18 | App が承認し、`automerge` ラベルと auto-merge の予約を付ける |
| 00:21:59 | CI が通り、マージキューの CI（merge_group）が始まる（[実行 49320669289](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49320669289)） |
| 00:22:52 | App の名前でマージされる。PR が出てから約 2 分 |

この PR で、次の 3 つを確かめました。

- `workflow_run`（`requested`）で起きた実行から、environment `automerge` の鍵を読めました
- `actions/create-github-app-token` の `client-id` に、App ID の変数を渡して、トークンを作れました
- CI の前に承認と予約をしておくと、CI が通ったあとに GitHub がキューに入れ、merge_group の CI が動いてマージされました

人に回る側では、[実行 49318063976](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49318063976) が、vitest のグループの [PR #77](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/77) を判定しました。
理由は「@vitest/coverage-v8: minor は人が見ます」と「vitest: minor は人が見ます」です。同じ実行で、上限の確認も動きました（「uv /: 開いている PR 3 本、上限 10 本」）。
#77 には前から `needs-review` が付いていたので、ラベルとコメントを新しく付ける動きは確かめていません。

まだ確かめていないことは、次の 4 つです。

- 実物のセキュリティアップデートが自動でマージされること
- マージキューの CI で落ちた PR が、`automerge` ラベルのまま残ること
- Dependabot 以外が push したときに、予約が外れること
- `needs-review` ラベルと理由のコメントを新しく付けること

#### PR を出させた手口

この確認のために、Dependabot に patch の PR を出させました。
先に、[PR #159](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/159) で main の ruff のロックを 0.17.5 に下げました。
Dependabot は「Pull request #135 already exists for ruff with latest version 0.17.6」とログに出し、PR を出しませんでした（[実行 49317776367](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49317776367)）。
#135 は閉じた PR です。閉じた PR と同じバージョンを出し直さない動き（「閉じた PR と同じバージョンの扱い」）と合います。
次に、[PR #161](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/161) で uv のロックを 0.13.12 に下げると、#162 が出ました。
main の `uv.lock` の ruff は、今も 0.17.5 のままです。ruff 0.17.7（2026-12-10 公開）が cooldown を過ぎれば、次の Dependabot の実行で PR が出る見込みです。

#### pull_request_target を使わない理由

2026-12-14 の最初の形は、`pull_request_target` で動かしていました。
入れたあと（#157）、`dependabot-merge` の実行は、全部 `startup_failure` で終わりました。
実行のページには、「GitHub restricts `pull_request_target` on public repositories by default. To allow the event trigger, configure an Actions policy.」と出ます（[実行 49313002107](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49313002107)）。
GitHub の文書では、この既定のポリシーは 2026-12-02 から当てはめられています。
許すには、リポジトリの Settings の Actions の Policies で、ポリシーを作る必要があります。
この設定は変えず、2026-12-15 に起動を `workflow_run` に替えました。
`workflow_run` では、PR の情報が workflow に渡りません。そのため、`dependabot/fetch-metadata` は使えず、判定を `dependabot_triage.py` に書きました。

#### 作り替える前との違い

2026-12-14 から 12-15 に、自動マージの仕組みを作り替えました。
前は、Python のスクリプト（`dependabot_merge.py`）が、開いている PR をまとめて見直していました。
動くきっかけは、CI の完了、毎時の予約実行、手動の起動でした。CI が通ってから承認し、マージキューに入れる形でした。
今は、PR の CI が動き出すたびに workflow が動き、CI の結果を待たずに承認と予約を行います。CI の結果は GitHub が見ます。

作り替えで無くなった動きは、次のとおりです。

- マージキューの CI で落ちた PR に `needs-review` を付け、人に回す処理です。前の仕組みでは、実物で確かめていました（[PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135)）
- 人に回すと決めた PR がマージキューに入っていたら、キューから外す処理です
- 必須のチェックの結果を、スクリプトが自分で読む処理です。今は、ruleset の必須のチェックで GitHub が止めます

変わった動きは、次のとおりです。

- 署名の確かめ方です。前は、GitHub 自身の鍵の署名（`wasSignedByGitHub`）だけを通していました。今は、有効な署名（`verification.verified`）なら通します
- head を push したアカウントの確かめ方です。前は、head の SHA で動いた CI の実行を API で引き、PR のブランチで絞っていました。今は、この workflow を起こした CI の実行の actor を見ます
- 上限の確認の時機です。前は、workflow が動くたびに確かめていました。今は、Dependabot の PR の CI が動き出すたびに確かめます。PR が閉じたときは確かめません

残った動きは、`needs-review` ラベルと理由のコメント、`automerge` ラベル、変数 `AUTOMERGE_DEV_MINOR`、ロックファイルだけの確認、セキュリティアップデートの種別の求め方です。

#### App の役割

承認と auto-merge の予約は、専用の GitHub App が行います。

- `GITHUB_TOKEN` で予約すると、merge_group の CI が起動せず、キューが止まります。App のトークンで予約します
- トークンは、GitHub 公式の action（`actions/create-github-app-token`）で作ります。action はコミットで固定しています（「GitHub Actions のバージョン」）
- App の鍵は environment `automerge` の secret に置きます。この environment は main だけが使えるので、ほかのブランチの workflow からは鍵を読めません
- App のトークンには、その job が使う権限だけを付けます（[GitHub の設定](docs/github-settings.md)の「鍵を使う workflow と job」）
- 鍵を持つ `merge` の job は、`triage` の job の判定の結果（PR の番号と、対象かどうか）だけを受け取ります。checkout はしません
- 「GitHub Actions による PR の承認」は無効にします。人が自分のブランチに workflow を足しても、自分の PR は承認できません

### レビューの依頼

レビューの依頼は CODEOWNERS のコード所有者に付きます。team は使いません。

- CODEOWNERS のコード所有者は個人（`kazufusa`）です。すべてのファイルにコード所有者がいるので、どの PR にも GitHub がコード所有者への依頼を付けます
- コード所有者を複数書くと、書いた全員に依頼が付きます。割り振りはしません
- 自動でマージされる patch の PR にも、開いた時点で依頼が付きます。数分でマージされるので、コード所有者は何もしなくて構いません

コード所有者の人数と、マージに要る承認の数は、別の設定です。

| 変えたいこと | 変える場所 |
|---|---|
| コード所有者を増やす、減らす | `.github/CODEOWNERS` の `*` の行 |
| マージに要る承認の数 | `.github/repo-settings/ruleset.json` と `.github/repo-settings/ruleset-owners.json` の `required_approving_review_count`。2 つの値を揃える |

コード所有者を 2 人書いても、承認の数が 1 のままなら、どちらか 1 人の承認で通ります。

### 通知

自動でマージされる PR の通知は、読まなくて構いません。人が見なくても CI が通れば入るためです。
CI やマージキューで落ちた PR は、`automerge` ラベルのまま開いて残ります。ラベルもコメントも付かないので、通知では気づけません。「見落とさないための一覧」で確かめます。

#### 届く数

GitHub の受信箱では、PR 1 本が通知 1 件にまとまります。この検証では Dependabot の PR 1 本につき 1 件でした。

| 届く相手 | 理由 | 自動でマージされる PR での数 |
|---|---|---|
| `.github/dependabot.yml` の `assignees` に書いた人 | 担当の割り当て（`assign`） | 週に最大 17 件。セキュリティアップデートの patch が出た週は、その本数が加わる |
| CODEOWNERS のコード所有者 | レビューの依頼（`review_requested`） | 同じ。コード所有者が複数なら、全員に届く |

週に最大 17 件は設定から出した上限です。ロックファイルだけが変わりうる依存の数（uv の直下 7、`/api` 4、npm 4、Terraform 2）で、全部に patch の更新が出た週の数です。
自動でマージされた実物の例は、[PR #108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108) と [PR #109](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/109)（ruff の patch）、[PR #129](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/129)（uv の patch。コード所有者を個人にしたあと）、[PR #131](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/131)（uv の patch。App のトークンを job ごとの権限で作るようにしたあと）です。どれも作り替える前の仕組みで、App が承認し、merge_group の CI が通ってマージされました。PR から約 3〜4 分です。今の仕組みでは、[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)（uv の patch）が、PR から約 2 分でマージされました（「実物での確認」）。累計の本数は、手で書くと古くなるので、`dependabot-stats` の出力で見ます。メールの通数は確かめていません。

#### 無視するための設定

通知だけでは、自動でマージされる PR か、人が判断する PR かを区別できません。
GitHub の受信箱は、題名やラベルで絞り込めず、除外の条件も書けないためです（GitHub の文書で確かめました）。
そこで、Dependabot の PR の通知をまとめて片づけ、人が判断する PR は一覧で確かめる形にします。

1. 受信箱（`https://github.com/notifications`）の Filters に、`repo:kazufuuu/dependabot-merge-queue-lab author:app/dependabot` を足す。Dependabot の PR の通知だけが並ぶ
2. 並んだ通知を全部選び、Done にする
3. 人が判断する PR は、「見落とさないための一覧」で確かめる

メールで受け取っている人は、メールの振り分けを使えます。通知のメールは、差出人が `notifications@github.com`、`List-Id` がリポジトリごとの値です。
このリポジトリの通知をまとめて別のフォルダに入れると、受信トレイには届きません。題名では自動でマージされる PR を区別できません。

1 と 2 の絞り込みは GitHub の文書にある書き方で、実物では試していません。メールの振り分けも試していません。

#### 見落とさないための一覧

通知を片づけた人は、人が判断する PR を、次の一覧で確かめてください。

自分にレビューが依頼されている PR は、`https://github.com/pulls/review-requested` で見られます。このリポジトリの、人が判断する PR は、PR の一覧を `is:open label:needs-review` で絞り込むと見られます。この 2 つは実物で確かめました。
CI やマージキューで落ちた patch の PR は、`is:open label:automerge` で見られます。ふつうは数分でマージされるので、開いたまま残っていれば、どこかで落ちています。落ちた PR がこの絞り込みに残ることは、まだ実物で確かめていません。

CI が落ちた patch も、題名の形は自動でマージされる PR と同じです。通知では区別できないので、一覧で確かめます。

### CI

`.github/workflows/ci.yml` は、テストを runner の上で直接動かします。docker の中では動かしません。
依存はキャッシュします（uv は setup-uv、npm は setup-node）。

各 job は `justfile` のレシピを 1 つ呼びます。job とレシピの名前は同じです。手元でも同じレシピを使うので、手元と CI で、動かすコマンドが食い違いません。
落ちたときは、落ちた job と同じ名前のレシピ（`uv run just web` など）を手元で動かすと、再現できます。レシピは、動かすコマンドを 1 行ずつログに出すので、どのコマンドで落ちたかも分かります。
どの job も、`uv run --locked just <レシピ>` で呼びます。`--locked` は `uv.lock` が古いと止める指定で、ほかは手元の `uv run just <レシピ>` と同じです。just は開発用の依存なので、uv が `uv.lock` のバージョンを入れます。

| job | 内容 | バージョンの読み方 |
|---|---|---|
| `workspace` | workspace の lint とテスト | setup-python が `.python-version` の Python を入れる。`.github/scripts/versions.py show` が `uv.lock` から uv のバージョンを読み、setup-uv に渡す |
| `api` | API のテスト | 同上 |
| `web` | 型チェックとテスト | setup-node が `.node-version` を読む |
| `infra` | Terraform の書式、検証、テスト | `.github/scripts/versions.py show` が `infra/versions.tf` から読み、setup-terraform に渡す |
| `automation` | 自動マージの判定（`.github/scripts/dependabot_triage.py`）、共通の部品（`.github/scripts/dependabot_pr.py`）、バージョンの同期、GitHub の設定のテストと、バージョンが揃っていることの確認 | テストは python3 の標準ライブラリだけで動く。just を動かすために、ほかの job と同じく setup-python と setup-uv を使う |
| `image` | API のイメージのビルド | `api/build.sh` が `.python-version` と `uv.lock` から読み、ビルドの引数で渡す |

`image` はテストを動かしません。依存を入れてイメージをビルドするだけです。ビルドしたイメージの起動は確かめません。
runner にはコンパイラが入っていますが、slim のイメージには入っていません。テストが通っても、イメージのビルドが落ちる更新があるので、毎回確かめます。ビルドのレイヤーはキャッシュします。
Python は setup-python が入れ、uv にはダウンロードさせません（`UV_PYTHON_DOWNLOADS: never`）。
uv はダウンロードできる Python の一覧を自分の中に持っています。古い uv は新しい Python を知りません。uv にダウンロードさせると、Python の patch の更新が、uv のバージョンのせいで落ちます。
必須のチェックは全部の結果をまとめた `all-green` の 1 つです。テストとイメージのビルドの、どれか 1 つでも落ちると、自動マージされません。
この `all-green` は、ruleset で発行元を GitHub Actions（`integration_id` 15368）に固定しています。別の発行元（App や、人が貼る commit status）が同じ名前のチェックを立てても、必須のチェックとしては数えません。
マージキューでは最新の main と合わせた状態で同じ CI が動きます。ブランチが古くても止まりません。

依存の既知の脆弱性は、別の workflow（`.github/workflows/audit.yml`）で調べます。きっかけは、main への push、PR、1 日 1 回の予約実行、手動の起動です。job は `audit-python` と `audit-web` の 2 つで、同じ名前の just のレシピを呼びます。手元では `uv run just audit` で両方を動かせます。
`audit-python` は、`uv audit` で `uv.lock` と `api/uv.lock` を調べます。uv の preview の機能で、ロックファイルを読むだけで作り直しません。`audit-web` は、`npm audit` で `web/package-lock.json` を調べます。どちらも開発用の依存を含め、深刻度を問わず、見つかったら失敗します。
audit は、必須のチェック（`all-green`）に入れていません。セキュリティアドバイザリは、コードを変えなくても増えます。必須にすると、依存を変えていない PR まで落ち、patch の自動マージが止まるためです。Terraform のプロバイダと GitHub Actions は、audit の対象外です。
2026-12-10 に手元で動かすと、`audit-python` は pytest 9.0.1 の脆弱性（修正されたバージョンは 9.0.3）を見つけて失敗しました。Dependabot アラートの 2 件（`uv.lock` と `api/uv.lock`）と同じものです。
同じ日の 23:07（JST）に、pytest を 9.2.0 に上げる通常の更新の PR（[PR #82](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/82)、[PR #84](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/84)）を、人が承認して入れました。アラートは 2 件とも閉じ、開いているアラートは 0 件です。
workflow を main に入れたあとは、CI でも `audit-python` と `audit-web` が成功しています。main への push（[実行 48578060258](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48578060258)）でも、PR でも同じです。

### ランタイムと Terraform 本体のバージョン

Python と Node のランタイム、Terraform 本体のバージョンは、それぞれのツールが自分で読むファイルに、1 つのバージョンに固定して書きます。

| バージョン | 管理場所 | 読むツール |
|---|---|---|
| Python | `.python-version` | uv（`api/` でも親のディレクトリのこのファイルを読む） |
| Node | `.node-version` | 手元の nodenv や fnm など。CI では setup-node |
| Terraform | `infra/versions.tf` の `required_version = "= 1.16.x"` | terraform |

手元、CI、本番のイメージは、どれもこの管理場所を読みます。Python と Node は、patch まで揃います。

- 手元: Node は、nodenv や fnm などが `.node-version` のバージョンを入れます。Python は、uv が `.python-version` のバージョンをダウンロードして使います
- 手元のバージョンがずれていると、テストが落ちます。`tests/test_toolchain.py` が Python を、`web/src/toolchain.test.js` が Node を、管理場所と比べます
- CI: 「CI」の表のとおりです
- 本番のイメージ: `api/Dockerfile` はマルチステージビルドです。Node のステージで `web/` のフロントエンドをビルドし、その結果を Python の最終ステージに入れます。イメージのタグとバージョンは、ビルド引数（`PYTHON_TAG`、`NODE_TAG`、`UV_VERSION`）で受け取ります。`api/build.sh` が、管理場所と `policy.json` のイメージの種類から渡します。引数を付け忘れると、`FROM` が成り立たずに失敗します。Node のバージョンは、この本番のビルドで実際に使います。Dependabot に新しいバージョンを見つけさせるためだけのものではありません

本番のイメージは、root でないユーザー（UID 10001）で動きます。
`/app` の中身は root の所有のままで、アプリからは読めますが、書き換えられません。

uv はバージョンを 1 つに固定するファイルを持ちません。ライブラリと同じ扱いです。

- 直下の `pyproject.toml` の開発用の依存に、範囲（`uv>=0.13,<0.14`）で書きます。バージョンは `uv.lock` が決めます
- CI と本番のイメージは、`uv.lock` のバージョンを使います。`.github/scripts/versions.py show` が読んで渡します
- 手元の uv は古すぎなければ構いません。下限は `[tool.uv] required-version`（`>=0.13`）で、これより古い uv は止まります
- uv の更新は、直下の uv の設定から、ほかのライブラリと同じ形で出ます。patch はロックファイルだけが変わり、自動でマージされます（[PR #93](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/93)。0.13.5 から 0.13.7、PR が出てから 2 分 24 秒）
- uv は何を入れるかをロックファイルで決めるツールです。バージョンが少し違っても、入るものは同じです。そのため、手元まで patch を揃えることはしていません

1 つのバージョンに固定できない場所が 2 つあります。どちらも試して、Dependabot の uv の更新が失敗することを確かめました。

| 試した形 | 結果 |
|---|---|
| `requires-python = "==3.13.x"` | 失敗。Dependabot は自分の Python（別の patch）を選ぶので、「Python version incompatibility」になる |
| `[tool.uv] required-version = "==0.13.x"`（`uv.toml` に書いても同じ） | 失敗。Dependabot は自分の uv を使うので、`tool_version_not_supported` になる |

そのため、`requires-python` は範囲（`>=3.13,<3.14`）で書き、`required-version` は下限（`>=0.13`）だけを書いています。
Python のバージョンの照合は、テストに持たせています。Dependabot はテストを動かさないので、更新は失敗しません。

### バージョンの更新の流れ

Python、Node、Terraform の管理場所を、Dependabot は書き換えられません。書き換えられるのは、Dockerfile の `FROM` です。
そこで、`dependabot/Dockerfile` を Dependabot 用の Dockerfile として置いています。ビルドしないファイルで、`FROM` にバージョンを並べただけのものです。

イメージの種類（`slim`、`alpine` など）は、`.github/scripts/policy.json` の `image_variants` で、対象ごとに決めます。空の文字は種類なしです。
Dependabot 用の Dockerfile を読むときは、種類が設定とちょうど合う `FROM` の行だけを受け付けます。種類が違う行、種類の無い行、種類が 2 つ付いた行は、エラーで止まり、CI が落ちます。
本番のイメージのビルドも、同じ設定から種類を取ります（`api/build.sh` が、バージョンに種類を付けたタグを `PYTHON_TAG` で渡します）。そのため、Dependabot が新しいバージョンを探すタグと、本番のビルドで使うタグは、種類が同じになります。
Dependabot は、種類の付いたタグを、同じ種類のままバージョンだけ上げました（`3.13.16-slim` から `3.13.18-slim`。[PR #101](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/101)）。`slim` 以外の種類では確かめていません。

Terraform 本体の更新は、次の流れで入ります。2026-12-11 より前は、Python と Node も同じ流れでした。

1. Dependabot が、Dependabot 用の Dockerfile のバージョンを上げる PR を出す。新しいバージョンを見つけること、cooldown を守ること、PR を作ることは、Dependabot が行う
2. `version-sync` の workflow が、Dependabot 用の Dockerfile のバージョンを `.python-version` などへ写す。写した変更は、同じ PR にコミットとして足す
3. CI が動く。PR は人に回る。コミットが 2 つになるので、自動マージの対象にはならない

写すコミットのメッセージには、`[dependabot skip]` という目印を入れます。
GitHub の文書（「Managing pull requests for dependency updates」）には、次の趣旨の記述があります。Dependabot は、余分なコミットが足された PR の rebase をやめます。コミットのメッセージに目印があれば、そのコミットの上から force push します。
目印が無いと、Dependabot は「ほかの人が編集した PR」とみなし、新しいバージョンが出ても PR を更新しません。作り直された PR はコミットが 1 つに戻るので、`version-sync` がもう一度写します。
目印のあるコミットの上から、新しいバージョンで Dependabot が PR を更新することは、まだ確かめていません（「目印の有無による違い」）。
Dependabot が「更新しない」とコメントした PR には、`version-sync` が 1 回だけコメントします。`@dependabot recreate` で作り直せることと、反応が無いときは PR を閉じればよいことを書きます。
目印を入れる前の記録は、次のとおりです。2026-11-15 に出た [PR #101](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/101)、[PR #102](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/102)、[PR #103](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/103) には、目印の無いコミットが足されていました。Dependabot は、Node と Terraform の PR に 11-23、Python の PR に 11-30、「新しいバージョンがあるが、ほかの人が編集したので更新しない」とコメントしました。3 本とも、11-15 のバージョンのままでした。
目印を入れたあと、2026-12-11 00:12（JST）に、3 本へ `@dependabot recreate` とコメントしました。止まっている PR への `version-sync` の知らせも、3 本とも付きました。
Node の PR（#102）は、00:13 に作り直されました。上げる先は 24.22.2-slim から 24.23.0-slim に変わりました。00:14 に `version-sync` がコミットを足しました。題は「バージョンの管理場所を dependabot/Dockerfile に合わせる [dependabot skip]」で、目印が入っています。CI は全部通りました。
Python の PR（#101）と Terraform の PR（#103）は、作り直されませんでした。足されたコミットに目印は無く、上げる先は 3.13.18-slim と 1.17.1 のままでした。
11:23 に、人が #103 を閉じました。次の Dependabot の実行で、Terraform 本体の新しい PR（#144。1.17.3）が出ました（「目印の有無による違い」）。
#101 は、閉じずに開けたままにしていました。上げる先の 3.13.18 は、当時 Dependabot が出せる範囲（3.13 の patch）で、いちばん新しいバージョンでした。閉じると、Dependabot は同じバージョンの PR を出し直しません（「閉じた PR と同じバージョンの扱い」）。
2026-12-11 の決定で、Dependabot は Python と Node の PR を出さなくなりました（この節の後半の、出る PR の範囲の表）。
19:27（JST）に、この決定を main に入れました（[PR #149](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/149)）。
直後の Dependabot の実行（[実行 48763746686](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48763746686)）のログには、「All versions of python ignored, no update allowed」と出ました。node にも同じ行が出ました。
Terraform 本体は今までどおり調べられ、「Pull request #144 already exists for hashicorp/terraform with latest version 1.17.3」で終わりました。
Dependabot は、開いていた #101（Python 3.13.18）と [PR #140](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/140)（Node 24.23.0）を閉じませんでした。
#140 は、19:28 に人が閉じました。Node は、セキュリティアップデートの [PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)（24.24.0）で上げます。
#101 は、開けたままにしています。3.13.18 は、セキュリティの修正を含むバージョンです。
`security-release` は、以前に同じバージョンの PR（[PR #58](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/58)。閉じた PR）を出しています。
`security-release` は、一度出したバージョンを出し直しません。閉じた PR のブランチも数えます。そのため、3.13.18 に上げる PR は #101 だけです。
#101 をマージするかは、人の判断を待っています。

目印のあるコミットが足された PR で、main のバージョンが変わったときの動きも、実物で見ました。
ruff と同じ実験（[PR #133](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/133)）で、main の Node（`.node-version` と Dependabot 用の Dockerfile）を 24.20.0 から 24.19.0 に下げました。`.github/dependabot.yml` にも 1 行足して、Dependabot の実行を起こしました。
00:35:22 に、Dependabot が新しい PR（[PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134)。24.19.0-slim から 24.23.0-slim）を出しました。00:35:26 に、#102 を「Superseded by #134.」とコメントして閉じました。
00:36:38 に、`version-sync` が #134 に目印のあるコミットを足しました。CI は全部通りました。
起きたのは、同じ PR への force push ではなく、新しい PR での置き換えです。
この続きの実験と、目印の有無による違いは、この節の終わりの「目印の有無による違い」にあります。

出る PR の範囲は、`.github/dependabot.yml` の `ignore` で決めています。
Python と Node のランタイムは、Dependabot に全部のバージョンを無視させています。
2026-12-11 に、利用者がランタイムの PR をセキュリティの修正を含むものだけにすると決めたためです。
Python と Node の PR は、`security-release` の workflow だけが出します（「セキュリティアップデートへの追随」）。

| 対象 | PR が出る更新 | 出ない更新 |
|---|---|---|
| Python | セキュリティの修正を含む patch（3.13.x の中）。`security-release` が出す | 修正を含まない patch。minor と major は、人が時期を決めて上げる |
| Node | セキュリティの修正を含むバージョン（24.x の中）。`security-release` が出す | 修正を含まないバージョン。major は、人が時期を決めて上げる |
| Terraform 本体 | patch、minor、major の全部。Dependabot が出す | なし |

セキュリティの修正を含まない patch は、PR になりません。次のセキュリティリリースで、まとめて上がります。
Node は、セキュリティアップデートも含めて、いちばん新しい minor にしかバージョンを出しません。24.20.0 に 24.20.1 は出ません。そのため、Node のセキュリティアップデートでは、minor も上がります。
2026-12-11 より前は、Python は patch を、Node は同じ major の中を、Dependabot が cooldown のあとに出していました。
ランタイムや Terraform 本体の PR が main と衝突したときは、`@dependabot recreate` とコメントします。反応が無いこともあります（[マニュアル](docs/manual.md) の「調べ方」）。目印の無いコミットが足された PR では、`@dependabot rebase` は断られました。2026-12-11 には、目印の無い #101 と #103 への `@dependabot recreate` にも反応がありませんでした。#103 を閉じると、次の Dependabot の実行で新しいバージョンの PR（#144）が出ました。目印のあるコミットで `@dependabot rebase` がどうなるかは、まだ確かめていません。目印のあるコミットが足された Node の PR は、main のバージョンが変わったとき、Dependabot が新しい PR に置き換えました（#102 から #134）。main のバージョンを戻したときは、同じ PR のまま作り直しました（#134）。
Dependabot 用の Dockerfile の `FROM` の間には、行を挟んでいます。隣り合う行を別々の PR が変えると、1 本目が入ったあとに、2 本目が衝突するためです。

`version-sync` がするのは、決まった場所の値を決まった場所に写すことだけです（`.github/scripts/versions.py` の `sync`）。

- 計算は鍵を持たない job で行います。PR の head を取り出し、バージョンを写します
- push は鍵を持つ job で行います。渡されたファイルを App のトークンでコミットするだけで、PR の中身は取り出しません。足せるファイルは、管理場所の 3 つ（`.python-version`、`.node-version`、`infra/versions.tf`）に限っています
- 対象は、Dependabot が push した、Dependabot 用の Dockerfile だけを変える PR です
- バージョンの記述が見つからない、2 か所ある、という場合は、何もせずに失敗します。失敗の理由と直し方を、PR にコメントで残します。同じ文面のコメントが既にあれば、重ねてコメントしません。PR の CI も、Dependabot 用の Dockerfile と管理場所の食い違いで落ちたままになります

Renovate は、`.python-version` や `.node-version` を直接書き換えられます。このリポジトリは Dependabot を使うと決めているので、Dependabot 用の Dockerfile と同期の仕掛けで補っています。

Dependabot 用の Dockerfile のイメージは Docker Hub のものに限ります。cooldown が Docker Hub のイメージにしか効かないためです。ほかのレジストリのイメージを書くと、CI が落ちます。

#### 目印の有無による違い

2026-12-11 に、目印のある PR と無い PR の違いを、同じ Dependabot の実行の中で見ました。
00:35（JST）の実行（[実行 48582107139](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48582107139)）で、Dependabot は、Node と Terraform 本体の両方で新しい PR の作成を求めました。
ログでは、どちらも `create_pull_request` の呼び出しが 204 で返っています。

| 対象 | 開いていた PR | 足されたコミットの目印 | 結果 |
|---|---|---|---|
| Node | [PR #102](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/102) | あり | 新しい PR（#134）が出た。#102 は「Superseded by #134.」で閉じた |
| Terraform 本体 | [PR #103](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/103) | なし | 新しい PR は出ず、#103 も変わらなかった。#103 を閉じたあとの実行で、新しい PR（#144）が出た |

Terraform 本体の側でも、エラーは出ていません。ログの結果の表には「created | hashicorp/terraform ( from 1.16.5 to 1.17.3 )」と出て、実行は成功で終わります。
Terraform 本体では、01:23、01:46、02:00、02:20（JST）の実行でも、作成を求めたのに新しい PR は出ませんでした。実行は、[48592090124](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48592090124)、[48596885124](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48596885124)、[48599719604](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48599719604)、[48602629644](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48602629644) です。
Terraform 本体の 1.17.3 は、2026-12-02 に Docker Hub に push されていて、cooldown を過ぎています。#103 の上げる先は、閉じるまで 1.17.1 のままでした。
#103 には、2026-11-23 に Dependabot の次のコメントが付いています。Python の PR（#101）にも、11-30 に同じ文のコメントが付いています。

> A newer version of hashicorp/terraform exists, but since this PR has been edited by someone other than Dependabot I haven't updated it. You'll get a PR for the updated version as normal once this PR is merged.

00:35 の実行では、Node の側だけ、main のバージョンも変わっていました。そこで、main のバージョンが変わっていない実行も見ました。
02:00 の実行では、Node の新しいバージョンを無視させたので、Node の新しい PR（#140）が出ました。main の Node は変わっていません。同じ実行で、Terraform 本体の新しい PR は出ませんでした（「閉じた PR と同じバージョンの扱い」）。
Dependabot の本体（dependabot-core）は、PR の作成を GitHub のサービスに求めるだけです。作るかどうかは、サービスの側で決まると見ています。サービスの側の判定は公開されていません。目印の有無で決まると明記した公式の記述も、見つかっていません。
ここまでの観察から、次のように読んでいます。目印の無いコミットが足された PR が開いていると、その依存の新しい PR は作られません。目印があれば、新しい PR が作られます。このとき、古い PR は閉じられます。

目印の無い PR が開いている間は新しい PR が出ない、という読みと合う結果が、もう 1 つ出ました。目印の無いコミットが残る #103 を、人が閉じたときの動きです。
2026-12-11 00:11 から 02:44（JST）までに、Dependabot の実行は 8 回ありました。8 回とも、Terraform 本体の 1.17.3 の PR の作成を求めましたが、PR は出ませんでした。その間、#103 は開いていました。
02:44 のあと、閉じるまで実行はありませんでした。#103 の上げる先は 1.17.1 で、00:12 の `@dependabot recreate` にも反応はありませんでした。同じときに頼んだ #101 にも、反応はありませんでした。
11:23 に、人が #103 を閉じました。Dependabot は、すぐに次のコメントを付けました。

> OK, I won't notify you again about this release, but will get in touch when a new version is available.

11:27 に、Dependabot の設定のコメントを 1 行足す PR（[PR #143](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/143)）をマージしました。このマージで、Dependabot の実行（[実行 48698224062](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48698224062)）が起きました。
11:27:43 に、新しい PR（[PR #144](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/144)。1.16.5 から 1.17.3）が出ました。11:28:38 に、`version-sync` が目印のあるコミットを足しました。
最初のコミットでは、CI の `automation` が落ちました。Dependabot 用の Dockerfile と `infra/versions.tf` のバージョンが、まだ食い違うためです。作りどおりの動きです。
目印のあるコミットのあとは、9 つのチェックが全部通りました。#144 は minor の更新なので、`needs-review` が付き、人の判断を待っています。
上げる先のバージョン（1.17.3）は、閉じる前と同じです。閉じる前の 8 回では PR が出ず、閉じたあとの 1 回目で出ました。
ただし、PR を作るかどうかの判定は公開されていません。閉じたことで出たというのは、観察からの読みです。

main のバージョンを戻したときは、目印のある PR が、同じ PR のまま作り直されました。
01:10（JST）に実験の変更を戻し、main の Node を 24.19.0 から 24.20.0 に戻しました（[PR #136](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/136)）。
01:12 の実行（[実行 48589669217](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48589669217)）で、Dependabot は #134 を作り直しました。コメントでは頼んでいません。
ログの Job definition は、`command: recreate` と `updating-a-pull-request: true` です。`update_pull_request` の呼び出しは 204 で返っています。
上げる元は 24.19.0-slim から 24.20.0-slim に変わり、上げる先は 24.23.0-slim のままです。01:13 に、`version-sync` が目印のあるコミットを足し直しました。

本当に新しいバージョンが公開されたときの動きは、まだ確かめていません。目印のある PR が同じ PR のまま更新されるか、新しい PR に置き換わるかは、分かっていません。
2026-12-11 から、Dependabot は Node を無視するので、`node:24.24.0-slim` では確かめられなくなりました。
Terraform 本体の次のバージョン（1.17.3 より新しいもの）が cooldown を過ぎたあとの Dependabot の実行で確かめます。[PR #144](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/144) には、目印のあるコミットが足してあります。この PR がどうなるかを見ます。

#### 閉じた PR と同じバージョンの扱い

Dependabot は、閉じた PR と同じバージョンの PR を、通常の実行では出し直しませんでした。
02:00（JST）に、実験で Node の 24.23 以上を一時的に無視させました（[PR #139](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/139)）。
Dependabot は #134（24.23.0）を「Superseded by #140.」とコメントして閉じ、[PR #140](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/140)（24.20.0 から 24.22.3）を出しました。`version-sync` が、#140 に目印のあるコミットを足しました。
02:19 に、無視の設定を外しました（[PR #141](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/141)）。
02:20 の実行（[実行 48602629644](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48602629644)）は、Node について何もしませんでした。ログには「Pull request #134 already exists for node with latest version 24.23.0-slim」と出ています。#134 は閉じています。
02:29 に、#140 へ `@dependabot recreate` とコメントしました。02:30 に、Dependabot が #140 を同じ PR のまま 24.23.0 で作り直しました（[実行 48604806240](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48604806240)。結果は「updated | node ( from 24.20.0-slim to 24.23.0-slim )」）。
02:32 に、`version-sync` が目印のあるコミットを足しました。ブランチの名前は `node-24.22.3-slim` のままです。
閉じた PR と同じバージョンは、通常の実行では出ませんでした。コメントで作り直しを頼むと、そのバージョンで作り直されました。

### GitHub Actions のバージョン

workflow が使う action は、コミットに固定しています。固定には、GitHub の workflow のロックファイル（`.github/workflows/actions.lock`）を使います。
workflow の `uses:` にはタグ（`actions/checkout@v6.0.3`）を書きます。実際に動くのはロックファイルに記録したコミットです。
ロックファイルは `gh actions-lock`（GitHub 公式の `gh` の拡張）が作ります。手では編集しません。

`uses:` を足したり変えたりしたときは、`uv run just lock-actions` を動かして、ロックファイルも一緒にコミットします。
ロックファイルと食い違う `uses:` を書いた workflow は、起動しません。CI の結果が付かないので、その PR はマージできません（[PR #89](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/89)、[実行 43686598573](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43686598573)。「This run likely failed because of a workflow file issue.」）。
Dependabot が action を上げる PR では、ロックファイルの書き換えも Dependabot が行います。人の手作業は要りません（[PR #69](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/69)）。

Dependabot は、action を上げる PR で、workflow のファイルとロックファイルの両方を書き換えます。
ライブラリと違い、patch の更新でも workflow のファイルが変わるので、action の更新は、すべて人が判断します。
`uses:` の書き方ごとに、実物で確かめた結果は次のとおりです。

| `uses:` の書き方 | Dependabot の動き | 証拠 |
|---|---|---|
| 完全なタグ（`@v10.3.2`） | patch でも minor でも、workflow のファイルとロックファイルの両方を変える | [PR #63](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/63)（patch）、[PR #64](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/64)（minor） |
| major だけのタグ（`@v6`） | major の更新だけを出す。patch と minor の更新は出ない。ロックファイルのコミットは、人が `gh actions-lock --relock` を動かすまで古いまま | [実行 43681122355](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43681122355)（`actions/cache@v6` に更新が出なかった） |

action の更新は patch も含めて人が判断します。理由は 2 つです。ロックファイルだけが変わる PR にならないことと、workflow が鍵を扱うことです。
その代わり、action の更新は、patch、minor、major を 1 本の PR にまとめます。まとめ方は、`.github/dependabot.yml` の `actions` のグループに書いています。Dependabot の実行は週 1 回なので、週に 1 本ほどになります。セキュリティアップデートは、待たずに別の PR で出ます。

そのため、`uses:` は完全なタグで書きます。major だけのタグで書くと、patch と minor の更新を取りこぼします。
major のタグを持たない action もあります（`astral-sh/setup-uv` に `v10` は無い）。

workflow のロックファイルは新しい機能で、書式と `gh actions-lock` は変わることがあります。確かめたのは、拡張の v0.4.1 です。

### cooldown

`cooldown` を 7 日にしています。公開から 7 日たつまで、そのバージョンは提案されません。
ただし、配布元によって、効くものと効かないものがあります。効かない配布元でも、設定は受け付けられ、警告も出ません。

| 配布元 | cooldown | 自動マージの対象に入るか |
|---|---|---|
| PyPI | 効く | 入る（`uv.lock`） |
| npm | 効く | 入る（`package-lock.json`） |
| Terraform のレジストリ | 効く | 入る（`.terraform.lock.hcl`） |
| Docker Hub のイメージ | 効く。日数はタグが Docker Hub に push された時刻から数える | 入らない。Dependabot 用の Dockerfile が変わる |
| Docker Hub 以外のイメージ | 効かない | 入らない。CI が `FROM` に書くことを止める |
| GitHub Actions | 効く。日数はタグが指すコミットの日付で数える | 入らない。workflow のファイルが変わる |
| セキュリティアップデート | かからない | 入る。patch で、ロックファイルだけが変わるとき |
| Python と Node の、セキュリティアップデート | かからない。`security-release` が出す（公開 3 日後の Node 24.24.0 の PR が出た。[PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)） | 入らない。Dependabot 用の Dockerfile と管理場所が変わる |

cooldown を設定から消しても、Dependabot は既定で 3 日の cooldown をかけます。
dependabot-core の `DEFAULT_COOLDOWN_DAYS = 3` と、GitHub の文書（Dependabot options reference の `cooldown`）に、そう書かれています。
実物でも、cooldown を消したあとに、公開から 1 日たたないタグが飛ばされました（次の段落）。

Docker Hub のイメージの日数は、nodejs.org などの公開日ではなく、タグが Docker Hub に push された時刻から数えます。
dependabot-core は、Docker Hub の API が返すタグの `tag_last_pushed` を使います（`docker/lib/dependabot/docker/update_checker.rb`）。
Node 24.24.0 は、nodejs.org で 2026-12-07 に公開されました。Docker Hub の API で見ると、`node:24.24.0-slim` の `tag_last_pushed` は 2026-12-10 02:51（JST）です。
2026-12-11 に、Dependabot 用の Dockerfile の設定で cooldown を 2 日にし（[PR #137](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/137)）、次に消しました（[PR #138](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/138)）。
どちらのあとの実行でも、`24.24.0-slim` は「Skipping tag 24.24.0-slim due to cooldown period」で飛ばされました。nodejs.org の公開からは 3 日を過ぎていて、push からは 1 日たっていません。
実験のあと、cooldown は 7 日に戻しました（[PR #139](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/139)）。

cooldown は悪意のあるバージョンが発覚するまでの時間を取るものです。防ぐものではありません。
確かめ方と実例は [docs/app-request.md](docs/app-request.md) の「cooldown の効く範囲」にあります。

人がロックファイルを作り直すときにも、npm では同じ日数の制限をかけています。
`uv run just lock-web` が、npm の `min-release-age=7` を付けて解き直します。
CI と本番のイメージの `npm ci` は、ロックファイルのとおりに入れるだけで、この設定の影響を受けません（手元で確かめました）。
この設定を `web/.npmrc` には書いていません。Dependabot も `.npmrc` を読むため、セキュリティアップデートで公開直後の修正を選べなくなるからです。

uv の同じ働きの設定（`exclude-newer`）は入れていません。設定はロックファイルに書き込まれ、Dependabot も従います。そのため、公開から 7 日たっていない修正のセキュリティアップデートが失敗します（dependabot-core の #16984）。

### セキュリティアップデートへの追随

ライブラリでは、セキュリティアップデートと通常の更新の違いは、cooldown を置くかどうかだけです。
Python と Node のランタイムは、2026-12-11 から、通常の更新の PR を出しません。

| 対象 | 通常の更新 | セキュリティアップデート |
|---|---|---|
| ライブラリ（PyPI、npm） | Dependabot が、7 日待って出す | Dependabot のセキュリティアップデートが、待たずに出す |
| Python と Node のランタイム | PR を出さない。次のセキュリティアップデートで、まとめて上がる（2026-12-11 より前は、Dependabot が 7 日待って出していた） | `security-release` の workflow が、待たずに出す（[PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)） |
| uv | ライブラリと同じ | ライブラリと同じ（PyPI のパッケージなので、Dependabot のセキュリティアップデートが届く） |

ライブラリのセキュリティアップデートが待たずに自動で入るのは、次の全部を満たすときです。

- GitHub の脆弱性のデータベース（GitHub Advisory Database）に登録された修正である。Dependabot がセキュリティアップデートを出すのは、この場合だけ
- patch の更新で、ロックファイルだけが変わる
- CI が通る

minor や major になる修正、manifest が変わる修正、CI が落ちる修正は、人が判断します。

コンテナイメージには、Dependabot のセキュリティアップデートがありません。
Dependabot のセキュリティアップデートは、GitHub Advisory Database に登録された修正にだけ出ます（前に挙げた条件）。
このデータベースが扱うエコシステムに、Docker は入っていません（[GitHub Advisory Database](https://docs.github.com/en/code-security/concepts/vulnerability-reporting-and-management/github-advisory-database)）。
Dependabot が対応するエコシステムの一覧でも、`docker` のセキュリティアップデートは「Not supported」です（[Supported ecosystems and repositories](https://docs.github.com/en/code-security/reference/supply-chain-security/supported-ecosystems-and-repositories)）。
ライブラリなら、`open-pull-requests-limit: 0` で通常の更新を止め、セキュリティアップデートだけを受けられます（[Configuring Dependabot security updates](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/secure-your-dependencies/configure-security-updates)）。
コンテナイメージでは、この方法を使えません。通常の更新を止めると、PR が 1 本も出なくなるためです。
cooldown でも分けられません。cooldown は、バージョンにセキュリティの修正が含まれるかを見分けないためです。
そこで、`.github/workflows/security-release.yml` が、Python と Node のセキュリティアップデートを探します。予約は 4 時間ごとですが、予約実行は GitHub に間引かれ、実際の間隔は 9〜16 時間でした。
見つけると、Dependabot 用の Dockerfile と管理場所をそのバージョンにする PR を、App が出します。判定は `.github/scripts/security_release.py` にあります。
2026-12-09 と 12-10 の予約実行は、PR を出す手前で失敗しました。新しいブランチの有無を調べる API が 404 を返すのを、失敗として扱っていたためです。直しを main に入れたあと、2026-12-11 00:12（JST）に手で動かした実行は、成功しました（[実行 48577304264](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48577304264)）。
この実行が、Python と Node を分けた今の形で PR を出した最初の実例です。Node を 24.20.0 から 24.24.0 に上げる PR が、Node だけの 1 本で出ました（[PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)）。ラベルは `dependencies` と `needs-review` です。
24.24.0 は、nodejs.org で 2026-12-07 に公開されたセキュリティのバージョンです。cooldown の中ですが、待たずに出ました。CI は全部通り、人の判断を受ける PR として開いています。
同じ実行で、Python の 3.13.18 は「PR をすでに出している」として見送られました。分ける前の形で出した [PR #58](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/58)（閉じた PR）のブランチに、同じバージョンがあるためです。

| 対象 | 見分け方 |
|---|---|
| Node | [nodejs.org のバージョンの一覧](https://nodejs.org/dist/index.json)の、バージョンごとの `security` の値。同じ major の中で、`true` のバージョンのうち、いちばん新しいもの |
| Python | 今のバージョンに効く脆弱性を [OSV](https://osv.dev) に聞く。その修正のコミットが、新しいバージョンで初めて入ったかを、python/cpython の履歴で確かめる。同じ minor の中で、修正が入ったバージョンのうち、いちばん新しいもの |

- 見分けは公開されている情報を読むだけの機械的な処理です
- 公式イメージが Docker Hub にまだ無いバージョンは、見送ります。次の回に確かめ直します
- 同じバージョンの PR は、2 度出しません。人が閉じた PR も出し直しません
- Python と Node は、別々の PR にします。同じ回に両方が見つかっても、まとめません
- 探す job は鍵を持ちません。PR を出す job は鍵を持ち、main のファイルと、渡されたバージョンの数字だけを使います
- PR は App が出すので、自動マージの対象になりません。コード所有者のレビューが要ります

2026-12-11 より前は、7 日たつと、Dependabot も同じバージョンを通常の更新として出していました。
今は Dependabot が Python と Node を無視するので、同じバージョンの PR が 2 本になることはありません。
代わりに、見分けの取りこぼしを拾う手立てが 1 つ無くなりました。
Python の見分け（OSV と python/cpython のコミット）が修正を見逃しても、今までは 7 日後に Dependabot が同じバージョンを出しました。今は、そのバージョンの PR は出ません。
補いとして、人が時々、公式のリリースの知らせと照らします（[マニュアル](docs/manual.md) の「ランタイムのセキュリティリリースの照らし合わせ」）。

Docker Hub の公式イメージは、同じタグのまま作り直されます。Dependabot は最後に push された日で cooldown を数えます。そのため、Dependabot 用の Dockerfile の通常の更新（今は Terraform 本体）は、作り直しのたびに遅れます。

Python と Node のランタイム、Terraform 本体の PR は、すべて人が判断します。
Terraform 本体の PR が出ると、`infra/versions.tf` を書き換えるコミットが機械で足され、CI が動き、コード所有者にレビューの依頼が付きます。
`security-release` の PR は、管理場所も一緒に書き換えた形で出ます。どちらも、人が行うのは承認だけです。

### リリースのときの記録

ベースイメージは、タグを patch まで固定しますが、ダイジェスト（`sha256:…`）では固定しません。Docker Hub の公式イメージは、同じタグのまま中身が作り直されます。本番のイメージをビルドするたびに、その時点で最新の作り直しを使います。そのため、同じコミットでも、リリースの日が違えば、中身が違うことがあります。ダイジェストで固定しないのには、理由があります。Dependabot には、同じタグのダイジェストだけの更新を止める試験的な切り替えがあります（dependabot-core の #15103）。これが有効になると、ベースイメージの修正が知らせなしに届かなくなります。今の形は、ビルドのたびに最新を使うので、この点では安全です。

ダイジェストを固定しない代わりに、リリースのたびに、使ったものを記録します。記録はリリースごとに作り直します。先に、言葉を 4 つ説明します。

- SBOM: イメージに入っているものの一覧（Software Bill of Materials）です。
- 来歴（provenance）: 何を使って、どこで、どのコミットからビルドしたかの記録です。
- 証明（attestation）: イメージのダイジェストに結び付いた、GitHub が署名した記録です。あとから本物だと確かめられます。
- SPDX: SBOM を書くための標準の形式の 1 つです。もう 1 つよく使われるのが CycloneDX です。この仕組みが出すのは SPDX 2.3 です（「SBOM の形式」）。

リリースの workflow（`.github/workflows/release.yml`）は、バージョンのタグ（`v*`）を push したときだけ動きます。api のイメージを、今の Dockerfile のままビルドし、ghcr に push して、次を残します。ベースイメージは、タグで指したままで、ダイジェストでは固定しません。

| 残すもの | 形 | 中身 | 証明 |
|---|---|---|---|
| イメージの SBOM | `sbom.spdx.json`（SPDX） | 最終のイメージに残るもの。OS のパッケージ（`openssl` など）と Python のライブラリ。BuildKit がスキャンする | 署名付き（`actions/attest` に SBOM を渡す。イメージのダイジェストに結び付く） |
| フロントエンドの本番の依存の SBOM | `web.sbom.spdx.json`（SPDX） | `web/package.json` の `dependencies`（`date-fns`、`zod`）。`web/package-lock.json` から `npm sbom --package-lock-only --omit dev` で作る。依存を入れずにロックファイルだけを読むので、パッケージの install script は動かない。開発用の依存は入れない | 署名は無い。同じリリースのコミットの `package-lock.json` から作り、Release に添付して結び付ける |
| 来歴 | 署名付きの証明（`attest-build-provenance`） | 使ったベースイメージ（`python`、`node`、`astral/uv`）が、ダイジェスト付きで載る | 署名付き |

載せるものと、載せないものの線は、次のとおりです。

SBOM に載せるのは、出荷するものにコードとして入るものです。最終のイメージに残る OS のパッケージと Python のライブラリは、イメージの SBOM に載せます。フロントエンドの本番の依存は、フロントエンドの SBOM に載せます。フロントエンドのライブラリは、ビルドで出荷されるファイルに入りますが、`node_modules` としては残りません。イメージのスキャンには出ないので、ロックファイルから別に作ります。

載せないのは、ビルドのときだけ使い、出荷されるものにコードが入らないツールです。フロントエンドの開発用の依存（テストや型のツール）、uv、Node のイメージそのものが当たります。これらは、来歴（何を使ってビルドしたか）とロックファイル（GitHub の依存の一覧と Dependabot アラート）で追います。

Go の実行ファイルを足す場合は、フロントエンドと違って、別の SBOM を作らずに済みます。Go は、組み込んだモジュールとバージョンを実行ファイルに書き込むので、スキャナーがそれを読みます。リポジトリの外の使い捨てのイメージで試しました（2026-11-18、docker 29.5.2、buildx v0.34.0、syft v1.51.0）。`golang:1.23-bookworm` のステージで、`github.com/google/uuid v1.6.0` を使う小さいプログラムをビルドしました。ビルドの指定は、`CGO_ENABLED=0`、`-trimpath`、`-ldflags="-s -w"` です。実行ファイルだけを `python:3.13.16-slim` の最終ステージに入れ、`--sbom=true` でイメージをビルドしました。イメージの SBOM に golang の 3 件が載りました。自分のモジュール（バージョンは UNKNOWN）、`github.com/google/uuid v1.6.0`、`stdlib go1.23.12` です。来歴には golang のベースイメージがダイジェスト付きで載りました。`-s -w` と `-trimpath` では消えません。実行ファイルを圧縮したり難読化したりすると読めなくなる見込みですが、試していません。この見本には Go のステージは入れていません。Go を足すなら、`go.mod` と Go のバージョンも Dependabot の対象に入れます（要件 8）。

「この脆弱性のバージョンが、リリースしたものに入っているか」は、`uv run just sbom-find <タグ> <パッケージ名>` で調べます。Release に添付した 2 つの SBOM の両方を見ます。例を[マニュアル](docs/manual.md)に書きました。

Release の添付（SBOM）は、公開のリポジトリでは誰でもダウンロードできます。この仕組みを入れる先のリポジトリが非公開なら、リポジトリを読める人だけがダウンロードできます。ghcr のイメージ自体は非公開のままで、`sbom-find` は Release の添付（公開）を読むので、イメージが非公開でも調べられます。

このリポジトリには本番へ出すリリースの流れはありません。この workflow は見本で、この仕組みを入れる先のリリースの workflow の形を示します。試しのタグ `v0.0.2` で、実物を通しました（2026-11-18）。
そのあと、2026-12-11 に、3 つの点を変えました。フロントエンドの SBOM を、依存を入れずにロックファイルだけから作ります（`npm sbom --package-lock-only`）。イメージの SBOM の証明は、`attest-sbom` から `actions/attest` に替えました。証明の検証では、署名した workflow を指定します。
immutable releases（公開した Release の添付とタグを変えられなくする GitHub の機能）にも合わせました。
Release を下書きで作り、SBOM を添付してから公開します。同じタグの Release が公開済みなら、イメージを push する前に止めます。
immutable releases が有効なら、公開のあとに `gh release verify` で Release の attestation を確かめます。無効なら、この確認は飛ばします。
手順とやり直しのときの動きは、[マニュアル](docs/manual.md)の「リリースの手順」にあります。

変えたあとの形は、試しのタグ `v0.0.3` で実物を通しました（2026-12-11、[実行 48745852632](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48745852632)）。
このリポジトリでは、同じ日に immutable releases を有効にしています（[GitHub の設定](docs/github-settings.md)）。
全部の step が成功し、Release `v0.0.3` は 17:34（JST）に公開されました。`isImmutable` は `true` です。

- フロントエンドの SBOM は、ロックファイルだけから作れました。パッケージは root の `web` を含めて 3 件です。`date-fns 4.1.0` を含み、`vitest` と `typescript` は含みません。
- イメージの SBOM は 124 件で、`openssl 3.5.7-1~deb13u3` と `python 3.13.16` が入っています。
- イメージの来歴と SBOM の証明は、その場の検証を通りました。検証では、署名した workflow に `release.yml` を指定しています。
- 公開のあとの `gh release verify` が成功し、2 つの添付の `gh release verify-asset` も通りました。手元からの `gh release verify v0.0.3` も通りました。

やり直しのときの動きは、まだ実物で確かめていません。下書きが残ったときの続きと、公開済みのときに止まるところです。immutable releases が無効のときに、検証を飛ばす動きも確かめていません。
公開済みの Release の添付を変えようとして断られるところも、試していません。
「SBOM の形式」と「かかる時間」の数字は、`v0.0.2` で測ったものです。

#### SBOM の形式

2 つの SBOM はどちらも SPDX の JSON です。実物のファイル（`v0.0.2` の Release の添付）の `spdxVersion` は `SPDX-2.3`、`dataLicense` は `CC0-1.0` です。ファイルの名前、形式、作るツールは、次のとおりです。

| ファイル | 形式 | 作るツール | 件数 |
|---|---|---|---|
| `sbom.spdx.json` | SPDX 2.3 の JSON | BuildKit のスキャン（`creationInfo` は `syft-v1.51.0`、`buildkit-v0.34.2`、`Organization: Anchore, Inc`） | 124 |
| `web.sbom.spdx.json` | SPDX 2.3 の JSON | npm（`npm sbom`。`creationInfo` は `npm/cli-11.19.0`） | 3（`web` と `date-fns`、`zod`） |

1 件のパッケージは、次のように書かれます（イメージの SBOM の `openssl`）。受け取る側は、これを見れば、どの項目が届くかが分かります。

```json
{
  "name": "openssl",
  "versionInfo": "3.5.7-1~deb13u3",
  "supplier": "NOASSERTION",
  "licenseConcluded": "NOASSERTION",
  "licenseDeclared": "Apache-2.0 AND LicenseRef-Artistic AND GPL-1.0-only AND GPL-1.0-or-later",
  "externalRefs": [
    { "referenceType": "purl",      "referenceLocator": "pkg:deb/debian/openssl@3.5.7-1~deb13u3?arch=amd64&distro=debian-13.7" },
    { "referenceType": "cpe23Type", "referenceLocator": "cpe:2.3:a:openssl:openssl:3.5.7-1~deb13u3:*:*:*:*:*:*:*" }
  ]
}
```

載る項目と、空になる項目は、次のとおりです。公的な目安（CISA の SBOM 最小要素。日本では経産省の SBOM の手引が、同じ NTIA 由来の要素を指す）の項目の名前に合わせています。数字は実物の `v0.0.2` のファイルを数えたものです。

| 項目 | イメージの SBOM（124 件） | フロントエンドの SBOM（3 件） |
|---|---|---|
| 名前 | 載る | 載る |
| バージョン | 載る（124 件中 123 件） | 載る |
| 一意の識別子 | purl 116 件。OS のパッケージは cpe も載る | purl（`pkg:npm/...`）。cpe は無い |
| 依存関係 | 載る | 載る |
| 作成者（作ったツール） | 載る（syft、BuildKit） | 載る（npm） |
| 作成の時刻 | 載る | 載る |
| ハッシュ | 空（124 件とも無し） | SHA512（`date-fns`、`zod`。root は無し） |
| ライセンス | 宣言は 90 件、確定は 5 件（ほかは NOASSERTION） | 宣言は MIT（root は NOASSERTION） |
| 供給元（supplier） | 一部（syft が deb の Maintainer を入れる。60 件。`openssl` を含む残りは NOASSERTION） | 無し |

SPDX と CycloneDX は、どちらも SBOM の標準の形式で、どちらも標準として通ります。SPDX は Linux Foundation が進め、ISO/IEC 5962 です。CycloneDX は OWASP が進める形式で、脆弱性や VEX を扱う項目が充実しています。この仕組みが SPDX を出すのは、BuildKit のスキャン（`--sbom`）が SPDX の JSON を既定で出すためです。

CycloneDX が要るときの方法を、リポジトリの外の手元で 1 回試しました（syft v1.51.0、npm 11.6.2）。ツールは、公開から日数のたったバージョンを使いました（syft v1.51.0 は 2026-08-10 のビルド）。

- イメージの側は 2 通りあります。
  - 出来た SPDX を変換する: `syft convert sbom.spdx.json -o cyclonedx-json=image.cdx.json`。出来た CycloneDX の `specVersion` は 1.7 でした。124 のパッケージ（`library` 123、`operating-system` 1）が、そのまま移りました。ファイルの 2680 件も移り、component は合計 2804 件になりました。`openssl` の名前・バージョン・purl・ライセンスは残り、supplier は空のままです。
  - イメージをスキャンし直す: `syft <イメージ> -o cyclonedx-json`。手元の OCI レイアウトで、このコマンドが CycloneDX を出すことは確かめました。ただし、リリースしたイメージ（非公開の ghcr）をスキャンし直すには `read:packages` のトークンが要り、ここでは走らせていません。
  - 情報を落とさないのは変換のほうです。変換は、署名付きの証明が結び付く相手（ビルドの時点の SPDX）と同じ中身を保ちます。スキャンし直すのは別のスキャンなので、件数や項目がずれることがあります。
- フロントエンドの側: `npm sbom --sbom-format cyclonedx --omit dev`。出来た CycloneDX の `specVersion` は 1.5（npm 11.6.2）でした。component は 2 件（`date-fns`、`zod`。root は `metadata` に移る）で、SPDX の側と同じ依存です。
- CycloneDX の形式のバージョンは、ツールで違いました（syft は 1.7、npm は 1.5）。
- リリースの workflow を CycloneDX に変えることは、この見本では試していません。作るツールの出力の指定を変えることになります。

#### かかる時間

試しのリリース `v0.0.2`（[実行 44205910873](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/44205910873)）で測りました。全体で 87 秒です。内訳は次のとおりです。

| 段階 | 秒 |
|---|---|
| 準備（setup-python、setup-uv、setup-node） | 13 |
| ビルドと SBOM と来歴と push | 34 |
| SBOM の取り出し | 2 |
| フロントエンドの SBOM | 2 |
| 証明の作成（来歴 8、SBOM 11） | 19 |
| 検証 | 4 |
| Release の作成と添付 | 3 |

SBOM のスキャンそのものは、手元のビルドの記録で 2 秒ほどで、スキャナーのダウンロードに 7 秒ほどかかります。SBOM を付けない CI の `image` の job は 39 秒です。リリースの workflow は、タグを打ったときだけ動き、PR の CI には足していません。イメージが大きくなればスキャンは延びる見込みですが、本物の大きさでは測っていません。

## 手元の始め方

使うバージョンは次のファイルにあります。入れ方は自由です。

| ツール | バージョンのあるファイル | このファイルを読むツールの例 |
|---|---|---|
| Python | `.python-version` | uv、pyenv、mise、asdf |
| Node | `.node-version` | nodenv、fnm。mise と asdf は設定が要る |
| uv | 決まったバージョンは無い。`pyproject.toml` の `required-version` の下限（0.13）以上であればよい | uv 自身（古すぎると止まる） |
| Terraform | `infra/versions.tf` の `required_version` | terraform 自身（バージョンが違うと止まる） |

バージョンを管理するツールを使わない場合は、ファイルに書いてあるバージョンを、次のように入れます。

- uv: 公式のインストーラで入れる（`curl -LsSf https://astral.sh/uv/install.sh | sh`）。すでに入っていれば、そのままでよい
- Python: 入れなくてよい。uv が `.python-version` のバージョンをダウンロードする。「No interpreter found for Python ...」と出たら、手元の uv が古く、その Python をまだ知らない。`uv self update` で uv を更新する
- Node: nodejs.org から、そのバージョンを入れる

手元の Python と Node のバージョンが管理場所と違うと、テストが落ちます。どのツールで入れても同じです。
`tests/test_toolchain.py` が Python を、`web/src/toolchain.test.js` が Node を、ファイルのバージョンと比べます。

`.node-version` を読むツールの設定は、[マニュアル](docs/manual.md) の「手元の始め方」にあります。

最初に `uv sync` を動かします。作業は `uv run just <レシピ>` で動かします。レシピは直下の `justfile` にあり、`uv run just --list` で、一覧と説明が出ます。

```sh
uv run just test          # CI と同じテストを、手元で全部（本番のイメージのビルドは除く）
uv run just workspace     # CI の job を 1 つずつ。ほかに api、web、infra、automation
uv run just image -t api  # 本番のイメージ
```

just は、ruff や pytest と同じ開発用の依存です（PyPI の `rust-just`）。`uv sync` で入り、`uv run just <レシピ>` で動きます。

### 人がバージョンを変える手順

ふだんの更新では人はファイルを編集しません。レビューと承認だけを行います。
minor や major を上げるなど、人が意図してバージョンを変えるときは、管理場所（`.python-version`、`.node-version`、`infra/versions.tf`）を書き換え、`uv run just align` を動かします。Dependabot 用の Dockerfile が、管理場所に揃います。

`uv run just align` を動かし忘れた PR は、CI の `automation` が落とします。
ライブラリの範囲や、workflow の action を変えるときのレシピは、[マニュアル](docs/manual.md)の「バージョンを変える手順」にあります。

## 設定の反映

GitHub の設定と、自動マージ用の GitHub App の権限は、`.github/repo-settings/` のファイルに宣言して管理します。
apply が扱う項目は、画面で変えても、次の反映で宣言の値に戻ります。変えるときは宣言のファイルを書き換えます。

| レシピ | すること |
|---|---|
| `uv run just settings-plan <owner>/<repo>` | 実物と宣言の差を表示する。GitHub からは読むだけ。差か手で行う作業があれば、終了コード 2 を返す |
| `uv run just settings-apply <owner>/<repo>` | 差を反映する。ruleset を最初に反映し、失敗しても残りを続ける。失敗のあとは消す操作をしない |

apply は、宣言に無いラベル、リポジトリ変数、ruleset と、environment を使える余分なブランチを消します。
environment 自体と App の権限は変えません。違いは「!」の行で知らせます。

どの設定がどの値で、どのファイルのどの項目に書いてあるかは、[GitHub の設定と App の権限](docs/github-settings.md)にまとめました。
その設定が何を守っているか、App の権限ごとの用途、画面でしか確かめられない項目も、同じ文書にあります。
App の作り方は [docs/github-app.md](docs/github-app.md) に、作成の依頼書は [docs/app-request.md](docs/app-request.md) にあります。

## 範囲の見直し

`dependabot-stats` の workflow が、週に 1 回、Dependabot の PR を数えます。
出た本数、自動でマージされた本数、人が触った本数が、更新の種類ごとに分かります。
人が承認するだけの PR が多ければ、`AUTOMERGE_DEV_MINOR` で範囲を広げます。

## 残る制約

- patch の更新でも、人の承認が要るものがあります。Python と Node のランタイム、Terraform 本体のバージョン、Actions の `uses:`、`==` で固定した依存です。どれも、バージョンを書いたファイルが変わるためです
- 本番のイメージは、uv を Docker Hub のイメージ（`astral/uv`）から取ります。uv の更新の PR は PyPI のバージョンで出るので、そのバージョンのイメージが Docker Hub にまだ無いと、`image` の job が落ちます
- 手元のバージョンの照合は、テストを動かしたときに働きます。別のバージョンを入れた人は、テストが落ちて気づきます
- Dependabot は、依存ごとに最新のバージョンだけを提案します。範囲を超えるバージョンが出ている依存では、範囲の中の patch は提案されません
- uv の方針は Dependabot のライブラリ判定に頼っています。同じ名前のパッケージが PyPI に登録されると、判定が変わることがあります
- 人が 1 人だけの組織では、ruleset を入れたあとに main を変える手段がありません。自分の PR を自分で承認できないためです。この検証では、main の変更のたびに ruleset を一時的に緩めました。手順は[マニュアル](docs/manual.md)の「人が 1 人の組織で、人の PR を main に入れる手順」にあります
- App は CODEOWNERS のコード所有者になれないので、コード所有者のレビューの規則で免除しています。App が通す PR をロックファイルだけに絞るのは、`dependabot-merge` の workflow の判定だけです（「コード所有者」）
- CI やマージキューで落ちた patch の PR には、人に回す印が付きません。`automerge` ラベルのまま開いて残るので、人が一覧で見つけます（「自動マージの workflow」）
- 自動でマージされる patch の PR でも、コード所有者にレビューの依頼の通知が届きます。CODEOWNERS の依頼は PR を開いた時点で付くので、止められません
- Python と Node のランタイムの PR は、セキュリティの修正を含むバージョンだけです。見分けが修正を見逃すと、そのバージョンの PR は出ません。人が時々、公式のリリースの知らせと照らして補います
