# dependabot-merge-queue-lab

Dependabot の更新を、人の手間を抑えながら安全に取り込む運用の実物です。
patch の更新はテストが通れば自動でマージし、それ以外は人に依頼します。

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
| `.python-version`、`.node-version`、`infra/versions.tf`、`uv.lock`、`api/uv.lock` | バージョンの管理場所とロックファイル。開発者が見るファイル | 見本の値だが、仕組みが決まったパスで読む。`.github/scripts/versions.py` が参照する |
| `api/Dockerfile`、`api/build.sh` | 本番の API のイメージ | 見本の一部だが、仕組みの CI（`image` の job）が使う |
| `tests/test_toolchain.py`、`web/src/toolchain.test.js` | 手元のバージョンの照合 | 見本の一部だが、仕組みの一部（要件 11） |
| `packages/`、`api/`、`web/`、`infra/`、`tests/` の残り | 更新される側の、見本のコード | 見本 |

この仕組みをほかのリポジトリへ広げることは、要件の対象外です（[requirements.md](docs/requirements.md)）。この表は、このリポジトリの中で、どれが仕組みで、どれが見本かを分かるためのものです。仕組みは、`.python-version`、`.node-version`、`infra/versions.tf`、`uv.lock` を決まったパスで読みます。これらを欠くと、CI が落ちます（仕組みのテストを、`infra/versions.tf` と `api/Dockerfile` を欠いた状態で動かすと、21 本が失敗します）。

`.github/scripts/` のスクリプトは、Python の標準ライブラリだけで書いてあります。App の鍵を持つ job の中で動くので、外部のパッケージを入れない形にしています（鍵を渡す `gh` と、署名に使う `openssl` は、runner のイメージのものを使います）。テストも、同じ理由で unittest です。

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

`dependabot/Dockerfile` は、バージョンを管理する場所ではありません。Dependabot に新しいバージョンを見つけさせるためのファイルで、中身は機械が上のファイルに揃えます（「バージョンの更新の流れ」）。

## 運用の決まり

| 更新 | 変わるファイル | 扱い |
|---|---|---|
| 範囲の中の patch | ロックファイルだけ | CI が通れば自動で承認し、マージキューに入れる |
| 範囲の中の minor | ロックファイルだけ | 人に依頼する。所有者の承認が要る |
| 範囲を超える更新、major | manifest も変わる | 人に依頼する。所有者の承認が要る |
| Python と Node のランタイム、Terraform 本体のバージョン | 管理場所（`.python-version`、`.node-version`、`infra/versions.tf`）と、Dependabot 用の `dependabot/Dockerfile` | 人に依頼する。所有者の承認が要る。Python は patch だけ、Node は同じ major の中だけ、Terraform は全部の PR が出る |
| Python と Node の、セキュリティアップデート | 管理場所と、Dependabot 用の `dependabot/Dockerfile` | cooldown なしで workflow が PR を出す。人に依頼する。所有者の承認が要る |
| 固定したバージョン（Actions の `uses:`、`==` で書いた依存） | バージョンを書いたファイル | 人に依頼する。所有者の承認が要る |
| セキュリティアップデート | 更新による | cooldown なしで、依存ごとに出る。振り分けは上の行と同じ。patch でロックファイルだけなら、CI が通れば自動でマージする |
| CI が落ちた patch | ロックファイルだけ | 承認せず、人に依頼する。所有者の承認が要る |

自動マージの条件は、semver の種別と、変わるファイルの 2 つです。
種別が patch で、変わるファイルがロックファイルだけのときに限って、自動でマージします。
patch、minor、major は、更新の対象として名指しされた依存（直接の依存）の上がり幅で決めます。その更新に伴ってロックファイルの中で変わる間接の依存（子、孫）の上がり幅は、判定に使いません。間接の依存が互換性を保つ責任は、直接の依存の作者にあります。壊れる更新は、テスト（本番のイメージのビルドを含む）で止めます。
セキュリティアップデートと通常の更新の違いは、cooldown の有無だけです。

## 仕組み

### バージョンの書き方

バージョンは範囲で書きます（`>=9.0,<10`、`^4.6.0`、`~> 3.3.0`）。
範囲の中の更新では、ロックファイルだけが変わります。範囲を超える更新では、manifest も変わります。

- npm は `versioning-strategy: increase-if-necessary` を指定します
- uv は `versioning-strategy` を指定しません。`pyproject.toml` の `[project]` に `description` を書き、PyPI に無い名前を付けます。Dependabot がライブラリとみなし、範囲を広げる方針を選びます
- Terraform のプロバイダは `~>` で書きます

### 所有者

`.github/CODEOWNERS` で、すべてのファイルに個人の所有者（`kazufusa`）を付けています。ロックファイルも含みます。
所有者のレビューは、ruleset `owners` で必須にしています。

| ruleset | 求めること | 対象から外す主体 |
|---|---|---|
| `main` | PR、承認 1 件、必須のチェック、マージキュー | なし |
| `owners` | 所有者のレビュー | 自動マージの App |

App は CODEOWNERS の所有者になれません。そのため、所有者のレビューの規則から App を外しています。
App が所有者のレビューなしで通すのは、ロックファイルだけを変える Dependabot の PR です。
この絞り込みは、振り分けの判定で行います。ruleset でファイルごとにレビューを求める規則（`required_reviewers`）には、team しか指定できません。個人の所有者では使えないので、GitHub 側の歯止めはありません。
人が出した PR は、ロックファイルだけの変更でも、所有者の承認が要ります。
必須のチェック、マージキュー、承認 1 件には、対象から外す主体がいません。App もこの 3 つを通します。

対象から外す指定は、`exempt`（その主体には規則を当てない）です。
`always`（迂回を許す）では、マージキューに入れる操作が承認待ちで拒否されました。

### PR のまとめ方

PR にまとめるのは、バージョンが連動するライブラリ群だけです。それ以外は、patch も minor も major も、依存ごとに 1 本ずつ出します。

