# マニュアル

依存の自動更新の仕組みについて、使う人と保つ人に向けたマニュアルです。
仕組みの細部と証拠は [README](../README.md) に、満たしたいことの一覧は [requirements.md](requirements.md) にあります。

実物で確かめた動きだけを、確かなこととして書いています。確かめていない手順にはそう書いてあります。

## ディレクトリの見取り図

ディレクトリの見取り図は、[README](../README.md) の「ディレクトリの見取り図」にあります。

## 仕組みのあらまし

Dependabot（GitHub の機能）が、使っているライブラリやツールの新しいバージョンを見つけ、更新の PR を出します。
その PR を、仕組みが 2 つに分けます。

ライブラリの patch の更新は、テストが通れば、人を待たずに main に入ります。それ以外は、コード所有者にレビューの依頼が付き、人が判断します。

ふだん、メンバーが行うのは、依頼された PR のレビューです。テストが落ちた PR を直すことや、Python と Node の大きい更新を行うこともあります（「テストが落ちた更新」と「Python と Node の大きい更新」の節）。

## 用語

| 用語 | 意味 |
|---|---|
| patch、minor、major | バージョンの 3 つの数字のうち、どこが上がるか。1.2.3 から 1.2.4 が patch、1.3.0 が minor、2.0.0 が major |
| ロックファイル | 実際に使うバージョンを記録するファイル（`uv.lock`、`package-lock.json`、`.terraform.lock.hcl`）。ツールが書き出す |
| CI | PR ごとに自動で動くテストと、本番のイメージのビルド。結果は `all-green` の 1 つにまとまる |
| マージキュー | 承認済みの PR を、最新の main と合わせて CI を動かし直してから入れる、GitHub の待ち行列 |
| cooldown | 公開から 7 日たつまで、そのバージョンを取り込まない決まり。セキュリティアップデートには置かない |
| Dependabot 用の Dockerfile | 新しいバージョンを PR にするためだけのファイル（`dependabot/Dockerfile`）。Terraform 本体は Dependabot が、Python と Node は `security-release` の workflow が上げる。バージョンを管理する場所ではない。中身は機械が `.python-version` などに揃える |
| GitHub App（App） | この仕組み専用の、機械のアカウントにあたるもの。条件を満たした PR を承認し、auto-merge を予約する。人のアカウントではない |
| auto-merge | 条件が揃ったら GitHub が PR をマージする予約。このリポジトリでは、CI が通ると、GitHub が PR をマージキューに入れる |
| コード所有者 | `.github/CODEOWNERS` に書いた、ファイルの責任者。このリポジトリでは、1 人（`kazufusa`）が、すべてのファイルのコード所有者になっている |
| 組織の所有者 | GitHub の organization の owner。設定の反映（`settings-apply`）や、App の作成を行う。前の行の「コード所有者」（ファイルの責任者）とは別 |
| manifest | 依存の範囲を書くファイル（`pyproject.toml`、`package.json`、`infra/versions.tf` の `required_providers`）。ロックファイルとは別 |
| head | PR のブランチの、いちばん新しいコミット |
| ruleset | ブランチやタグの保護の決まり。レビューや CI を必須にする |

## メンバー向け

### バージョンの管理場所

バージョンを確かめるときと、変えるときに見るファイルは、次のとおりです。

| 対象 | バージョンを書くファイル | 実際のバージョンが決まるファイル |
|---|---|---|
| Python のランタイム | `.python-version`（例: `3.13.16`） | `.python-version`。patch まで書く |
| Node のランタイム | `.node-version`（例: `24.20.0`） | `.node-version`。patch まで書く |
| Terraform 本体 | `infra/versions.tf` の `required_version`（例: `= 1.16.5`） | `infra/versions.tf`。patch まで書く |
| Python のライブラリ | `pyproject.toml`、`api/pyproject.toml`、`packages/*/pyproject.toml` の依存（範囲） | `uv.lock`、`api/uv.lock` |
| npm のライブラリ | `web/package.json`（範囲） | `web/package-lock.json` |
| Terraform のプロバイダ | `infra/versions.tf` の `required_providers`（範囲） | `infra/.terraform.lock.hcl` |
| GitHub Actions | `.github/workflows/*.yml` の `uses:`（完全なタグ。例: `actions/checkout@v6.0.3`） | `.github/workflows/actions.lock` |

手元、CI、本番のイメージは、どれもこの表のファイルからバージョンを読みます。

Dependabot 用の Dockerfile（`dependabot/Dockerfile`）にも、Python、Node、Terraform のバージョンが並んでいます。ただし、バージョンを管理する場所ではありません。新しいバージョンを PR にするためのファイルです。Terraform 本体は Dependabot が、Python と Node は `security-release` の workflow が上げます。中身は、機械が `.python-version`、`.node-version`、`infra/versions.tf` に揃えます。
バージョンを確かめるときも、書き換えるときも、`.python-version`、`.node-version`、`infra/versions.tf` を見てください。Dependabot 用の Dockerfile は見ません。

### 自動で起きること

| 更新 | 変わるファイル | 起きること | メンバーがすること |
|---|---|---|---|
| ライブラリの patch で、ロックファイルだけが変わる | ロックファイル（`uv.lock`、`api/uv.lock`、`web/package-lock.json`、`infra/.terraform.lock.hcl`） | PR の CI が動き出した時点で `automerge` ラベルが付く。テストが通ると main に入る（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162) では、PR から約 2 分） | 何もしない |
| ライブラリの patch で、テストが落ちた | ロックファイル | マージされず、`automerge` ラベルのまま開いて残る。ラベルもコメントも付かない | 一覧で見つけ、直すか閉じる（「テストが落ちた更新」の節） |
| ライブラリの minor、major | 範囲の中ならロックファイルだけ。範囲を超えると、`pyproject.toml`、`package.json`、`infra/versions.tf` も変わる | `needs-review` ラベルが付く | レビューする |
| Terraform 本体 | `infra/versions.tf`。Dependabot 用の Dockerfile も一緒に変わる | `needs-review` ラベルが付く。patch、minor、major の全部の PR が出る | レビューする |
| Python と Node のランタイム | `.python-version` か `.node-version`。Dependabot 用の Dockerfile も一緒に変わる | `security-release` が、セキュリティの修正を含むバージョンの PR だけを cooldown なしで出す。`needs-review` ラベルが付く | レビューする |
| GitHub Actions | `.github/workflows/*.yml` と `.github/workflows/actions.lock` | 週に 1 本にまとまって出る | レビューする |
| Dependabot のセキュリティアップデート | 通常の更新と同じファイル | cooldown なしで出る。自動で入るか、人が判断するかの分け方は、通常の更新と同じ | ライブラリの patch でテストが通れば、何もしない。ほかはレビューする |

届く量の目安は次のとおりです。

- 人が判断する PR は、依存ごとに、新しい minor や major が出た週に 1 本です。GitHub Actions は週に 1 本です
- Python と Node のランタイムは、セキュリティアップデートが出たときだけ、対象ごとに 1 本です（2026-12-11 から）
- Terraform 本体は 1 本です。新しいバージョンが出ると、同じ PR が作り直される作りですが、新しいバージョンで Dependabot が自分から作り直すところは、実物では確かめていません。`@dependabot recreate` で頼むと、Node の PR は新しいバージョンで作り直されました。main のバージョンが変わったときは、新しい PR に置き換わるか、同じ PR のまま作り直されました。目印の無いコミットが残る Terraform 本体の PR は、閉じると新しいバージョンの PR が出ました（README の「バージョンの更新の流れ」）
- 自動で入る PR は週に最大 17 本です。範囲の中の patch が出うるライブラリの数です
- 検証の初回（2026-11-15）は、溜まっていた更新がまとめて出て、1 回の実行で 13 本の PR が出ました。その日の終わりに開いていた PR は 14 本です。2 週目以降の本数は測っていません

### 人が判断する PR の探し方

人が判断するのは `needs-review` ラベルの付いた PR です。`automerge` ラベルの PR は、ふつうは放っておいて構いません。
ただし、`automerge` ラベルの PR が開いたまま残っていれば、CI かマージキューで落ちています。この PR には `needs-review` が付かないので、人が見つけて判断します。

自分に依頼された PR は、`https://github.com/pulls/review-requested` で見られます。このリポジトリの、人が判断する PR は、PR の一覧を `is:open label:needs-review` で絞り込むと見られます。
CI やマージキューで落ちた patch の PR は、`is:open label:automerge` で見られます。この絞り込みは、今の仕組みではまだ実物で確かめていません。

レビューの依頼は CODEOWNERS のコード所有者に付きます。コード所有者が複数なら、全員に付きます。

### レビューの進め方

1. PR のコメントで、人に回った理由を読む。「pytest: minor は人が見ます」「コミットが 2 個あります」などと書いてある。`automerge` ラベルのまま残った PR には、このコメントが無い
2. Dependabot が PR の本文に付ける、リリースノートと変更の一覧を読む
3. CI の結果を見る。落ちていれば、次の節へ進む
4. 問題が無ければ、Approve して、Merge when ready を押す。マージキューが最新の main と合わせて CI を動かし直してから入れる

マージキューの中の CI で落ちた PR は、キューから外れて、開いたままになります。自動マージの PR でも、`needs-review` は付きません。`automerge` ラベルのまま残ります。
キューで落ちても、PR の head のチェックは成功のまま残ります。キューの CI は、キューが作るブランチで動くためです。
作り替える前の仕組みは、この PR に `needs-review` を付けて人に回していました（[PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135)。2026-12-11、外れた記録の reason は `failed_checks`）。今の仕組みには、この処理がありません。
Dependabot が rebase すると、workflow がもう一度動き、条件を満たせば承認し直します。この動きは、今の仕組みではまだ実物で確かめていません。

入れない更新は PR を閉じます。Dependabot は、そのバージョンを通常の実行では出し直しません（Dependabot が閉じた [PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134) で確かめた）。次のバージョンが出ると、新しい PR が出ます。

### テストが落ちた更新

落ちた更新は自動では入りません。レビューの依頼を受けたコード所有者が、その PR で直します。
ライブラリの patch で落ちた PR は、`automerge` ラベルのまま開いて残ります。`is:open label:automerge` で見つけます。

1. 落ちた job を見る。コードのテスト（`workspace`、`api`、`web`、`infra`）か、本番のイメージのビルド（`image`）かが分かる
2. PR のブランチを取得し、コードかテストを直して push する
3. 人が push すると、その PR は自動マージの対象から外れる。App の承認は消え、workflow が auto-merge の予約と `automerge` ラベルを外し、`needs-review` を付ける。ほかの人の承認で入れる

バージョンの同期が失敗したときは、PR に、理由と直し方のコメントが付きます。

### バージョンを変える手順

ふだんの更新ではファイルを手で編集しません。自分でバージョンを変えるときは、ファイルを書き換えたあとに、`uv run just` でレシピを 1 つ動かします。

| 変えたいもの | 書き換えるファイル | そのあと動かすレシピ | コミットするファイル |
|---|---|---|---|
| Python、Node、Terraform のバージョン（同じ系列の中） | `.python-version`、`.node-version`、`infra/versions.tf` のどれか | `uv run just align` | 書き換えたファイルと、Dependabot 用の Dockerfile（`dependabot/Dockerfile`） |
| Python のライブラリのバージョンの範囲 | `pyproject.toml`、`api/pyproject.toml`、`packages/*/pyproject.toml` | `uv run just lock-python` | 書き換えたファイルと、`uv.lock`、`api/uv.lock` |
| npm のライブラリのバージョンの範囲 | `web/package.json` | `uv run just lock-web` | `web/package.json` と `web/package-lock.json` |
| Terraform のプロバイダのバージョンの範囲 | `infra/versions.tf` の `required_providers` | `uv run just lock-infra` | `infra/versions.tf` と `infra/.terraform.lock.hcl` |
| workflow が使う action | `.github/workflows/*.yml` の `uses:`。完全なタグ（`actions/checkout@v6.0.3`）で書く | `uv run just lock-actions` | 書き換えた workflow と、`.github/workflows/actions.lock` |

Python の minor や major、Node の major を上げる手順は、「Python と Node の大きい更新」の節にあります。