- まとめている群は、npm の `vitest` と `@vitest/...` です。同じバージョンでないと動かないので、`.github/dependabot.yml` の `vitest` のグループで一緒に上げます（[PR #77](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/77)。2 件が 1 本にまとまった）
- 群の PR に patch と minor が混ざったときは、いちばん大きい種別で扱います。minor が 1 つでも入っていれば、人が判断します
- GitHub Actions だけは例外で、patch、minor、major を 1 本にまとめます。人が判断するためです

更新の種類（patch、minor）でまとめるグループは、作りません。作ると、自動マージが止まります。

- 種類のグループの PR が開いていると、Dependabot は、そのディレクトリの全部の依存を処理済みとみなし、ほかの更新を出しません
- minor のグループの PR が人の判断を待っている間、patch の PR が出なくなりました（[実行 43682150672](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43682150672)。ログは「Adding dependencies as handled」「Skipping hashicorp/null in group patch as it has already been handled by a previous group」）。エラーは出ません
- グループをやめると、minor の PR が開いたままでも、patch の PR が出て、自動でマージされました（[PR #79](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/79)、[PR #85](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/85)、[PR #87](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/87)）

開発用の依存の minor を自動マージの対象に足すときは、リポジトリ変数 `AUTOMERGE_DEV_MINOR` を `true` にします。変数は `.github/repo-settings/settings.json` の `variables` に書き、`uv run just settings-apply <owner>/<repo>` で反映します。
振り分けは、グループの名前を見ません。種別と依存の種類を、Dependabot が署名したコミットのメッセージから読みます。

セキュリティアップデートのメタデータには、種別が書かれません。
振り分けは、Dependabot が同じコミットメッセージに書く「from 旧いバージョン to 新しいバージョン」から種別を求めます。
数字 3 つのバージョンどうしで、3 つ目だけが上がっているときに patch とみなします。それ以外は人に依頼します。

### 同時に開く PR の上限

`open-pull-requests-limit` は、設定（エコシステムとディレクトリの組）ごとに 10 本です。
開いている PR が上限に達すると、Dependabot は新しい PR を作りません。patch の PR も出なくなり、自動マージが止まります。

- 実物で確かめました。上限を 3 に下げ、人の判断待ちが 4 本ある状態にすると、patch の PR は作られませんでした。Dependabot の実行は成功し、ログには「created」と出ます（[実行 43684334942](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43684334942)）。エラーは出ません
- 上限を 10 に戻すと、同じ PR が出て、自動でマージされました（[PR #87](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/87)）
- 気づき方: 残りが 2 本以下になると、「Dependabot の PR が上限に近づいています」という Issue が 1 件立ちます。`dependabot-merge` の workflow が、毎時、設定ごとの本数を数えています（`.github/scripts/dependabot_limit.py`）。本数が減ると、Issue は自動で閉じます
- 直し方: 人の判断待ちの PR（`needs-review` ラベル）を、マージするか閉じます
- セキュリティアップデートの PR は、別の枠で出る決まりです。このリポジトリでは確かめていません

### PR の本数と CI の回数

種類でまとめるのをやめたあと、Dependabot が 1 回の確認で出した PR は 13 本でした（2026-11-15）。

| 測ったもの | 数字 |
|---|---|
| 同時に開いている Dependabot の PR | 14 本（uv の直下 3、`/api` 3、npm 3、Terraform 1、Dependabot 用の Dockerfile 3、Actions 1）。2026-11-15 の終わりの時点 |
| 自動でマージされた PR | 実物で確かめた例は、置き方を `.github` の下へ移す前に #85・#87・#93 など、移した後に [#108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108)・[#109](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/109)。Dependabot の push からマージまで 2〜3 分。累計の本数は、手で書くと古くなるので `dependabot-stats` の出力（週 1 回）で見る |
| CI の回数 | PR 1 本につき 1 回。自動でマージされる PR は、マージキューの CI が 1 回と、main に入ったあとの CI が 1 回加わる（PR #79 では、合わせて 3 回）。バージョンの同期がコミットを積む PR は、もう 1 回 |
| 同じロックファイルを変える PR どうしの衝突 | 起きなかった。`uv.lock` を変える PR が 4 本開いた状態で 1 本が入っても、残りは作り直されず、CI も走り直さなかった |

人が見る PR の本数は、次のとおりです。

| 種類 | 今開いている本数 | ふだんの出方 |
|---|---|---|
| ライブラリの minor | 7 本（vitest の群の 1 本を含む） | 依存ごとに、新しい minor が出た週に 1 本 |
| ライブラリの major | 2 本 | 依存ごとに、新しい major が出た週に 1 本 |
| ライブラリの patch で、人に回ったもの | 1 本（テストが落ちた phonenumbers） | テストが落ちたときと、`==` で固定した依存 |
| Python と Node のランタイム、Terraform 本体 | 3 本 | 対象ごとに、新しいバージョンが出た週に 1 本。セキュリティアップデートは、待たずに別の 1 本 |
| GitHub Actions | 1 本 | 週に 1 本 |

今開いている 14 本は、どれも本物の更新です。検証用に作った PR は、残っていません。
本数が多いのは、このリポジトリを古いバージョンから始め、2 日間、人が 1 本も判断していないためです。溜まっていた更新が、1 回目の確認でまとめて出ました。
2 週目以降に、週に何本出るかは、測っていません。上限は、依存の数（ライブラリ 17、ランタイムと Terraform 本体 3、Actions 1）です。

種類でまとめていたときは、patch の PR はディレクトリごとに 1 本、CI も 1 回でした。依存ごとに出す形では、patch の更新がある依存の数だけ、PR と CI が増えます。
同じロックファイルの patch が 3 本以上重なった場合は、測れていません。このリポジトリには、同時に patch の更新がある依存が、ロックファイルごとに 1 つしかありませんでした。

### 振り分け

`.github/workflows/dependabot-merge.yml` が、開いている Dependabot の PR を見直します。
CI が終わったとき、毎時、手動の 3 通りで動きます。判定は `.github/scripts/dependabot_merge.py` にあります。

- 判定は main のバージョンで動きます。PR の中身は実行しません
- 種別は、Dependabot がコミットメッセージに書くメタデータで判定します
- コミットが GitHub 自身の鍵で署名されていることと、その head を push したのが Dependabot であることを確かめます。作者の欄は自由に書けるので、判断に使いません
- 人が見る PR には、`needs-review` ラベルと理由のコメントを付けます。レビューの依頼は、GitHub が CODEOWNERS から付けます
- 自動マージする PR には、CI が通ったあとで承認を付け、`automerge` ラベルを付けて、マージキューに入れます
- マージキューの CI で外された PR も、人に依頼します

承認とマージキューへの投入は、専用の GitHub App が行います。

- `GITHUB_TOKEN` でキューに入れると、merge_group の CI が起動せず、キューが止まります。App のトークンで入れると起動します
- App の鍵は environment `automerge` の secret に置きます。この environment は main だけが使えるので、ほかのブランチの workflow からは鍵を読めません
- 「GitHub Actions による PR の承認」は無効にします。人が自分のブランチに workflow を足しても、自分の PR は承認できません

### レビューの依頼

レビューの依頼は、CODEOWNERS の所有者に付きます。team は使いません。

- CODEOWNERS の所有者は個人（`kazufusa`）です。すべてのファイルに所有者がいるので、どの PR にも GitHub が所有者への依頼を付けます
- 所有者を複数書くと、書いた全員に依頼が付きます。割り振りはしません
- 自動でマージされる patch の PR にも、開いた時点で依頼が付きます。数分でマージされるので、所有者は何もしなくて構いません

所有者の人数と、マージに要る承認の数は、別の設定です。

| 変えたいこと | 変える場所 |
|---|---|
| 所有者を増やす、減らす | `.github/CODEOWNERS` の `*` の行 |
| マージに要る承認の数 | `.github/repo-settings/ruleset.json` と `.github/repo-settings/ruleset-owners.json` の `required_approving_review_count`。2 つの値を揃える |

所有者を 2 人書いても、承認の数が 1 のままなら、どちらか 1 人の承認で通ります。

### 通知

自動でマージされる PR の通知は、読まなくて構いません。人が見なくても、CI が通れば入るためです。
CI が落ちたときは、振り分けが `needs-review` ラベルとコメントを付けるので、人が判断する PR に変わります。

#### 届く数

GitHub の受信箱では、PR 1 本が通知 1 件にまとまります。この検証では、Dependabot の PR 1 本につき 1 件でした。

| 届く相手 | 理由 | 自動でマージされる PR での数 |
|---|---|---|
| `.github/dependabot.yml` の `assignees` に書いた人 | 担当の割り当て（`assign`） | 週に最大 17 件。セキュリティアップデートの patch が出た週は、その本数が加わる |
| CODEOWNERS の所有者 | レビューの依頼（`review_requested`） | 同じ。所有者が複数なら、全員に届く |

週に最大 17 件は、設定から出した上限です。ロックファイルだけが変わりうる依存の数（uv の直下 7、`/api` 4、npm 4、Terraform 2）で、全部に patch の更新が出た週の数です。
自動でマージの実物の例は、[PR #108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108) と [PR #109](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/109)（ruff の patch。App が承認し、merge_group の CI が通ってマージ。PR から約 3 分）です。累計の本数は、手で書くと古くなるので、`dependabot-stats` の出力で見ます。メールの通数は確かめていません。

#### 無視するための設定

通知が届いた時点では、自動でマージされる PR か、人が判断する PR かを、通知だけでは区別できません。
GitHub の受信箱は、題名やラベルで絞り込めず、除外の条件も書けないためです（GitHub の文書で確かめました）。
そこで、Dependabot の PR の通知をまとめて片づけ、人が判断する PR は一覧で確かめる形にします。

1. 受信箱（`https://github.com/notifications`）の Filters に、`repo:kazufuuu/dependabot-merge-queue-lab author:app/dependabot` を足す。Dependabot の PR の通知だけが並ぶ
2. 並んだ通知を全部選び、Done にする
3. 人が判断する PR は、下の一覧で確かめる

メールで受け取っている人は、メールの振り分けを使えます。通知のメールは、差出人が `notifications@github.com`、`List-Id` がリポジトリごとの値です。
このリポジトリの通知をまとめて別のフォルダに入れると、受信トレイには届きません。題名では、自動でマージされる PR を区別できません。

1 と 2 の絞り込みは GitHub の文書にある書き方で、実物では試していません。メールの振り分けも試していません。

#### 見落とさないための一覧

通知を片づけた人は、人が判断する PR を、次の一覧で確かめてください。どちらも実物で確かめました。

- 自分にレビューが依頼されている PR: `https://github.com/pulls/review-requested`
- このリポジトリの、人が判断する PR: PR の一覧を `is:open label:needs-review` で絞り込む

CI が落ちた patch も、題名の形は自動でマージされる PR と同じです。通知では区別できないので、一覧で確かめます。

### CI

`.github/workflows/ci.yml` は、テストを runner の上で直接動かします。docker の中では動かしません。
依存はキャッシュします（uv は setup-uv、npm は setup-node）。

各 job は、`justfile` のレシピを 1 つ呼びます。job とレシピの名前は同じです。手元でも同じレシピを使うので、手元と CI で、動かすコマンドが食い違いません。
落ちたときは、落ちた job と同じ名前のレシピ（`uv run just web` など）を手元で動かすと、再現できます。レシピは、動かすコマンドを 1 行ずつログに出すので、どのコマンドで落ちたかも分かります。
どの job も、手元と同じ `uv run just <レシピ>` で呼びます。just は開発用の依存なので、uv が `uv.lock` のバージョンを入れます。

| job | 内容 | バージョンの読み方 |
|---|---|---|
| `workspace` | workspace の lint とテスト | setup-python が `.python-version` の Python を入れる。`.github/scripts/versions.py show` が `uv.lock` から uv のバージョンを読み、setup-uv に渡す |
| `api` | API のテスト | 同上 |
| `web` | 型チェックとテスト | setup-node が `.node-version` を読む |
| `infra` | Terraform の書式、検証、テスト | `.github/scripts/versions.py show` が `infra/versions.tf` から読み、setup-terraform に渡す |
| `automation` | 振り分けとバージョンの同期のテスト、バージョンが揃っていることの確認 | テストは python3 の標準ライブラリだけで動く。just を動かすために、ほかの job と同じく setup-python と setup-uv を使う |
| `image` | API のイメージのビルド | `api/build.sh` が `.python-version` と `uv.lock` から読み、ビルドの引数で渡す |

`image` は、テストを動かしません。依存を入れてイメージをビルドするだけです。ビルドしたイメージの起動は確かめません。
runner にはコンパイラが入っていますが、slim のイメージには入っていません。テストが通っても、イメージのビルドが落ちる更新があるので、毎回確かめます。ビルドの層はキャッシュします。
Python は setup-python が入れ、uv には取ってこさせません（`UV_PYTHON_DOWNLOADS: never`）。
uv は、取ってこられる Python の一覧を自分の中に持っています。古い uv は新しい Python を知りません。uv に取ってこさせると、Python の patch の更新が、uv のバージョンのせいで落ちます。
必須のチェックは、全部の結果をまとめた `all-green` の 1 つです。テストとイメージのビルドの、どれか 1 つでも落ちると、自動マージされません。
この `all-green` は、ruleset で発行元を GitHub Actions（`integration_id` 15368）に固定しています。別の発行元（App や、人が貼る commit status）が同じ名前のチェックを立てても、必須のチェックとしては数えません。
マージキューでは、最新の main と合わせた状態で同じ CI が動きます。ブランチが古くても止まりません。

### ランタイムと Terraform 本体のバージョン

Python と Node のランタイム、Terraform 本体のバージョンは、それぞれの道具が自分で読む場所に、1 点に固定して書きます。

| バージョン | 管理場所 | 読む道具 |
|---|---|---|
| Python | `.python-version` | uv（`api/` でも、親のディレクトリのこのファイルを読む） |
| Node | `.node-version` | 手元の nodenv や fnm など。CI では setup-node |
| Terraform | `infra/versions.tf` の `required_version = "= 1.16.x"` | terraform |

手元、CI、本番のイメージは、どれもこの管理場所を読みます。Python と Node は、patch まで揃います。

- 手元: Node は、nodenv や fnm などが `.node-version` のバージョンを入れます。Python は、uv が `.python-version` のバージョンを取得して使います
- 手元のバージョンがずれていると、テストが落ちます。`tests/test_toolchain.py` が Python を、`web/src/toolchain.test.js` が Node を、管理場所と比べます
- CI: 「CI」の表のとおりです
- 本番のイメージ: `api/Dockerfile` は多段ビルドです。Node の段で `web/` のフロントをビルドし、その結果を Python の最終の段に入れます。イメージのタグとバージョンは、ビルドの引数（`PYTHON_TAG`、`NODE_TAG`、`UV_VERSION`）で受け取ります。`api/build.sh` が、管理場所と `policy.json` の種類から渡します。引数を付け忘れると、`FROM` が成り立たずに失敗します。Node は、この本番のビルドで実際に使う相手を持ちます（Dependabot に新しいバージョンを見つけさせるためだけ、ではありません）

uv は、バージョンを 1 点に固定するファイルを持ちません。ライブラリと同じ扱いです。

- 直下の `pyproject.toml` の開発用の依存に、範囲（`uv>=0.13,<0.14`）で書きます。バージョンは `uv.lock` が決めます
- CI と本番のイメージは、`uv.lock` のバージョンを使います。`.github/scripts/versions.py show` が読んで渡します
- 手元の uv は、古すぎなければ構いません。下限は `[tool.uv] required-version`（`>=0.13`）で、これより古い uv は止まります
- uv の更新は、直下の uv の設定から、ほかのライブラリと同じ形で出ます。patch はロックファイルだけが変わり、自動でマージされます（[PR #93](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/93)。0.13.5 から 0.13.7、PR が出てから 2 分 24 秒）
- uv は、何を入れるかをロックファイルで決める道具です。バージョンが少し違っても、入るものは同じです。そのため、手元まで patch を揃えることはしていません

1 点に固定できない場所が 2 つあります。どちらも試して、Dependabot の uv の更新が失敗することを確かめました。

| 試した形 | 結果 |
|---|---|
| `requires-python = "==3.13.x"` | 失敗。Dependabot は自分の Python（別の patch）を選ぶので、「Python version incompatibility」になる |
| `[tool.uv] required-version = "==0.13.x"`（`uv.toml` に書いても同じ） | 失敗。Dependabot は自分の uv を使うので、`tool_version_not_supported` になる |

そのため、`requires-python` は範囲（`>=3.13,<3.14`）で書き、`required-version` は下限（`>=0.13`）だけを書いています。
Python のバージョンの照合は、テストに持たせています。Dependabot はテストを動かさないので、更新は失敗しません。

### バージョンの更新の流れ

Python、Node、Terraform の管理場所は、Dependabot が書き換えられません。書き換えられるのは Dockerfile の `FROM` です。
そこで、`dependabot/Dockerfile` を Dependabot 用の Dockerfile として置いています。ビルドしないファイルで、`FROM` にバージョンを並べただけのものです。

イメージの種類（`slim`、`alpine` など）は、`.github/scripts/policy.json` の `image_variants` で、対象ごとに決めます。空の文字は、種類なしです。
Dependabot 用の Dockerfile を読むときは、種類が設定とちょうど合う `FROM` の行だけを受け付けます。種類が違う行、種類の無い行、種類が 2 つ付いた行は、エラーで止まり、CI が落ちます。
本番のイメージのビルドも、同じ設定から種類を取ります（`api/build.sh` が、バージョンに種類を付けたタグを `PYTHON_TAG` で渡します）。Dependabot がタグを確かめた相手と、本番がビルドで使うタグが、食い違いません。
Dependabot は、種類の付いたタグを、同じ種類のままバージョンだけ上げました（`3.13.16-slim` から `3.13.18-slim`。[PR #101](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/101)）。`slim` 以外の種類では、確かめていません。

1. Dependabot が、`dependabot/Dockerfile` のバージョンを上げる PR を出す。新しいバージョンを見つけること、cooldown、PR の作成は Dependabot の仕事
2. `version-sync` の workflow が、Dependabot 用の Dockerfile のバージョンを `.python-version` などへ写し、その PR にコミットを積む
3. CI が動く。PR は人のレビューに回る。コミットが 2 つになるので、自動マージの対象にはならない

出る PR の範囲は、`.github/dependabot.yml` の `ignore` で決めています。

| 対象 | PR が出る更新 | 出ない更新 |
|---|---|---|
| Python | patch（3.13.x の中） | minor と major。人が時期を決めて上げる |
| Node | 同じ major の中（24.x の中の minor と patch） | major。人が時期を決めて上げる |
| Terraform | patch、minor、major の全部 | なし |

Node を patch だけに絞らないのは、Node のバージョンの出し方のためです。Node は、セキュリティアップデートも含めて、いちばん新しい minor にしかバージョンを出しません。24.20.0 に 24.20.1 は出ません。patch だけに絞ると、何も届かなくなります。
ランタイムや Terraform 本体の PR が main と衝突したときは、`@dependabot recreate` とコメントします。反応が無いこともあります（[マニュアル](docs/manual.md)の「調べ方」）。バージョンを写すコミットが足されているので、`@dependabot rebase` は断られます。
Dependabot 用の Dockerfile の `FROM` の間には、行を挟んでいます。隣り合う行を別々の PR が変えると、片方が入ったあとに、もう片方が衝突するためです。

`version-sync` がするのは、決まった場所の値を決まった場所に写すことだけです（`.github/scripts/versions.py` の `sync`）。

- 計算は、鍵を持たない job で行います。PR の head を取り出し、バージョンを写します
- push は、鍵を持つ job で行います。渡されたファイルを App のトークンでコミットするだけで、PR の中身は取り出しません。積めるファイルは、管理場所の 3 つ（`.python-version`、`.node-version`、`infra/versions.tf`）に限っています
- 対象は、Dependabot が push した、`dependabot/Dockerfile` だけを変える PR です
- バージョンの記述が見つからない、2 か所ある、という場合は、何もせずに失敗します。失敗の理由と直し方を、PR にコメントで残します。PR の CI も、Dependabot 用の Dockerfile と管理場所の食い違いで落ちたままになります

Renovate は、`.python-version` や `.node-version` を直接書き換えられます。このリポジトリは Dependabot を使うと決めているので、Dependabot 用の Dockerfile と同期の仕掛けで補っています。

Dependabot 用の Dockerfile のイメージは Docker Hub のものに限ります。cooldown が Docker Hub のイメージにしか効かないためです。ほかのレジストリのイメージを書くと、CI が落ちます。

### GitHub Actions のバージョン

workflow が使う action は、GitHub の workflow のロックファイル（`.github/workflows/actions.lock`）で、コミットに固定しています。
workflow の `uses:` にはタグ（`actions/checkout@v6.0.3`）を書きます。実際に動くのは、ロックファイルに記録したコミットです。
ロックファイルは `gh actions-lock`（GitHub 公式の `gh` の拡張）が作ります。手では編集しません。

`uses:` を足したり変えたりしたときは、`uv run just lock-actions` を動かして、ロックファイルも一緒にコミットします。
ロックファイルと食い違う `uses:` を書いた workflow は、起動しません。CI の結果が付かないので、その PR はマージできません（[PR #89](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/89)、[実行 43686598573](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43686598573)。「This run likely failed because of a workflow file issue.」）。
Dependabot が action を上げる PR では、ロックファイルの書き換えも Dependabot が行います。人の手作業は要りません（[PR #69](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/69)）。

Dependabot は、action を上げる PR で、workflow のファイルとロックファイルの両方を書き換えます。
ライブラリと違い、patch の更新でも workflow のファイルが変わるので、action の更新は、すべて人が判断します。
`uses:` の書き方を変えて、実物で確かめた結果です。

| `uses:` の書き方 | Dependabot の動き | 証拠 |
|---|---|---|
| 完全なタグ（`@v10.3.2`） | patch でも minor でも、workflow のファイルとロックファイルの両方を変える | [PR #63](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/63)（patch）、[PR #64](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/64)（minor） |
| major だけのタグ（`@v6`） | major の更新だけを出す。patch と minor の更新は出ない。ロックファイルのコミットは、人が `gh actions-lock --relock` を動かすまで古いまま | [実行 43681122355](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43681122355)（`actions/cache@v6` に更新が出なかった） |

action の更新は、patch も含めて人が判断します。理由は 2 つです。ロックファイルだけが変わる PR にならないことと、workflow が鍵を扱うことです。
その代わり、action の更新は、patch、minor、major を 1 本の PR にまとめます（`.github/dependabot.yml` の `actions` のグループ）。確認は週 1 回なので、週に 1 本ほどになります。セキュリティアップデートは、待たずに別の PR で出ます。

そのため、`uses:` は完全なタグで書きます。major だけのタグで書くと、更新の取りこぼしになります。
major のタグを持たない action もあります（`astral-sh/setup-uv` に `v10` は無い）。

この機能は新しく、書式と道具は変わることがあります。拡張は v0.4.1 で確かめました。

### cooldown

`cooldown` を 7 日にしています。公開から 7 日たつまで、そのバージョンは提案されません。
ただし、効く配布元と効かない配布元があります。設定は受け付けられ、警告も出ません。

| 配布元 | cooldown | 自動マージの対象に入るか |
|---|---|---|
| PyPI | 効く | 入る（`uv.lock`） |
| npm | 効く | 入る（`package-lock.json`） |
| Terraform のレジストリ | 効く | 入る（`.terraform.lock.hcl`） |
| Docker Hub のイメージ | 効く | 入らない。Dependabot 用の Dockerfile が変わる |
| Docker Hub 以外のイメージ | 効かない | 入らない。CI が `FROM` に書くことを止める |
| GitHub Actions | 効く。日数はタグが指すコミットの日付で数える | 入らない。workflow のファイルが変わる |
| セキュリティアップデート | かからない | 入る。patch で、ロックファイルだけが変わるとき |
| Python と Node の、セキュリティアップデート | かからない。`security-release` が出す | 入らない。Dependabot 用の Dockerfile と管理場所が変わる |

cooldown は、悪意のあるバージョンが発覚するまでの時間を取るものです。防ぐものではありません。
確かめ方と実例は [docs/app-request.md](docs/app-request.md) の「cooldown の効く範囲」にあります。

### セキュリティアップデートへの追随

セキュリティアップデートと通常の更新の違いは、cooldown を置くかどうかだけです。

| 対象 | 通常の更新 | セキュリティアップデート |
|---|---|---|
| ライブラリ（PyPI、npm） | Dependabot が、7 日待って出す | Dependabot のセキュリティアップデートが、待たずに出す |
| Python と Node のランタイム | Dependabot が、7 日待って出す | `security-release` の workflow が、待たずに出す |
| uv | ライブラリと同じ | ライブラリと同じ（PyPI のパッケージなので、Dependabot のセキュリティアップデートが届く） |

ライブラリのセキュリティアップデートが待たずに自動で入るのは、次の全部を満たすときです。

- GitHub の脆弱性のデータベース（GitHub Advisory Database）に登録された修正である。Dependabot がセキュリティアップデートを出すのは、この場合だけ
- patch の更新で、ロックファイルだけが変わる
- CI が通る

minor や major になる修正、manifest が変わる修正、CI が落ちる修正は、人に依頼します。

コンテナのイメージには、Dependabot のセキュリティアップデートがありません。
そこで、`.github/workflows/security-release.yml` が 4 時間ごとに、Python と Node のセキュリティアップデートを探します。
見つけると、Dependabot 用の Dockerfile と管理場所をそのバージョンにする PR を、App が出します。判定は `.github/scripts/security_release.py` にあります。

| 対象 | 見分け方 |
|---|---|
| Node | [nodejs.org のバージョンの一覧](https://nodejs.org/dist/index.json)の、バージョンごとの `security` の値。同じ major の中で、`true` のバージョンのうち、いちばん新しいもの |
| Python | 今のバージョンに効く脆弱性を [OSV](https://osv.dev) に聞く。その修正のコミットが、新しいバージョンで初めて入ったかを、python/cpython の履歴で確かめる。同じ minor の中で、修正が入ったバージョンのうち、いちばん新しいもの |

- 見分けは、公開されている情報を読むだけの機械的な処理です
- 公式イメージが Docker Hub にまだ無いバージョンは、見送ります。次の回に確かめ直します
- 同じバージョンの PR は、2 度出しません。人が閉じた PR も、出し直しません
- Python と Node は、別々の PR にします。同じ回に両方が見つかっても、まとめません
- 探す job は鍵を持ちません。PR を出す job は鍵を持ち、main のファイルと、渡されたバージョンの数字だけを使います
- PR は App が出すので、自動マージの対象になりません。所有者のレビューが要ります

Dependabot は、7 日たつと同じバージョンを通常の更新として出します。先の PR が 7 日より長く開いたままだと、同じバージョンの PR が 2 本になります。
先に出た方を入れてください。もう片方は、変更が無くなるので、Dependabot が閉じる見込みです（閉じるところは、まだ見ていません）。

Docker Hub の公式イメージは、同じタグのまま作り直されます。Dependabot は最後に push された日で cooldown を数えるので、通常の更新は、作り直しのたびに遅れます。

Python と Node のランタイム、Terraform 本体の PR は、すべて人が判断します。
PR が出ると、`.python-version` などのバージョンを書き換えるコミットが機械で足され、CI が動き、レビュワーに依頼が付きます。人が行うのは承認だけです。

### リリースのときの記録

ベースイメージは、タグを patch まで固定しますが、ダイジェスト（`sha256:…`）では固定しません。Docker Hub の公式イメージは、同じタグのまま中身が作り直されます。本番のイメージをビルドするたびに、その時点の最新の作り直しを引きます。だから、同じコミットでも、リリースの日が違えば、入っているものが違いえます。固定しない理由は、Dependabot の側に、同じタグのダイジェストだけの更新を止める試験的な切り替え（dependabot-core の #15103）があり、有効にされると、土台の修正が知らせなしに止まるためです。固定しない今の形は、ビルドのたびに最新を引くので、その点は安全です。

ダイジェストを固定しない代わりに、リリースのたびに、使ったものを記録します。記録は、リリースごとに作り直します。言葉を 4 つ、先に説明します。

- SBOM: イメージに入っているものの一覧（Software Bill of Materials）。
- 来歴（provenance）: 何を使って、どこで、どのコミットからビルドしたかの記録。
- 証明（attestation）: イメージのダイジェストに結び付いた、GitHub が署名した記録。あとから本物だと確かめられます。
- SPDX: SBOM を書くための標準の形式の 1 つ。もう 1 つよく使われるのが CycloneDX です。この仕組みが出すのは SPDX 2.3 です（下の「SBOM の形式」）。

リリースの workflow（`.github/workflows/release.yml`）は、バージョンのタグ（`v*`）を push したときだけ動きます。api のイメージを、今の Dockerfile のまま（タグ止まり）ビルドし、ghcr に push して、次を残します。

| 残すもの | 形 | 中身 | 証明 |
|---|---|---|---|
| イメージの SBOM | `sbom.spdx.json`（SPDX） | 最終のイメージに残るもの。OS のパッケージ（`openssl` など）と Python のライブラリ。BuildKit が走査する | 署名付き（`attest-sbom`。イメージのダイジェストに結び付く） |
| フロントの本番の依存の SBOM | `web.sbom.spdx.json`（SPDX） | `web/package.json` の `dependencies`（`date-fns`、`zod`）。`web/package-lock.json` から `npm sbom --omit dev` で作る。開発用の依存は入れない | 署名は無い。同じリリースのコミットの `package-lock.json` から作り、Release に添付して結び付ける |
| 来歴 | 署名付きの証明（`attest-build-provenance`） | 使ったベースイメージ（`python`、`node`、`astral/uv`）が、ダイジェスト付きで載る | 署名付き |

載せるものと、載せないものの線は、次のとおりです。

- 載せる: リリースしたものに、コードとして入って出ていくもの。最終のイメージに残る OS のパッケージと Python のライブラリ（イメージの SBOM）。フロントの本番の依存（フロントの SBOM）。フロントのライブラリは、ビルドで出荷されるファイルに入り、`node_modules` としては残らないので、イメージの走査には出ません。だから、ロックファイルから別に作ります。
- 載せない: ビルドのときだけ使い、出荷されるものにコードが入らない道具。フロントの開発用の依存（テストや型の道具）、uv、Node のイメージそのもの。これらは、来歴（何を使ってビルドしたか）とロックファイル（GitHub の依存の一覧と Dependabot の警告）で追います。

Go の実行ファイルを足す場合は、フロントと違って、別の SBOM を作らずに済みます。Go は、組み込んだモジュールとバージョンを実行ファイルに書き込むので、走査の道具がそれを読みます。リポジトリの外の使い捨てのイメージで試しました（2026-11-18、docker 29.5.2、buildx v0.34.0、syft v1.51.0）。`golang:1.23-bookworm` の段で `github.com/google/uuid v1.6.0` を使う小さいプログラムを `CGO_ENABLED=0`、`-trimpath`、`-ldflags="-s -w"` でビルドし、実行ファイルだけを `python:3.13.16-slim` の最終の段に入れて、`--sbom=true` でビルドしました。イメージの SBOM に golang の 3 件が載りました。自分のモジュール（バージョンは UNKNOWN）、`github.com/google/uuid v1.6.0`、`stdlib go1.23.12` です。来歴には golang のベースイメージがダイジェスト付きで載りました。`-s -w` と `-trimpath` では消えません。実行ファイルを圧縮したり難読化したりすると読めなくなる見込みですが、試していません。この見本には Go の段は入れていません。Go を足すなら、`go.mod` と Go のバージョンも Dependabot の対象に入れます（要件 8）。

「この脆弱性のバージョンが、リリースしたものに入っているか」は、`uv run just sbom-find <タグ> <パッケージ名>` で調べます。Release に添付した 2 つの SBOM の両方を見ます。例を[マニュアル](docs/manual.md)に書きました。

Release の添付（SBOM）は、公開のリポジトリでは誰でも落とせます。持ち帰る先が非公開なら、リポジトリを読める人だけが落とせます。ghcr のイメージ自体は非公開のままで、`sbom-find` は Release の添付（公開）を読むので、イメージが非公開でも調べられます。

このリポジトリには、本番へ出すリリースの流れはありません。この workflow は見本で、持ち帰る先のリリースの workflow の形を示します。試しのタグ `v0.0.2` で、実物を通しました。

#### SBOM の形式

2 つの SBOM は、どちらも SPDX の JSON です。実物のファイル（`v0.0.2` の Release の添付）の `spdxVersion` は `SPDX-2.3`、`dataLicense` は `CC0-1.0` です。名前・バージョン・作る道具は、次のとおりです。

| ファイル | 形式 | 作る道具 | 件数 |
|---|---|---|---|
| `sbom.spdx.json` | SPDX 2.3 の JSON | BuildKit の走査（`creationInfo` は `syft-v1.51.0`、`buildkit-v0.34.2`、`Organization: Anchore, Inc`） | 124 |
| `web.sbom.spdx.json` | SPDX 2.3 の JSON | npm（`npm sbom`。`creationInfo` は `npm/cli-11.19.0`） | 3（`web` と `date-fns`、`zod`） |

1 件のパッケージは、次のように書かれます（イメージの SBOM の `openssl`）。受け取る側は、何の項目が来るかを、これで分かります。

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

載る項目と、空になる項目は、次のとおりです。公的な目安（CISA の SBOM 最小要素。日本では経産省の SBOM の手引が、同じ NTIA 由来の要素を指す）の項目の名前に合わせています。数字は、実物の `v0.0.2` のファイルを数えたものです。

| 項目 | イメージの SBOM（124 件） | フロントの SBOM（3 件） |
|---|---|---|
| 名前 | 載る | 載る |
| バージョン | 載る（124 件中 123 件） | 載る |
| 一意の識別子 | purl 116 件。OS のパッケージは cpe も載る | purl（`pkg:npm/...`）。cpe は無い |
| 依存関係 | 載る | 載る |
| 作成者（作った道具） | 載る（syft、BuildKit） | 載る（npm） |
| 作成の時刻 | 載る | 載る |
| ハッシュ | 空（124 件とも無し） | SHA512（`date-fns`、`zod`。root は無し） |
| ライセンス | 宣言は 90 件、確定は 5 件（ほかは NOASSERTION） | 宣言は MIT（root は NOASSERTION） |
| 供給元（supplier） | 一部（syft が deb の Maintainer を入れる。60 件。`openssl` を含む残りは NOASSERTION） | 無し |

SPDX と CycloneDX は、どちらも SBOM の標準の形式で、どちらも標準として通ります。SPDX は Linux Foundation が進め、ISO/IEC 5962 です。CycloneDX は OWASP のもので、脆弱性や VEX の扱いに強いです。この仕組みが SPDX を出すのは、BuildKit の走査（`--sbom`）が SPDX の JSON を既定で出すためです。

CycloneDX が要るときの手を、リポジトリの外の手元で 1 回試しました（syft v1.51.0、npm 11.6.2）。道具は、公開から日数のたったバージョンを使いました（syft v1.51.0 は 2026-08-10 のビルド）。

- イメージの側は 2 通りあります。
  - 出来た SPDX を変換する: `syft convert sbom.spdx.json -o cyclonedx-json=image.cdx.json`。出来た CycloneDX の `specVersion` は 1.7 でした。124 のパッケージ（`library` 123、`operating-system` 1）がそのまま移り、ファイルの 2680 件も移って、合計 2804 の component になりました。`openssl` の名前・バージョン・purl・ライセンスは残り、supplier は空のままです。
  - イメージを走査し直す: `syft <イメージ> -o cyclonedx-json`。手元の OCI レイアウトで、このコマンドが CycloneDX を出すことは確かめました。ただし、リリースしたイメージ（非公開の ghcr）を走査し直すには `read:packages` のトークンが要り、ここでは走らせていません。
  - 情報を落とさないのは、変換のほうです。変換は、署名付きの証明が結び付く相手（ビルドの時点の SPDX）と同じ中身を保ちます。走査し直すのは別の走査なので、件数や項目がずれることがあります。
- フロントの側: `npm sbom --sbom-format cyclonedx --omit dev`。出来た CycloneDX の `specVersion` は 1.5（npm 11.6.2）でした。component は 2 件（`date-fns`、`zod`。root は `metadata` に移る）で、SPDX の側と同じ依存です。
- CycloneDX の形式のバージョンは、道具で違いました（syft は 1.7、npm は 1.5）。
- リリースの workflow を CycloneDX に変えることは、この見本では試していません。作る道具の出力の指定を変えることになります。

#### かかる時間

試しのリリース `v0.0.2`（[実行 44205910873](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/44205910873)）で測りました。全体で 87 秒です。内訳は、次のとおりです。

| 段階 | 秒 |
|---|---|
| 準備（setup-python、setup-uv、setup-node） | 13 |
| ビルドと SBOM と来歴と push | 34 |
| SBOM の取り出し | 2 |
| フロントの SBOM | 2 |
| 証明の作成（来歴 8、SBOM 11） | 19 |
| 検証 | 4 |
| Release の作成と添付 | 3 |

SBOM の走査そのものは、手元のビルドの記録で 2 秒ほどで、走査の道具の取得に 7 秒ほどかかります。SBOM を付けない CI の `image` の job は 39 秒です。リリースの workflow は、タグを打ったときだけ動き、PR の CI には足していません。イメージが大きくなれば走査は延びる見込みですが、本物の大きさでは測っていません。

## 手元の始め方

使うバージョンは、次のファイルにあります。入れ方は自由です。

| 道具 | バージョンのあるファイル | このファイルを読む道具の例 |
|---|---|---|
| Python | `.python-version` | uv、pyenv、mise、asdf |
| Node | `.node-version` | nodenv、fnm。mise と asdf は設定が要る |
| uv | 決まったバージョンは無い。`pyproject.toml` の `required-version` の下限（0.13）より新しければよい | uv 自身（古すぎると止まる） |
| Terraform | `infra/versions.tf` の `required_version` | terraform 自身（バージョンが違うと止まる） |

バージョンを管理する道具を使わない場合は、ファイルに書いてあるバージョンを、次のように入れます。

- uv: 公式のインストーラで入れる（`curl -LsSf https://astral.sh/uv/install.sh | sh`）。すでに入っていれば、そのままでよい
- Python: 入れなくてよい。uv が `.python-version` のバージョンを取得する。「No interpreter found for Python ...」と出たら、手元の uv が古く、その Python をまだ知らない。`uv self update` で uv を更新する
- Node: nodejs.org から、そのバージョンを入れる

手元の Python と Node のバージョンが管理場所と違うと、テストが落ちます。道具には依りません。
`tests/test_toolchain.py` が Python を、`web/src/toolchain.test.js` が Node を、ファイルのバージョンと比べます。

`.node-version` を読む道具は、次のとおりです。それぞれの道具の文書で確かめました。実際に入れるところは、試していません。

| 道具 | `.node-version` の扱い |
|---|---|
| nodenv | そのまま読む |
| fnm | 読む。ディレクトリに入ったときに切り替えるには、シェルの設定に `fnm env --use-on-cd` を使う |
| mise | 設定が要る。`mise settings add idiomatic_version_file_enable_tools node` |
| asdf | 設定が要る。`~/.asdfrc` に `legacy_version_file = yes` と書く |

古い mise（2025.2.7）は、設定なしで `.node-version` と `.python-version` を読みました（`mise ls --current` で確かめました）。

最初に `uv sync` を動かします。作業は、`uv run just <レシピ>` で動かします。レシピは直下の `justfile` にあり、`uv run just --list` で、一覧と説明が出ます。

```sh
uv run just test          # CI と同じテストを、手元で全部（本番のイメージのビルドは除く）
uv run just workspace     # CI の job を 1 つずつ。ほかに api、web、infra、automation
uv run just image -t api  # 本番のイメージ
```

just は、ruff や pytest と同じ開発用の依存です（PyPI の `rust-just`）。`uv sync` で入り、`uv run just <レシピ>` で動きます。

### 人がバージョンを変えるとき

ふだんの更新では、人はファイルを編集しません。レビューと承認だけを行います。
minor や major を上げるなど、人が意図してバージョンを変えるときは、次の 2 つを行います。

1. 管理場所（`.python-version`、`.node-version`、`infra/versions.tf`）を書き換える
2. `uv run just align` を動かす。Dependabot 用の `dependabot/Dockerfile` が、管理場所に揃う

`uv run just align` を動かし忘れた PR は、CI の `automation` が落とします。
ライブラリの範囲や、workflow の action を変えるときのレシピは、[マニュアル](docs/manual.md)の「バージョンを変える手順」にあります。

## 設定の反映

GitHub の設定は、`.github/repo-settings/settings.json` に書いて管理します。
settings.json に書いた項目は、画面で変えても、次の反映で settings.json の値に戻ります。変えるときは settings.json を書き換えます。

| レシピ | すること |
|---|---|
| `uv run just settings-plan <owner>/<repo>` | 今の設定と settings.json の差を表示する。何も変えない。差があるか、手で登録するものが足りなければ、終了コード 2 を返す |
| `uv run just settings-apply <owner>/<repo>` | 差を反映する。settings.json に書いていないラベル、リポジトリ変数、ruleset、組織の team は消す |

中身は `.github/repo-settings/settings.py` で、Python の標準ライブラリと `gh` だけで動きます。
settings.json で管理しているものは次のとおりです。

| 項目 | settings.json の場所 |
|---|---|
| マージの方式、auto-merge の許可、マージ後のブランチの削除 | `repository` |
| Dependabot alerts、Dependabot のセキュリティアップデート、secret scanning | `security` |
| Actions の利用、workflow の権限、「GitHub Actions による PR の承認」 | `actions` |
| 組織の workflow の権限、組織の team | `organization` |
| environment と、それを使えるブランチ | `environments` |
| リポジトリ変数 | `variables` |
| ラベル | `labels` |
| ruleset | `rulesets` に、ruleset のファイルの名前を並べる |

組織の team は使わないので、`organization` の `teams` は空にしています。
environment の変数と secret は、値をファイルに置けません。settings.json には名前だけを書きます。GitHub に登録されていなければ、plan と apply が知らせます。
environment は自動では消しません。消すと、中の secret も消えるためです。

ruleset は 3 つです。

- `main`: main の保護（`.github/repo-settings/ruleset.json`）。PR、承認 1 件、必須のチェック、マージキュー
- `owners`: 所有者のレビュー（`.github/repo-settings/ruleset-owners.json`）。自動マージの App を、名前（`app`）で対象から外す。反映のときに、名前を App の ID に置き換える
- `tags`: タグの保護（`.github/repo-settings/ruleset-tags.json`）

GitHub App は `.github/repo-settings/create-app.py` で用意します。手順は [docs/github-app.md](docs/github-app.md) にあります。
App の作成をほかの部門に頼むときの依頼書は [docs/app-request.md](docs/app-request.md) です。

## 範囲の見直し

`dependabot-stats` の workflow が、週に 1 回、Dependabot の PR を数えます。
出た本数、自動でマージされた本数、人が触った本数が、更新の種類ごとに分かります。
人が承認するだけの PR が多ければ、`AUTOMERGE_DEV_MINOR` で範囲を広げます。

## 残る制約

- Python と Node のランタイム、Terraform 本体のバージョン、Actions の `uses:`、`==` で固定した依存は、patch の更新でもバージョンを書いたファイルが変わるので、人の承認が要ります
- 本番のイメージは、uv を Docker Hub のイメージ（`astral/uv`）から取ります。uv の更新の PR は PyPI のバージョンで出るので、そのバージョンのイメージが Docker Hub にまだ無いと、`image` の job が落ちます
- 手元のバージョンの照合は、テストを動かしたときに働きます。別のバージョンを入れた人は、テストが落ちて気づきます
- Dependabot は、依存ごとに最新のバージョンだけを提案します。範囲を超えるバージョンが出ている依存では、範囲の中の patch は提案されません
- uv の方針は、Dependabot のライブラリ判定に頼っています。同じ名前のパッケージが PyPI に登録されると、判定が変わることがあります
- 人が 1 人だけの組織では、ruleset を入れたあとに main を変える手段がありません。自分の PR を自分で承認できないためです。この検証では、main の変更のたびに ruleset を一時的に無効にしました
- App は CODEOWNERS の所有者になれません。所有者のレビューの規則から、App を外しています。App が通す PR をロックファイルだけに絞るのは、振り分けの判定だけです
- 自動でマージされる patch の PR でも、レビュワーに依頼の通知が届きます。CODEOWNERS の依頼は PR を開いた時点で付くので、止められません