`uv run just lock-web` は、公開から 7 日たったバージョンだけを新しく選びます（npm の `min-release-age`）。
ロックファイルにあるバージョンは、7 日たっていなくても、そのまま残ります。
package.json の範囲に入るバージョンがすべて公開から 7 日未満のときは、「No versions available」で止まります。
急ぎの修正を入れるときは、`web/` で `npm install --package-lock-only --min-release-age=0` を動かします。
`uv run just lock-python` には、同じ制限がありません（README の「cooldown」の節）。

hatchling は、`api/` と `packages/*/` の `pyproject.toml` で `==` を使って固定しています。`[build-system]` の `requires` に書きます。
上げるときは、3 つのファイルを同じバージョンにそろえます。ロックファイルは変わりません。
Dependabot が hatchling の更新の PR を出すかは、まだ確かめていません。

レシピを動かし忘れた PR は、CI で止まります。

| 忘れたこと | 起きること | 直し方 |
|---|---|---|
| `.python-version`、`.node-version`、`infra/versions.tf` を書き換えたあと、`uv run just align` を動かさなかった | CI の `automation` が落ちる。`dependabot/Dockerfile` のバージョンと食い違う、と出る | `uv run just align` を動かし、`dependabot/Dockerfile` をコミットする |
| `pyproject.toml` の範囲を書き換えたあと、`uv run just lock-python` を動かさなかった | CI の `workspace` か `api` が落ちる。「The lockfile at `uv.lock` needs to be updated」と出る（手元で確かめた） | `uv run just lock-python` を動かし、`uv.lock` と `api/uv.lock` をコミットする |
| `web/package.json` の範囲を書き換えたあと、`uv run just lock-web` を動かさなかった | CI の `web` が `npm ci` で落ちる（npm の決まった動き。このリポジトリでは試していない） | `uv run just lock-web` を動かし、`web/package-lock.json` をコミットする |
| workflow の `uses:` を書き換えたあと、`uv run just lock-actions` を動かさなかった | workflow が起動しない。CI の結果が付かないので、マージできない。Actions の画面に「This run likely failed because of a workflow file issue.」と出る（[PR #89](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/89) で確かめた） | `uv run just lock-actions` を動かし、`.github/workflows/actions.lock` をコミットする |

レシピが使うツールの入れ方は、「手元の始め方」の節にあります。

### Python と Node の大きい更新

Python の minor や major（3.13 から 3.14 など）と、Node の major（24 から 25 など）は、PR が自動では出ません。人が時期を決めて、1 つの PR で書き換えます。

Python の minor や major を上げるときに書き換える場所は、次のとおりです。

| 順 | 書き換える場所 | 内容 |
|---|---|---|
| 1 | `.python-version` | 新しいバージョン（例: `3.14.9`） |
| 2 | `pyproject.toml`、`api/pyproject.toml`、`packages/*/pyproject.toml` の `requires-python` | 新しい系列の範囲（例: `>=3.14,<3.15`）。4 か所 |
| 3 | `pyproject.toml` の `[tool.ruff] target-version` | 例: `py314` |
| 4 | Dependabot 用の Dockerfile | 手では書き換えない。`uv run just align` を動かす |
| 5 | `uv.lock`、`api/uv.lock` | 手では書き換えない。`uv run just lock-python` を動かす。ロックファイルが解き直される |

書き換えたあと、`uv run just workspace` と `uv run just api` で、lint とテストを動かします。新しい Python に対応していない依存があると、`uv run just lock-python` かテストで分かります。
Python の手順は、3.13.16 から 3.14.9 へ上げて、手元で通しました。lint とテストは通りました。本番のイメージのビルドと、PR にして CI を通すところは、試していません。
Dependabot の設定（`.github/dependabot.yml` の `ignore`）は、変えなくて構いません。Python を上げたあとは、新しい系列のセキュリティアップデートの PR が、`security-release` から出ます。

Node の major を上げるときに書き換える場所は、次のとおりです。Node の手順は通して試していません。

| 順 | 書き換える場所 | 内容 |
|---|---|---|
| 1 | `.node-version` | 新しいバージョン |
| 2 | `web/package.json` の `engines.node` | 新しい系列の範囲（例: `>=25 <26`）。`web/.npmrc` の `engine-strict` があるので、範囲が違うと `npm ci` が止まる |
| 3 | Dependabot 用の Dockerfile | 手では書き換えない。`uv run just align` を動かす |
| 4 | `web/package-lock.json` | 手では書き換えない。`uv run just lock-web` を動かす |

### 手元の始め方

最初に、リポジトリの直下で `uv sync` を動かします。開発用の依存（pytest、ruff、just）が入ります。
作業は `uv run just <レシピ>` で動かします。レシピは直下の `justfile` にあり、`uv run just --list` で、一覧と説明が出ます。CI も同じレシピを呼びます。

`uv run just` が動く仕組みは、次のとおりです。

| 場面 | 起きること |
|---|---|
| `uv sync` を打つ | just は、直下の `pyproject.toml` の開発用の依存です（PyPI の `rust-just`）。ruff や pytest と同じ扱いです。`uv.lock` に書いてあるバージョンの just が、リポジトリの中の環境（`.venv`）に入ります。Python も、uv が `.python-version` のバージョンを用意します。手元に just を別に入れる必要はありません |
| `uv run just <レシピ>` を打つ | `.venv` に入った just が動きます |
| Dependabot の更新で `uv.lock` が変わった | 何もしなくて構いません。`uv run` は、`uv.lock` と `.venv` を見比べ、違っていれば入れ直してから動かします。`.venv` に古い just（1.58.0）を入れた状態で `uv run just --version` を打ち、1.59.0 に入れ直されることを確かめました |
| CI が動く | CI も、同じ `uv run --locked just <レシピ>` を呼びます。just のバージョンも、動くコマンドも、手元と同じです。CI は、毎回まっさらなマシンに Python と uv を入れるので、準備に job あたり数秒かかります。手元では、1 度入れれば残るので、この時間はかかりません |
| 自分で入れた just を使う | `just <レシピ>` でも動きます。just のバージョンは、自分で入れたものになります |

| レシピ | 行うこと |
|---|---|
| `uv run just test` | CI と同じテストを、手元で全部動かす（本番のイメージのビルドは除く）。`web` は Node、`infra` は Terraform を使うので、この 2 つを入れていないと、その job で止まる |
| `uv run just workspace`、`uv run just api`、`uv run just web`、`uv run just infra`、`uv run just automation` | CI の job を 1 つずつ動かす。レシピの名前は job と同じ |
| `uv run just image -t api` | 本番の API のイメージをビルドする |
| `uv run just versions` | 使っているバージョンを出す |
| `uv run just audit` | 依存の既知の脆弱性を調べる（`audit-python` と `audit-web`）。CI では `audit` の workflow が動かす。必須のチェックには入れていない |
| `uv run just align`、`uv run just lock-python`、`uv run just lock-web`、`uv run just lock-infra`、`uv run just lock-actions` | バージョンを書き換えたあとに動かす（「バージョンを変える手順」の節） |

CI が落ちたときは、落ちた job と同じ名前のレシピを手元で動かすと、同じコマンドが動きます。

`uv sync` で入らないツールと、バージョンのあるファイルは、次のとおりです。入れ方は自由です。

| ツール | バージョンのあるファイル | 入れ方の例 |
|---|---|---|
| uv | 決まったバージョンは無い。0.13 以上 | 公式のインストーラ、Homebrew、mise |
| Python | `.python-version` | 入れなくてよい。uv がダウンロードする |
| Node | `.node-version` | nodenv、fnm、mise、asdf。nodejs.org から入れてもよい |
| Terraform | `infra/versions.tf` の `required_version` | mise、asdf、公式の配布物 |
| Docker | 決まったバージョンは無い | `uv run just image` を動かすときだけ要る |
| `gh` と、拡張の `gh actions-lock` | 拡張は v0.4.1 | `gh extension install github/gh-actions-lock --pin v0.4.1`。`uv run just lock-actions` を動かすときだけ要る |

手元の uv が 0.13 より古いと、uv が止まって知らせます。
新しい Python が入らないとき（「No interpreter found for Python ...」）は、`uv self update` で uv を更新します。古い uv は新しい Python をまだ知らないためです。
手元の Python と Node のバージョンが、`.python-version` や `.node-version` と違うと、テストが落ちて知らせます。uv のバージョンは照合しません。

`.node-version` を読むツールは、次のとおりです。それぞれのツールの文書で確かめました。実際に入れるところは試していません。

| ツール | `.node-version` の扱い |
|---|---|
| nodenv | そのまま読む |
| fnm | 読む。ディレクトリに入ったときに切り替えるには、シェルの設定に `fnm env --use-on-cd` を使う |
| mise | 設定が要る。`mise settings add idiomatic_version_file_enable_tools node` |
| asdf | 設定が要る。`~/.asdfrc` に `legacy_version_file = yes` と書く |

古い mise（2025.2.7）は、設定なしで `.node-version` と `.python-version` を読みました。`mise ls --current` で確かめています。

### 通知の減らし方

自動でマージされる PR の通知は、読まなくて構いません。
通知だけでは自動でマージされる PR と人が判断する PR を区別できません。通知はまとめて片づけ、見る PR は一覧で確かめます。

1. GitHub の受信箱（`https://github.com/notifications`）の Filters に、`repo:<owner>/<repo> author:app/dependabot` を足す
2. 並んだ通知を全部選び、Done にする
3. 人が判断する PR は、「人が判断する PR の探し方」の一覧で確かめる

1 と 2 は GitHub の文書にある書き方で、実物では試していません。3 の一覧は確かめました。

## 仕組みを保つ人向け

### 全体の流れ

1. Dependabot が、週に 1 回、新しいバージョンを確かめて PR を出す。セキュリティアップデートは、待たずに出す。Python と Node のランタイムは、Dependabot ではなく `security-release` が、セキュリティアップデートだけを出す
2. Dependabot 用の Dockerfile を上げる PR には、`version-sync` がコミットを足す。このコミットで、`.python-version` などのバージョンを書き換える
3. workflow の `ci` が、テストとイメージのビルドを動かす
4. `ci` が動き出すと、`dependabot-merge` が動き、自動マージの条件を確かめる。満たす PR は、App が承認し、auto-merge を予約する。CI の結果は待たない。それ以外には `needs-review` ラベルと理由のコメントを付ける
5. CI が通ると、GitHub が予約済みの PR をマージキューに入れる。キューが最新の main と合わせて CI を動かし直し、通れば main に入れる。CI が落ちた PR は、マージされずに残る

### 部品と役割

| 部品 | 役割 |
|---|---|
| `.github/dependabot.yml` | 何を、いつ、どうまとめて更新するか |
| `.github/CODEOWNERS` | すべてのファイルのコード所有者。レビューの依頼先になる |
| `.github/workflows/ci.yml` | CI。テストと、本番のイメージのビルド |
| `.github/workflows/dependabot-merge.yml` | Dependabot の PR で CI が動き出したときに動く（`workflow_run`）。自動マージの条件の確認と上限の確認（`triage`）、承認と auto-merge の予約（`merge`）。App のトークンは `actions/create-github-app-token` で作る |
| `.github/scripts/dependabot_triage.py` | 自動マージの条件の判定。満たさない理由を 1 行ずつ出す |
| `.github/scripts/dependabot_limit.py` | 開いている PR が上限に近づいたら、Issue で知らせる。`dependabot-merge` の `triage` の job の最後の step が動かす |
| `.github/scripts/dependabot_pr.py` | ほかのスクリプトが使う共通の部品。Dependabot のメタデータと PR の読み取り、App のトークンの作成 |
| `.github/workflows/version-sync.yml` と `.github/scripts/version_sync.py` | Dependabot 用の Dockerfile のバージョンを、`.python-version` などへ写す |
| `.github/workflows/security-release.yml` と `.github/scripts/security_release.py` | Python と Node のセキュリティアップデートを見つけ、待たずに PR を出す。ランタイムの PR を出すのは、これだけ。Python と Node は別の PR。今の形で出た実例は [PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)（Node だけの 1 本） |
| `.github/scripts/versions.py` | `.python-version` などのバージョンと、Dependabot 用の Dockerfile を読み、揃っていることを確かめる |
| `justfile` | 人が手で打つ作業の入口。CI も同じレシピを呼ぶ |
| `.github/workflows/dependabot-stats.yml` | Dependabot の PR の本数を、週に 1 回数える |
| `.github/workflows/audit.yml` | 依存の既知の脆弱性を、PR ごとと 1 日 1 回調べる。必須のチェックには入れない |
| `.github/workflows/actions.lock` | workflow が使う action を、コミットで固定する |
| `.github/repo-settings/` | リポジトリの設定、ruleset、GitHub App を用意するスクリプト |
| GitHub App | 承認、auto-merge の予約、バージョンを写すコミット、セキュリティアップデートの PR の作成を行うアカウント |
| ruleset（`main`、`owners`、`tags`） | main とタグの保護。コード所有者のレビューで免除するのは、自動マージの App だけ |

### 変えられる点

| 変えたいこと | 変え方 |
|---|---|
| 開発用の依存の minor を自動にする | `.github/repo-settings/settings.json` の `variables` に `"AUTOMERGE_DEV_MINOR": "true"` を書く。そのあと `uv run just settings-apply <owner>/<repo>` を動かす |
| コード所有者 | `.github/CODEOWNERS` の `*` の行を書き換える |
| GitHub の設定（ラベル、権限、environment など） | `.github/repo-settings/settings.json` を書き換える。`uv run just settings-plan <owner>/<repo>` で差を確かめてから、`uv run just settings-apply <owner>/<repo>` を動かす。settings.json に書いていないラベル、リポジトリ変数、ruleset は消える |
| マージに要る承認の数 | `.github/repo-settings/ruleset.json` と `.github/repo-settings/ruleset-owners.json` の `required_approving_review_count` を、同じ値に変える。そのあと `uv run just settings-apply <owner>/<repo>` を動かす |
| cooldown | `.github/dependabot.yml` の `cooldown` の `default-days` |
| 同時に開く PR の上限 | `.github/dependabot.yml` の `open-pull-requests-limit` |
| まとめるライブラリ群 | `.github/dependabot.yml` の `groups` に、名前の並び（`patterns`）で足す。更新の種別ではまとめない |
| 更新の対象 | `.github/dependabot.yml` に設定を足す。Python や Node のようなランタイムを足すときは、2 か所に足す。Dependabot 用の Dockerfile に `FROM` を、`.github/scripts/versions.py` に読み方を足す。出す更新の範囲（patch だけ、全部のバージョンを無視する、など）は、`ignore` で決める |
| ロックファイルの種類 | `.github/scripts/dependabot_triage.py` の `LOCKFILES` に足す |
| イメージの種類（`slim` を別の種類に替える） | `.github/scripts/policy.json` の `image_variants` を書き換える。Dependabot 用の Dockerfile の `FROM` のタグも、同じ種類に書き換える。本番のイメージのビルドは、同じ設定から種類を取るので、書き換えは要らない。設定と `FROM` が食い違うと、CI の `automation` が落ちる。`slim` 以外の種類で Dependabot が PR を出すところは、確かめていない |

`uv run just settings-apply` は、`.github/repo-settings/settings.py` を呼びます。組織の所有者で、リポジトリの管理者でもある人が動かします。

### このリポジトリに固有の値

次の値はこのリポジトリと組織に合わせてあります。別のリポジトリで使うときは、書き換えます。

| 値 | 書いてある場所 |
|---|---|
| 組織名、リポジトリ名 | `.github/dependabot.yml` には無い。`uv run just settings-apply <owner>/<repo>` の引数で渡す。文書の中のリンクは `kazufuuu/dependabot-merge-queue-lab` |
| リリースの調べ方の対象（`kazufuuu/dependabot-merge-queue-lab`） | `justfile` の `sbom-find` の `repo=` |
| コード所有者（`kazufusa`） | `.github/CODEOWNERS`（`* @kazufusa`） |
| App の名前（`kazufuuu-dependabot-automerge`） | `.github/scripts/policy.json` の `app` と、`.github/repo-settings/ruleset-owners.json` の `app`。`.github/repo-settings/create-app.py` の既定は `<owner>-dependabot-automerge` |
| 担当者（`kazufusa`） | `.github/dependabot.yml` の `assignees`（6 か所） |
| ディレクトリの構成（`/api`、`/web`、`/infra`、`packages/*`） | `.github/dependabot.yml`、`justfile`、`.github/workflows/ci.yml`、`pyproject.toml` |
| 対象のツール（python、node、hashicorp/terraform） | `.github/scripts/versions.py` の `IMAGES`、`.github/scripts/security_release.py` の `NAMES`、`.github/scripts/policy.json` の `image_variants`、`dependabot/Dockerfile`、`.github/dependabot.yml` の `ignore` |
| イメージの種類（`slim`） | `.github/scripts/policy.json` の `image_variants` |
| Dependabot の実行の時刻、タイムゾーン（月曜 09:00 から 09:30、Asia/Tokyo。直下の uv は 09:10、Dependabot 用の Dockerfile は 09:30、ほかは 09:00） | `.github/dependabot.yml` の `schedule`。workflow の cron（`.github/workflows/*.yml`）は UTC で、別に書いてある |

このリポジトリを別のリポジトリへ入れる作業そのものは、要件の対象外です。この表は固有の値がどこにあるかを示すものです。

### 調べ方

最初に、`dependabot-merge` の workflow の実行ログを見ます。実行は、Dependabot の PR で CI が動き出すたびに 1 つできます。`triage` の job のログに、PR の番号と、判定と理由が出ます。
PR に人が回った理由は、その PR のコメントにも書いてあります。

次の表は検証で実際に当たった詰まり方です。

| 症状 | 原因 | 直し方 |
|---|---|---|
| patch の PR が出なくなった。エラーは無い | 更新の種別でまとめたグループの PR が開いている。Dependabot は、そのディレクトリの全部の依存を処理済みとみなす | 種別でまとめるグループを作らない。まとめるのはバージョンが連動するライブラリ群だけにする |
| patch の PR が出なくなった。エラーは無い。Dependabot のログには PR を作ったと読める行（created）が出るが、PR は無い | 開いている PR が上限に達している。created と出る理由は分かっていない | 人の判断待ちの PR を、マージするか閉じる。近づくと Issue が立つ |
| 承認済みの PR がマージキューで止まったまま | `GITHUB_TOKEN` でキューに入れた。キューの CI が起動しない | App のトークンで入れるか、auto-merge を予約する。この仕組みはそうしている |
| 公開されたばかりのバージョンが提案された | Docker Hub 以外のレジストリのイメージでは、cooldown が効かない | イメージは Docker Hub のものを使う。ほかのレジストリのイメージを `FROM` に書くと、CI が落ちる |
| Dependabot の uv の更新が失敗する | `requires-python` や `required-version` を 1 点に固定している | 範囲で書く。バージョンの固定は `.python-version` などのファイルで行う |
| action の patch と minor の更新が出ない | `uses:` を major だけのタグ（`@v6`）で書いている | 完全なタグ（`@v6.0.3`）で書く |
| App が承認したのに「レビューが必要」のまま | App 自身が最後に push した PR は、App の承認では通らない | 人が承認する。Python と Node のランタイム、Terraform 本体の PR は、この形になる |
| 手元で「No interpreter found for Python ...」と出る | 手元の uv が古く、その Python をまだ知らない | `uv self update` で uv を更新する。CI では起きない（Python は setup-python が入れる） |
| Dependabot アラートがあるのに、修正の PR が出ない。エラーも無い | 分かっていない。pytest のアラートが直下と `api/` の 2 つにあり、直下のアラートにだけ PR が出た | アラートの画面の「Create Dependabot security update」を押す。この検証では押しても PR は出なかった。出ないときは通常の更新の PR で上げる（この検証では、[PR #82](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/82) と [PR #84](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/84) で上げ、アラートは 2 件とも閉じた） |
| ランタイムや Terraform 本体の PR が main と衝突した。`@dependabot rebase` が断られる | `.python-version` などのバージョンを書き換えるコミットが足されていて、そのコミットに目印（`[dependabot skip]`）が無いと、Dependabot は「ほかの人が編集した」とみなす。目印を入れる前の PR で起きた。目印のあるコミットで `@dependabot rebase` がどうなるかは、まだ確かめていない | `@dependabot recreate` とコメントする。Dependabot が「更新しない」とコメントした PR には、`version-sync` がこの方法を 1 回だけコメントする。作り直され、バージョンを写すコミットも足し直される（Node と Terraform の PR で確かめた。同じ時に頼んだ Python の PR には、1 時間たっても反応が無かった。理由は分かっていない）。2026-12-11 00:12（JST）に 3 本へ頼んだときは、Node の PR だけが作り直された。足し直されたコミットには目印が入った。Python と Terraform の PR には反応が無かった。反応が無く、上げる先より新しいバージョンがあるときは、PR を閉じる（「新しいバージョンが出ているのに、ランタイムや Terraform 本体の PR が古いまま」の行） |
| ランタイムの PR が「Superseded by」で閉じられ、別の PR が出た | 目印のあるコミットが足された PR で、2026-12-11 に 2 回起きた。main の Node を下げたとき（#102 から #134）と、Node の新しいバージョンを無視させたとき（#134 から #140）。理由は確かめていない。main の Node を戻したときは、同じ PR のまま作り直された（#134） | 新しい PR を見る。`version-sync` が、新しい PR にもコミットを足す。今は Dependabot が Node の PR を出さない。Node の最後の PR（[PR #140](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/140)）は、2026-12-11 に人が閉じた |
| 新しいバージョンが出ているのに、ランタイムや Terraform 本体の PR が古いまま。エラーは無い。Dependabot のログには created と出る | PR に目印の無いコミットが足されている。Dependabot は新しい PR の作成を求めるが、PR は作られない。作るかどうかは GitHub のサービスの側で決まると見ている。その判定は公開されていない（Terraform 本体の [PR #103](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/103) で見た。1.17.3 が cooldown を過ぎても、1.17.1 のまま） | PR を閉じる。次の Dependabot の実行で、新しいバージョンの PR が出る。目印の無いコミットが残る PR でも、上げる先がいちばん新しいバージョンなら、閉じずにマージの判断をする。閉じると、同じバージョンの PR は出し直されない（Python の [PR #101](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/101) は、この理由で開けている。3.13.18 は、`security-release` も出し直さない）。`@dependabot recreate` は、目印の無い PR では反応が無かった（2026-12-11 の #101 と #103）。#103 を閉じると、次の実行で [PR #144](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/144)（1.17.3）が出た。閉じる前の 8 回の実行では出なかった。Dependabot の実行を起こすには、`.github/dependabot.yml` を変える（「Dependabot が PR を作り直さない」の行） |
| 閉じた PR と同じバージョンの PR が出ない。ログに「Pull request #134 already exists」と出る。#134 は閉じている | Dependabot は、閉じた PR と同じバージョンを、通常の実行では出し直さない | 同じ依存の開いている PR に `@dependabot recreate` とコメントする。[PR #140](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/140) は、頼むと 24.23.0 で作り直された（2026-12-11） |
| `automerge` ラベルの PR が開いたまま残る。PR のチェックは全部通っている | マージキューの CI で落ち、キューから外れた。今の仕組みは、ラベルもコメントも付けない。作り替える前の仕組みでは、`needs-review` と、外れた理由（reason）のコメントが付いた（[PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135) では `failed_checks`） | キューの CI の実行（ブランチ `gh-readonly-queue/main/pr-<番号>-…`）のログを見る。直せないときは、人が判断する |
| Dependabot が PR を作り直さない | Dependabot は、コメントの依頼に反応しないことがある。Dependabot の実行が起きても、開いている PR を「すでにある」（already exists）と扱い、作り直さないことがある。どちらもこちらでは直せない（[PR #78](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/78) で見た） | 人が衝突を直して入れるか、閉じて次のバージョンを待つ。Dependabot の設定の `directory` を変えると、新しい PR が出直す（Dependabot 用の Dockerfile を移したときに見た。古い PR は残るので、人が閉じる）。実行を起こすには、`.github/dependabot.yml` の設定（時刻など）を変える。1 か所の時刻を変えただけで、全部の設定の実行が起きた。1 つの設定だけを起こすことは、できなかった。注意書きだけを変えた push でも、全部の設定の実行が起きたことがある |
| Dependabot 用の Dockerfile から外した依存の PR が、開いたまま残る | Dependabot は、設定から外れた依存を確かめなくなる。その PR を閉じもしない（uv を Dependabot 用の Dockerfile から外したあとの [PR #74](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/74) で見た。人が閉じた） | 人が PR を閉じる。ブランチは閉じたあとに消す |
| main に push できない | ruleset が PR とレビューと CI を求めている | PR を出す。人が 1 人の組織では、自分の PR を承認できない。「人が 1 人の組織で、人の PR を main に入れる手順」で入れる |
| 必須のチェック `all-green` が「実行中」の表示のまま止まる。job は成功で終わっている | 分かっていない。1 回あった（[PR #138](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/138)、2026-12-11） | workflow `ci` を動かし直す（Re-run）。#138 では、動かし直すと通った |

Dependabot の実行ログは、リポジトリの Insights、Dependency graph、Dependabot から見られます。

### 止め方と戻し方

| したいこと | 方法 |
|---|---|
| 自動マージを止める | Actions の画面で、workflow `dependabot-merge` を無効にする。書き込み権限のある人ができる。PR は出続け、人が判断する形になる。ただし、予約済みの PR は、CI が通るとマージされる。`is:open label:automerge` の PR ごとに、`gh pr merge <番号> --disable-auto` で予約を外す |
| App を止める | 組織の Settings、GitHub Apps で、Suspend する。組織の所有者ができる。試していない |
| 悪い更新を探す | `automerge` ラベルの付いた、マージ済みの PR を一覧にする（`is:merged label:automerge`） |
| 悪い更新を戻す | その PR を打ち消す PR を出す。人が出す PR なので、通常のレビューを通る |

workflow の無効化と再開は、作り替える前の workflow で、実物で確かめました。予約を外す操作は試していません。

### 人が 1 人の組織で、人の PR を main に入れる手順

人が 1 人だけの組織では、自分の PR を自分で承認できません。人が 2 人以上いれば、ほかの人が承認するので、この手順は要りません。
この検証では、ruleset を一時的に緩めて、人の PR を入れました（[PR #130](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/130)、#133、#136、#137、#138、#139、#141）。
緩めるのは、ruleset `owners`、`main` の承認の数、`main` の最後の push のあとの承認の 3 つです。マージキューと必須のチェックは、有効のまま残します。
スクリプトは用意していません。ruleset の変更は、`gh api` で ruleset を読み、値を書き換えて PUT で送ります。
`rules` は配列ごと置き換わるので、変えない規則と引数も含めて送ります。規則を省くとその規則が消え、引数を省くと HTTP 422 で断られます（[github-settings.md](github-settings.md) の「ruleset」）。

1. PR を出す
2. ruleset `owners` を無効にする（`enforcement` を `disabled` にする）
3. ruleset `main` の PR の規則で、`required_approving_review_count` を 0 に、`require_last_push_approval` を false にする
4. PR に auto-merge が付いていれば、外してから付け直す。ruleset を緩めても、付いていた auto-merge は動き出さない
5. マージキューが CI を動かし直し、main に入れるのを待つ
6. ruleset `owners` を有効に戻し（`enforcement` を `active` にする）、`main` の 2 つの値を元（1 と true）に戻す
7. ruleset を GET で読み直し、有効に戻ったことを確かめる。続けて `uv run just settings-plan <owner>/<repo>` を動かし、宣言と同じだと出ることを確かめる

戻す操作が失敗することがあります。2026-12-11 02:11（JST）ごろ、`owners` を有効に戻す PUT が、数分の間 HTTP 500 を返し続けました。その間、`owners` は無効のままでした。
02:16 ごろに PUT が通り、`settings-plan` で宣言と同じことを確かめました。戻したあとは、成功の応答だけで済ませず、読み直して確かめてください。
`uv run just settings-apply <owner>/<repo>` でも、ruleset を宣言のとおりに戻せます。`settings-apply` は、ruleset をほかの操作より先に反映します。この検証では、戻すのに `settings-apply` は使っていません。

### 定期の作業

| 作業 | 時期 | 方法 |
|---|---|---|
| PR の本数の見直し | 週に 1 回 | `dependabot-stats` の実行結果を見る。人が承認するだけの PR が多ければ、自動の範囲を広げることを考える |
| 判断待ちの PR の片づけ | Issue が立ったとき | 「Dependabot の PR が上限に近づいています」の Issue に、設定ごとの本数が出る |
| App の鍵の作り直し | 組織の決まりに従う | [github-app.md](github-app.md) の「鍵の作り直し」。試していない |
| ランタイムのセキュリティリリースの照らし合わせ | Python か Node の新しいバージョンが出たとき | 「ランタイムのセキュリティリリースの照らし合わせ」の節 |
| `gh actions-lock` のバージョンの見直し | 拡張の新しいバージョンが出たとき | ロックファイルの書式は変わることがある。新しいバージョンで `uv run just lock-actions` を動かし、CI が通ることを確かめてから上げる |

### ランタイムのセキュリティリリースの照らし合わせ

Python と Node のランタイムの PR は、`security-release` の workflow だけが出します。セキュリティの修正を含むバージョンだけを PR にします。
2026-12-11 に、利用者がランタイムの PR をセキュリティの修正を含むものだけにすると決めたためです。
見分けは機械的です。Python は OSV と python/cpython のコミットを、Node は nodejs.org の `security` の値を読みます。
Python の見分けが修正を見逃すと、そのバージョンの PR は出ません。
2026-12-11 より前は、7 日後に Dependabot が同じバージョンを出したので、取りこぼしを拾えました。今は拾えません。
そこで、人が時々、公式のリリースの知らせと照らします。

1. 公式の知らせを見る。Python は python.org のリリースの知らせ（変更点の Security の項）、Node は nodejs.org のブログの Security releases
2. `.python-version` と `.node-version` より新しく、セキュリティの修正を含むバージョンがあるかを確かめる。Python は同じ minor、Node は同じ major の中だけを見る
3. あるのに PR が無ければ、`security-release` の実行のログを見る。手で動かし直してもよい（workflow_dispatch）
4. 見分けの誤りで PR が出ないときは、人が「バージョンを変える手順」でバージョンを上げる

この照らし合わせは、まだ試していません。

### リリースの記録と、脆弱性の調べ方

本番のイメージをリリースすると、入っているものの一覧（SBOM）と、ビルドの来歴（provenance）が、自動で残ります。仕組みは [README](../README.md) の「リリースのときの記録」にあります。ここでは、動かし方と調べ方を書きます。

#### リリースの手順

1. リリースするコミットが main に入っていることを確かめる。main に入っていないコミットのタグでは、release の workflow が途中で止まり、何も出ない
2. そのコミットに、バージョンのタグ（`v1.2.3` の形）を打ち、push する。`git tag v1.2.3 <コミット> && git push origin v1.2.3`
3. タグを打てるのは、tags の ruleset で許された人（リポジトリの管理者の役）だけ
4. release の workflow が動き、イメージを ghcr に push する。続けて、署名付きの証明を作り、その場で検証する
5. Release を下書きで作り、SBOM 2 つを添付してから公開する。実行の要約に、イメージのダイジェスト、使ったベースイメージのダイジェスト、パッケージ数が出る
6. immutable releases が有効なら、公開のあとに `gh release verify` で Release の attestation を確かめる。無効なら、この確認は飛ばす

Release を下書きから公開する形にしたのは、immutable releases に合わせるためです。
有効にすると、公開した Release の添付とタグは変えられません。そのため、添付は公開の前にすべて揃えます。
GitHub の文書も、下書きで作り、添付を足し、公開する順を勧めています（[Immutable releases](https://docs.github.com/en/code-security/supply-chain-security/understanding-your-software-supply-chain/immutable-releases)）。
immutable releases が無効でも、同じ手順で動く作りです。無効のときの動きは、実物では確かめていません。
この形は、試しのタグ `v0.0.3` で実物を通しました（2026-12-11、immutable releases は有効）。
下書きで作り、添付を足して公開し、`gh release verify` まで通りました。

同じタグで workflow を動かし直したときの動きは、次のとおりです。

- 下書きが残っていれば、その下書きに添付を足し直して公開します。途中で失敗したときは、そのまま動かし直せます。
- 公開済みなら、イメージを push する前に止めます。添付も ghcr のタグも変えません。
- 公開済みのリリースを直すときは、新しいバージョンのタグを打ちます。immutable releases が有効だと、Release を消しても同じタグの名前は使えません。

動かし直したときの動きは、workflow をこの形に作っただけで、実物ではまだ確かめていません。

#### 脆弱性が見つかったときの調べ方

- 「このパッケージの、このバージョンが、リリースしたものに入っているか」は、`uv run just sbom-find <タグ> <パッケージ名>` で調べます。Release に添付した 2 つの SBOM の両方を見ます。イメージの中身（OS と Python のパッケージ）と、フロントエンドの本番の依存です。
- 例: `uv run just sbom-find v0.0.2 openssl` は、イメージの SBOM から `openssl 3.5.7-1~deb13u3` を出します。`uv run just sbom-find v0.0.2 date-fns` は、フロントエンドの SBOM から `date-fns 4.1.0` を出します。
- Release の添付は、公開のリポジトリでは誰でもダウンロードできます。そのため、この調べ方は、ghcr のイメージが非公開のままでも使えます。

#### 証明（attestation）の確かめ方

- 証明は、release の job の中で、毎回その場で検証しています（`gh attestation verify`）。リリースのたびに、通ることを確かめています。
- 手元から確かめるときは、`gh attestation verify oci://ghcr.io/kazufuuu/dependabot-merge-queue-lab/api:<タグ> --owner kazufuuu` を動かします。このとき、ghcr のイメージを読むので、`read:packages` の付いたトークンと、`docker login ghcr.io` が要ります。既定の `gh` のトークンには `read:packages` が無く、`403` になります。`gh auth refresh -s read:packages` でスコープを足してから動かします。
- `sbom-find` も同じ証明の検証を試みます。トークンに `read:packages` が無いときは、検証を飛ばし、SBOM の照合だけを行います。SBOM の照合は Release の添付を読むので、トークンのスコープは要りません。

#### SBOM の渡し方

リリースのたびに SBOM を外へ渡す運用では、次の手順を目安にします。特定の相手や、特定の依頼を前提にした書き方ではありません。

- 渡すファイルは 2 つです。Release の添付の `sbom.spdx.json`（イメージの中身）と `web.sbom.spdx.json`（フロントエンドの本番の依存）です。`gh release download <タグ> -R <owner>/<repo>` で両方をダウンロードするか、Release の画面の Assets からダウンロードします。
- 渡す前に、相手に次を確かめます。
  - 形式とそのバージョン（SPDX か CycloneDX か）。この仕組みは SPDX 2.3 を出します。形式ごとの中身は、[README](../README.md) の「SBOM の形式」にあります。
  - 必須の項目。この仕組みの SBOM で空になる項目（次の項目）が、相手の受け入れの条件に当たらないか。
  - 範囲。イメージの中身まで要るか、フロントエンドの依存だけでよいか。
  - 渡し方。ファイルを添付するか、置き場所に上げるか。
  - 頻度。リリースのたびか、求めに応じてか。
  - 脆弱性の一覧も要るか。SBOM とは別に。
- この仕組みの SBOM で、空になる項目があります。供給元（supplier。OS のパッケージの一部と、フロントエンドは空）、OS のパッケージのハッシュ、確定したライセンス（licenseConcluded）です。相手の受け入れの条件に当たるかもしれないので、先に伝えます。
- CycloneDX を求められた場合は、作るツールの指定を変えることになります。変換とスキャンし直しの方法は、[README](../README.md) の「SBOM の形式」にあります。ただし、リリースの workflow を CycloneDX に変えることは、この見本では試していません。

## 情報システム部門の担当者への案内

GitHub App の作成の依頼、権限、鍵の扱い、悪用への備えは、[app-request.md](app-request.md) にまとめてあります。
作業の手順は [github-app.md](github-app.md) にあります。
リリースの記録についての、監査で聞かれることへの答えも、[app-request.md](app-request.md) にあります。
