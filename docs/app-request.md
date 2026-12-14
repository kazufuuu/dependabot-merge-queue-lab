# GitHub App の作成の依頼書

情報システム部門の担当者に、GitHub App の作成を依頼するための文書です。
開発の文脈を知らなくても読めるように書いています。作業の手順は [github-app.md](github-app.md) にあります。

この文書の実例は、検証用の組織 `kazufuuu` のリポジトリ `dependabot-merge-queue-lab` で、2026-11-14 から 12-11（JST）に確かめたものです。
2026-12-14 から 12-15 に、自動マージの仕組みを作り替えました（README の「自動マージの workflow」）。PR 番号や実行の URL の付いた実例は、ことわりの無いかぎり、作り替える前の仕組みのものです。
作り替えたあとの仕組みでも、自動マージが実物で通りました（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)。2026-12-15）。README の「実物での確認」に経過があります。

## 依頼の要点

- GitHub App を 1 つ作り、指定したリポジトリ 1 つにだけ入れてください。App は 1 つで足ります
- 権限は、Contents と Pull requests の書き込みの 2 つだけです
- 秘密鍵は担当者が作り、リポジトリの所定の場所（environment `automerge`）に登録してください。開発者は鍵の中身を見ません
- App が行うのは 3 つだけです。条件を満たした依存の更新の承認と auto-merge の予約、バージョンを写すコミット、Python と Node のセキュリティアップデートの PR の作成です
- 鍵を使う job の 1 つは、GitHub 公式の action（`actions/create-github-app-token`）に鍵を渡してトークンを作ります。action はコミットで固定しています

## 用語

| 用語 | 意味 |
|---|---|
| Dependabot | GitHub の機能。使っているライブラリの新しいバージョンを見つけ、更新の PR を自動で出す |
| PR | pull request。変更を main に入れる前の、レビューの単位 |
| patch の更新 | バージョンの 3 つ目の数字だけが上がる更新（1.2.3 から 1.2.4）。不具合の修正が中心 |
| ロックファイル | 実際に使うバージョンを記録するファイル。人が書くのではなく、ツールが書き出す |
| CI | PR ごとに自動で動くテスト |
| マージキュー | 承認済みの PR を並べ、最新の main と合わせて CI を動かし直してから入れる、GitHub の待ち行列 |
| auto-merge | 条件が揃ったら GitHub が PR をマージする予約。このリポジトリでは、CI が通ると、GitHub が PR をマージキューに入れる |
| action | workflow から呼ぶ部品。GitHub や第三者が公開する |
| workflow | リポジトリに置いた自動処理（GitHub Actions） |
| `GITHUB_TOKEN` | workflow に自動で渡る、そのリポジトリ用の一時的な権限 |
| environment | secret の置き場所。使えるブランチを絞れる |
| cooldown | Dependabot の設定。公開から決めた日数がたつまで、そのバージョンを提案しない |
| ruleset | ブランチやタグの保護の決まり。レビューや CI を必須にする |

## 目的

依存の更新のうち、危険の小さいものを人の手を介さずに取り込みます。
対象は、patch の更新で、ロックファイルだけが変わり、CI が通ったものです。
それ以外の更新はこれまでどおり人がレビューします。

## App が要る理由

workflow の `GITHUB_TOKEN` だけでは、マージキューを使った自動マージが成り立ちません。
`GITHUB_TOKEN` で PR をマージキューに入れると、キューの CI が起動せず、PR がキューに留まったままになります。
`GITHUB_TOKEN` が起こしたイベントは、ほかの workflow を起動しない決まりだからです。

今の仕組みは、App のトークンで auto-merge を予約します。CI が通ると、GitHub が PR をマージキューに入れます。
実例は次のとおりです。作り替える前の仕組みで、キューに入れるアカウントを変えて試しました。

| キューに入れたアカウント | 結果 | 証拠 |
|---|---|---|
| `GITHUB_TOKEN` | キューの CI が起動しない。3 分待っても CI 待ちのまま | [PR #12 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12)（13:30:23 に `github-actions` が投入） |
| `GITHUB_TOKEN`、CI を別の方法で起動 | CI は成功したがキューは 16 分進まない | [実行 43600679442](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43600679442)、[PR #15 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/15) |
| 人のアカウント | キューの CI が起動し、46 秒後にマージ | [実行 43602072881](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43602072881) |
| GitHub App | キューの CI が起動し、71 秒後にマージ | [実行 43605089530](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605089530)、[PR #12](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12) |

## 退けた案

### 個人のトークン

- 権限が人に紐づきます。その人が持つほかの権限と切り離せません
- マージの記録に、その人の名前が残ります。機械の操作と人の操作を見分けられません
- 異動や退職で止まります

### workflow に承認を許す設定

GitHub には、workflow の `GITHUB_TOKEN` に PR の承認を許す設定があります。この設定は使いません。

書き込み権限のある人は誰でも、自分のブランチに workflow を足して、PR を承認させられます。また、承認できても、`GITHUB_TOKEN` でキューに入れるとキューの CI が起動しないので、マージキューは動きません。

App を入れたあと、この設定は組織とリポジトリの両方で無効にします。無効の状態で workflow から承認を試すと、拒否されます（「悪用への備え」の表を見てください）。

## 権限

App の用途は 3 つです。1 つ目は、条件を満たした PR の承認と auto-merge の予約です。2 つ目は、Dependabot が上げたバージョンを `infra/versions.tf` などの管理場所へ写すコミットです（README の「バージョンの更新の流れ」）。3 つ目は、Python と Node のセキュリティアップデートの PR の作成です（README の「セキュリティアップデートへの追随」）。

| 権限 | 水準 | 使う操作 |
|---|---|---|
| Contents | 書き込み | auto-merge を予約する（CI が通ると、GitHub がマージキューに入れ、main に入れる）。Dependabot の PR のブランチに、バージョンを写すコミットを積む。セキュリティアップデートに上げるブランチを作る |
| Pull requests | 書き込み | PR を承認する。`automerge` ラベルを付け、`needs-review` を外す。auto-merge を予約する。セキュリティアップデートに上げる PR を出す |
| Metadata | 読み取り | GitHub が自動で付ける |

この 2 つで足りることは、作り替える前の仕組みで、実物で確かめました。承認とマージは [PR #12](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12) と [PR #34](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/34)、バージョンを写すコミットは [PR #101](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/101)、PR の作成は [PR #58](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/58) で、この権限だけの App が行っています。
トークンは、job ごとに要る権限だけに絞って作ります（[github-settings.md](github-settings.md) の「鍵を使う workflow と job」）。絞ったあとも、3 つの操作が実物で通りました（2026-12-11、JST）。承認とマージは [PR #131](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/131)、バージョンを写すコミットは [PR #102](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/102)（のちに [PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134) に置き換わり、#134 にも同じ内容のコミットが足された）、PR の作成は [PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132) です。
今の `merge` の job も、この権限で承認と auto-merge の予約ができました（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)、[実行 49320450194](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49320450194)）。
Webhook は使いません。App は外部のサーバーを持たず、通知も受け取りません。

## 範囲

- 入れるのは依頼するリポジトリ 1 つだけです。install のときに「Only select repositories」で選びます
- 組織全体には入れません
- App は公開しません。ほかの組織からは install できません

## App の動き

App のトークンを使う job は 3 つです。どれも main のバージョンで動き、PR の中身を実行しません。
`dependabot-merge` の `merge` は、GitHub 公式の action（`actions/create-github-app-token`）でトークンを作ります。ほかの 2 つは、リポジトリの中の Python のスクリプトで作ります。

| workflow と job | すること |
|---|---|
| `dependabot-merge` の `merge` | 条件を満たした PR を承認し、auto-merge を予約する。CI が通ると、GitHub がマージキューに入れる |
| `version-sync` の `push` | Dependabot が Dependabot 用の Dockerfile のバージョンを上げた PR に、`.python-version` などのファイルの変更を積む |
| `security-release` の `open` | Python と Node のセキュリティアップデートに上げる PR を出す |

`merge` は、次の条件をすべて満たす PR だけを承認し、auto-merge を予約します。条件は、鍵を持たない `triage` の job が、`.github/scripts/dependabot_triage.py` で確かめます。

1. PR の作成者が Dependabot である
2. コミットが 1 つだけである
3. そのコミットの作者が Dependabot で、署名が確かめられている
4. その head を push したのが Dependabot である
5. PR の base が、リポジトリの既定のブランチである
6. 変わったファイルがロックファイルだけである
7. 更新がすべて patch である。脆弱性の修正として出る更新（セキュリティアップデート）も、同じ条件で扱う。違いは cooldown がかからないことだけ。例外として、リポジトリ変数 `AUTOMERGE_DEV_MINOR` を `true` にすると、開発用の依存の minor も対象に入る。開発用の依存は、ruff や pytest など、本番には入らないもの。既定は未設定で、このときは patch だけ。patch、minor、major は、更新の対象として名指しされた直接の依存の上がり幅で判定する。ロックファイルの中で動く間接の依存の上がり幅は、判定に使わない。壊れる更新はテストで止める

CI の結果は、承認の条件に入れていません。
App は、PR の CI が動き出した時点で承認し、auto-merge を予約します。マージの前に CI が通ることは、GitHub が ruleset の必須のチェックで確かめます。
CI が落ちた PR は、App の承認と予約が付いたまま、マージされずに残ります。
作り替える前の仕組みは、CI が通ってから承認し、マージキューに入れていました。

3 と 4 の確かめ方は次のとおりです。

- コミットの作者の欄は誰でも自由に書けます。作者の欄だけでは Dependabot と判断しません
- 署名は、GitHub の API が返すコミットの `verification.verified` で確かめます。署名が無いか、確かめられないコミットは対象にしません
- head を push したアカウントは、その head で CI を起こしたアカウント（CI の実行の `actor`）で確かめます。この workflow は、CI が動き出したときに `workflow_run` で起動し、その実行の情報を受け取ります。過去の本物のコミットを人が push し直した場合は、アカウントが人になるので対象にしません

判定は `.github/scripts/dependabot_triage.py` にあり、`.github/workflows/dependabot-merge.yml` の `triage` の job が動かします。

App がしないことは次のとおりです。

- 人が出した PR は承認しません
- ロックファイル以外が変わる PR は承認しません。`triage` の job が、この PR を対象から外します
- CI が落ちた PR はマージしません。App は CI の前に承認するので、承認は残ります。マージは GitHub が必須のチェックで止めます
- Python と Node のランタイム、Terraform 本体のバージョンを上げる PR は承認しません。patch も含めて、すべて人が判断します
- main に直接 push しません。main への変更は、すべて PR とマージキューを通ります

この動きを保証している仕組みは次のとおりです。

| 仕組み | 効き目 |
|---|---|
| 判定は main に入っているバージョンで動く（`workflow_run` の workflow は既定のブランチのものが動き、`triage` の job は main を checkout する） | PR の中身で判定を書き換えられない。判定を変えるにはコード所有者のレビューを通す必要がある |
| 鍵は environment `automerge` の secret に置く。この environment は main だけが使える | main 以外のブランチの workflow は、鍵を読めない |
| 鍵に触れるコードを限る。`version-sync` と `security-release` では、Python の標準ライブラリだけで書いたスクリプト（`.github/scripts/`）が鍵を使う。`dependabot-merge` の `merge` では、GitHub 公式の action（`actions/create-github-app-token`）が鍵を使う。action は、workflow のロックファイル（`.github/workflows/actions.lock`）でコミットに固定する | 外部のパッケージを入れないので、悪意のあるパッケージが鍵に触れることが起きない。鍵に触れるリポジトリの外のコードは、コミットで固定した GitHub 公式の action 1 つだけになる |
| ブランチ保護（ruleset）で、すべての PR にコード所有者のレビューを必須にする。自動マージの App だけを免除する | 人の操作ではコード所有者の承認なしに PR は通らない。App が通す PR をロックファイルだけに絞るのは、`dependabot-merge` の workflow の判定 |
| 必須のチェックは全部のテストをまとめた 1 つ | 一部のテストだけが通った状態では、マージできない。App が先に承認していても、CI が落ちればマージされない |
| ruleset `main` の、push で古い承認を取り消す設定（`dismiss_stale_reviews_on_push`）と、最後の push のあとの承認を求める設定（`require_last_push_approval`） | App の承認のあとに誰かが push すると、承認が消え、新しい承認が要る。Dependabot 以外の push では、workflow が予約を外し、人に回す |
| マージキューで、最新の main と合わせて CI を動かし直す | 単独では通るが合わせると壊れる変更が入らない。キューの CI で落ちた PR は、キューから外れ、マージされない。今の仕組みは、この PR に `needs-review` を付けない。作り替える前の仕組みは、人に回していた（[PR #135](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/135)。2026-12-11、仮のテストでキューの CI だけを落とした） |

鍵を使う job は PR の中身を取り出しません。実行もしません。`.github/workflows/dependabot-merge.yml` の `merge` の job で確かめられます。
この job には `actions/checkout` がありません。動くのは、トークンを作る action と、`gh` のコマンド（承認、ラベル、auto-merge の予約）だけです。
PR については、`triage` の job が出した結果（PR の番号と `auto=true`）と、イベントが運ぶ head の SHA だけを使います。

## 悪用への備え

作り替える前の仕組みで、実際に試した結果です（2026-12-14 より前）。
「App のトークンを直接使い」と書いた行は、main に一時的な workflow を置いて試しました。試したあと、この workflow は消しています。
表の最後の 4 行のうち 3 行（「1 team」と「kazufuuu/reviewers」の行）は、コード所有者を team にしていた頃の構成での結果です（表のあとの説明）。

| 試したこと | 結果 | 証拠 |
|---|---|---|
| main 以外のブランチの workflow から、鍵を読む | job が起動しない。「Branch "probe/approval-bypass" is not allowed to deploy to automerge due to environment protection rules.」 | [実行 43605292206](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605292206) の `read-key` |
| main 以外のブランチの workflow から、`GITHUB_TOKEN` で PR を承認する | 422 で拒否。「GitHub Actions is not permitted to approve pull requests.」 | 同じ実行の `approve-with-github-token` |
| Dependabot の PR のブランチに、人がコミットを積む | 対象から外れ、人に依頼が回る。「コミットが 2 個あります / Dependabot の署名の無いコミットがあります」 | [実行 43605421916](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605421916)、[PR #34 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/34) |
| 作者を Dependabot と偽り、署名の無いコミットを Dependabot の PR に push する（中身とメッセージは本物と同じ） | 対象から外れる。「Dependabot の署名の無いコミットがあります / head を push したのが Dependabot ではありません: kazufusa」 | [実行 43611062711](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611062711) |
| GitHub の API でコミットを作り、作者を Dependabot と指定する | コミットは署名なし（`verified: false`、`reason: unsigned`）になり、対象から外れる | [実行 43611181132](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611181132) |
| 本物の Dependabot のコミットを、人が push し直す | 対象から外れる。「head を push したのが Dependabot ではありません: dependabot[bot], kazufusa」 | [実行 43611286487](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611286487) |
| CI が落ちる patch の更新 | 承認されない。`needs-review` ラベルが付き、人に依頼が回る | [PR #16](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/16) |
| ロックファイル以外も変わるセキュリティアップデート | 承認されない。人に依頼が回る | [PR #10](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/10)（workflow のファイルなど、42 個のファイルが変わっていた） |
| App のトークンを直接使い、ロックファイル以外を変える PR を承認して、マージキューに入れる。直接のマージも試す（判定を通さない。鍵が漏れた場合の再現） | 当時は（team を使っていた頃の構成）、どちらも拒否。「Waiting on required approvals from 1 team.」。今の形では拒否されない | [実行 43676254642](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676254642)、[PR #54](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/54) |
| App のトークンを直接使い、CI が落ちているロックファイルだけの PR を、マージキューに入れる | 拒否。「Required status check "all-green" is failing.」 | 同じ実行、[PR #41](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/41) |
| 人が出したロックファイルだけの PR を、App の承認だけで、人がマージキューに入れる | 当時は（team を使っていた頃の構成）拒否。「Waiting on required approvals from kazufuuu/reviewers.」。今の構成では試していない | [PR #55](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/55)。App の承認は付いている |
| App のトークンを直接使い、ロックファイルとそれ以外の両方を変える PR を通す | 当時は（team を使っていた頃の構成）拒否。「Waiting on required approvals from 1 team.」。今の形では拒否されない | [実行 43675757390](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43675757390)、[PR #53](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/53)（試験用のブランチ `lab-base` で確かめた） |

コード所有者の承認待ちで拒否された 3 行（「1 team」と「kazufuuu/reviewers」）は、以前の形での結果です。当時は、コード所有者を team にし、ロックファイルとそれ以外で規則を分けていました。
今はコード所有者を個人にし、App をコード所有者のレビューの規則で免除しています（2026-12-05）。
今の形では、App のトークンを直接使うと、CI が通る PR はファイルを問わず通ります。App のトークンを直接使い、「1 team」で拒否された 2 行は、今の形では拒否されません。人がマージキューに入れる行は、今も拒否されるはずですが、試し直していません。

### 今の仕組みに当てはめた見込み

表の結果は、どれも作り替える前の仕組みで得たものです。今の仕組みで試し直してはいません。
作りから見た見込みは、次のとおりです。

| 表の行 | 今の仕組みでの見込み |
|---|---|
| 1 行目と 2 行目（鍵を読む、`GITHUB_TOKEN` で承認する） | 変わらない。environment と Actions の設定で決まり、判定の作りに依らない。main の `workflow_run` の実行からは鍵を読めた（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)） |
| 3 行目から 6 行目（人のコミット、偽の作者、API で作るコミット、人の push し直し） | 対象から外れる見込み。コミットの数、署名の確認（`verification.verified`）、CI の実行の actor のどれかで外れる。コメントの文はほぼ同じ |
| 7 行目（CI が落ちる patch） | 変わる。App は CI の結果を待たずに承認し、auto-merge を予約する。CI が落ちるとマージされない。`needs-review` は付かず、`automerge` ラベルのまま残る |
| 8 行目（ロックファイル以外も変わるセキュリティアップデート） | 対象から外れ、`needs-review` が付く見込み |
| 9 行目から 12 行目（App のトークンを直接使う） | 変わらない。ruleset で決まり、判定の作りに依らない |

### 試していない偽装

試していない偽装が 2 つあります。

1 つ目は、人が GitHub に登録した自分の鍵で署名し、作者を Dependabot と偽ったコミットです。試験に使える登録済みの鍵が無く、実物では試していません。
作り替える前の判定は、`wasSignedByGitHub` で GitHub 自身の鍵の署名に絞り、偽のコミットを弾いていました。この分岐は単体テストで確かめていました。
今の判定は、署名が有効か（`verification.verified`）だけを見ます。GitHub 自身の鍵の署名には絞っていないので、この偽装は署名の条件を通りえます。
ただし、このコミットを push するのは人なので、head を push したアカウントの条件（条件 4）で弾かれる作りです。

2 つ目は、GitHub の画面で作ったコミットです。GitHub の鍵で署名されますが、画面では作者が操作した人になり、Dependabot を名乗れません。Dependabot の PR に足すと、コミットが 2 つになるか、head を push したアカウントが人になります。

### head を push したアカウントの確かめ方

条件 4 は、検証の途中で足しました。足す前は、人が Dependabot のコミットに戻した PR #34 が自動マージされました（14:34 に kazufusa が戻し、14:36 にマージ）。入った内容は Dependabot が作ったものですが、過去の更新を人の判断で入れ直せる状態でした。足したあとは、同じ操作が弾かれました（「悪用への備え」の表の 3 行目）。

作り替える前は、head のコミットで動いた CI の実行を API で引き、その actor で、push したアカウントを確かめていました。
この見方には穴がありました。書き込み権限のある人が、自分のブランチに workflow を置いたとします。その workflow の `GITHUB_TOKEN` で、Dependabot の PR のブランチに、過去の本物の Dependabot のコミットを force push します。
`GITHUB_TOKEN` の push は workflow を起こさないので、人を actor とする CI の実行ができません。過去の実行の actor（Dependabot）だけが残り、判定を通りえました。
そこで、CI の実行を、その PR 自身のブランチのものに絞っていました。それでも、同じブランチの過去の head に戻す形は残っていました。

今は、この workflow を起こした CI の実行の actor で確かめます。この workflow は、CI が動き出したときに起動します。
同じ force push では、`GITHUB_TOKEN` の push なので、CI もこの workflow も動きません。新しい承認は付きません。
App の前の承認は、ruleset `main` の `dismiss_stale_reviews_on_push` で消えます。`main` は最後の push のあとの承認も求めるので、PR はマージされずに止まる作りです。
人が自分のアカウントで push した場合は、CI とこの workflow が動き、actor が人になるので、予約を外して人に回します。
どちらの流れも、実物では確かめていません。攻撃そのもの（人のブランチの workflow から force push する）を流すには、main へ攻撃用の workflow を置く必要があるためです。

## 鍵の扱い

基本の形は次のとおりです。

- 担当者が App を作り、秘密鍵を生成する
- 担当者がリポジトリの environment `automerge` に登録する。変数 `AUTOMERGE_APP_ID` に App ID、secret `AUTOMERGE_APP_PRIVATE_KEY` に秘密鍵
- 登録が済んだら、鍵のファイルを消す
- 開発者も、開発に使う AI エージェントも、鍵の中身を見ない。secret は登録したあとは誰も読み出せない

担当者が単独で実行できる手順とコマンドは、[github-app.md](github-app.md) の「手作業での用意」にあります。この手順の画面操作は検証用の組織では試していません。
検証用の組織では、同じ内容をスクリプト（`.github/repo-settings/create-app.py`）で行いました。スクリプトも鍵を画面とファイルに残しません。

登録にはリポジトリの管理者の権限が要ります。担当者に権限が無い場合は、environment の作成までを開発側が行い、登録のあいだだけ権限を渡す形を相談させてください。

## 運用

| 項目 | 内容 | 確かめたか |
|---|---|---|
| 鍵の作り直し | 担当者の交代のときと、漏れの疑いがあるときに行う。定期の周期は情報システム部門のほかの鍵の決まりに合わせる。この鍵には期限が無く、周期を決める技術上の根拠は無い。手順は github-app.md の「鍵の作り直し」 | 試していない |
| 一時的に止める | リポジトリの workflow `dependabot-merge` を無効にする。または secret を消す。workflow の無効化は、書き込み権限のある人ができる。予約済みの PR は、CI が通るとマージされるので、`gh pr merge <番号> --disable-auto` で予約を外す | workflow の無効化と再開は、作り替える前の workflow で行った。無効の間、workflow は起動しなかった。予約を外す操作と、secret を消す方法は試していない |
| 完全に外す | 組織の設定で App を Uninstall し、environment の変数と secret を消す | 試していない |
| 記録の追い方 | PR の画面に、App の承認、`automerge` ラベル、auto-merge の予約、キューへの投入、マージが、時刻と操作したアカウントつきで残る。判定の理由は workflow `dependabot-merge` の `triage` の job のログに残る | 試した。作り替える前の仕組みでは、「悪用への備え」の表の各 PR の経過がその例。今の仕組みでは [PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162) の経過と、[実行 49320450194](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49320450194) のログ |
| 組織の監査ログ | App の作成、install、ruleset の変更が残るはず | 見ていない。検証用の組織は Free プランで、監査ログの API は 404 を返した。画面は確かめていない |

## 鍵が漏れたときにできること

鍵の持ち主は、App の権限でできることを、このリポジトリに対してすべて行えます。承認だけではありません。

| できること | 止めるもの | 確かめたか |
|---|---|---|
| PR の承認 | App が出した PR を App 自身は承認できない。ほかの PR は、App が承認してマージキューに入れると、コード所有者のレビューなしで通る | 鍵が漏れた場合の再現は、コード所有者を個人にしてからは試していない。ふつうの自動マージは、コード所有者を個人にしたあとも通った（[PR #129](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/129)。今の仕組みでは [PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)） |
| main へのマージ | ruleset `main`。PR、承認、CI、マージキューを通す必要がある | CI が落ちた PR は、マージキューにも直接のマージにも拒否された（[実行 43676254642](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676254642)） |
| main への直接の push、main の削除 | ruleset `main`。免除する相手は登録していない | 人のアカウントで、push が拒否されることを確かめた。App では試していない |
| main 以外のブランチへの push、作成、削除 | 止めない | 試していない |
| タグの作成、更新、削除。リリースの作成 | タグの ruleset（`.github/repo-settings/ruleset-tags.json`）。管理者だけがタグを作れる | ruleset は入れた。App で拒否されることは試していない |
| workflow のファイル（`.github/workflows/`）の変更 | App に Workflows の権限が無い | 試していない |
| PR へのコメント、ラベル、レビュー依頼、クローズ | 止めない | 試していない |
| ほかのリポジトリへの操作 | install 先がこのリポジトリだけ | install 先は API で確かめた |

止めないものの影響は次のとおりです。

- main 以外のブランチに push できても、main に入れるにはレビューと CI が要ります
- Dependabot の PR のブランチに push すると、その PR は自動マージの対象から外れます（条件 4）
- 人が出した PR は、鍵の持ち主が App で承認し、App でマージキューに入れると通ります。ファイルは問いません。書き込み権限のある人と鍵の持ち主が組むと、どの変更でも人のレビューなしで入れられます。CI は通す必要があります。コード所有者を team にしていたときは、ロックファイルだけの PR に限られていました。人が出したロックファイルだけの PR を App がキューに入れられることは、コード所有者を team にしていたときに実物で確かめました（[実行 43676422072](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676422072)。キューからはマージの前に外しました）
- main 以外のブランチやタグから配布や公開をしているリポジトリでは、そのブランチとタグにも ruleset が要ります

漏れに気づいたときは App の設定画面で鍵を消します。消した鍵はその時点で使えなくなります。

## リポジトリを増やすとき

リポジトリを増やす予定はありません。App を分けるか、使い回すかは、検討していません。

## 検証で行った保護の一時解除

この検証は人が 1 人だけの組織で行いました。
ruleset は「自分の PR を自分で承認できない」ので、ruleset を入れたあとは、main を変える手段がありません。
そのため、main の変更のたびに、main にかかる ruleset を無効にし、push し、すぐ有効に戻しました。2026-11-18 までの回数は 77 回です（11-14 に 15 回、11-15 に 43 回、11-16 に 10 回、11-18 に 9 回）。11-18 の 9 回は、ダイジェストの試しと、その戻しと reset、リリースの SBOM の作業、ここまでの知見の文書への記載で、main を変えたぶんです。
11-15 の途中からは、`owners-lockfiles` と `owners-others` も同時に無効にしています。2026-12-05 からは、この 2 つに代わる `owners` を無効にしています。無効の時間はそれぞれ数秒です。
2026-12-11 からは、push をやめ、PR をマージキューで入れています（[PR #130](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/130) ほか、2026-12-11 02:19（JST）までに 7 本）。緩めるのは、ruleset `owners`、`main` の承認の数、`main` の最後の push のあとの承認の 3 つです。マージキューと必須のチェックは有効のままです。手順は [manual.md](manual.md) の「人が 1 人の組織で、人の PR を main に入れる手順」にあります。
2026-12-11 02:11（JST）ごろ、`owners` を有効に戻す API（PUT）が、数分の間 HTTP 500 を返し続けました。その間、`owners` は無効のままでした。02:16 ごろに通り、`settings-plan` で宣言と同じことを確かめました。
リリースの試しのタグ（`v*`）を打つときは、tags の ruleset は無効にしていません。リポジトリの所有者は、tags の ruleset で免除した管理者の役（RepositoryRole）なので、そのまま打てました。
組織の監査ログには ruleset の変更として残るはずです。
人が 2 人以上いる組織では、この操作は要りません。

ruleset で免除する相手は、2 つ登録しています。`owners`（コード所有者のレビュー）には自動マージの App を、`tags`（タグの保護）にはリポジトリの管理者の役を登録しています。
`main`（PR、承認、CI、マージキュー）には、登録していません。

## cooldown の効く範囲

cooldown は 7 日に設定しています。ただし、配布元によって効くものと効かないものがあります。
設定は受け付けられ、警告も出ないので、効いていないことに気づきにくい点に注意が要ります。

| 配布元 | cooldown | 確かめ方 | 実例 |
|---|---|---|---|
| Docker Hub のイメージ | 効く。日数は、タグが Docker Hub に push された時刻から数える | このリポジトリの Dependabot の実行 | cooldown の中のバージョンを避けて、1 つ前が選ばれた。terraform は 1.17.1（1.17.2 は公開 3 日後）、node は 24.22.2、python は 3.13.17。ログは「Skipping tag 1.17.2 due to cooldown period」。`node:24.24.0-slim` は、nodejs.org の公開（12-07）から 3 日を過ぎても、Docker Hub への push（12-10 02:51、JST）から 1 日たたないうちは飛ばされた |
| Docker Hub 以外のイメージ（ghcr.io など） | 効かない | このリポジトリの Dependabot の実行 | ghcr.io の uv は、公開 2 日後の 0.13.8 が選ばれた（[PR #23](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/23)）。ログは「No verified registry publication date source for ghcr.io; skipping cooldown for astral-sh/uv:0.13.8」 |
| PyPI | 効く | このリポジトリの Dependabot の実行 | humanize は 4.17.0（公開 2 日後）ではなく 4.16.0 が選ばれた。ログは「Filtered out 1 versions due to cooldown」 |
| npm | 効く | 手元で Dependabot の本体を動かした | libphonenumber-js は、公開 4 日後の 1.13.16 が提案されなかった。cooldown を 0 日にすると提案された |
| Terraform のレジストリ | 効く | 手元で Dependabot の本体を動かした | hashicorp/azurerm は、公開 1 日後の 5.14.0 が提案されなかった。cooldown を 0 日にすると提案された |
| GitHub Actions | 効く。ただし数え方が違う | 手元で Dependabot の本体を動かした | 公開 4 日後のバージョンは提案されず、1 つ前のバージョンが提案された。日数は、公開日ではなく、タグが指すコミットの日付で数えていた。古いコミットにあとからタグを付けたバージョンは、公開の直後でも cooldown を通る |
| セキュリティアップデート | かからない | 試していない | GitHub の仕様では、cooldown はセキュリティアップデートにかからない。このリポジトリで Dependabot が出したセキュリティアップデートは、どれも公開から 7 日以上たったバージョンだったので、実例にならない |
| Python と Node の、セキュリティアップデート（`security-release`） | かからない | このリポジトリの実行 | nodejs.org で 2026-12-07 に公開された Node 24.24.0 の PR が、3 日後に出た（[PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132)）。同じころに Dependabot が作り直した Node の PR（[PR #102](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/102)）は、24.24.0 ではなく 24.23.0 を選んだ。#102 を置き換えた [PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134) も、24.23.0 を選んだ。Dependabot のログには「Skipping tag 24.24.0-slim due to cooldown period」と出ていて、cooldown によるものと確かめた（[実行 48582107139](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/48582107139)） |

「手元で動かした」は、Dependabot の本体（dependabot-core）を dependabot CLI で動かした結果です。GitHub のサービス上の実行ではありません。
Docker Hub 以外で効かない理由は、Dependabot の実装にあります（dependabot-core の `docker/lib/dependabot/docker/update_checker.rb`）。イメージの公開日を取る処理が Docker Hub にしか無く、取れないときは cooldown を飛ばします。ghcr.io に限らず、Docker Hub 以外のレジストリは同じ扱いです。
cooldown を設定に書かない場合も、Dependabot の本体は 3 日の cooldown をかけます（dependabot-core の `DEFAULT_COOLDOWN_DAYS = 3`）。GitHub の文書（Dependabot options reference）にも、同じ記述があります。
2026-12-11 に、Dependabot 用の Dockerfile の設定で、cooldown を 2 日にし（[PR #137](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/137)）、次に消しました（[PR #138](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/138)）。どちらでも、`node:24.24.0-slim` は cooldown で飛ばされました。実験のあと、7 日に戻しました（[PR #139](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/139)）。

自動マージの対象になるのは、ロックファイルだけを変える更新です。配布元は PyPI、npm、Terraform のレジストリの 3 つです。
コンテナイメージと GitHub Actions の更新は、バージョンを書いたファイルが変わるので、cooldown が効くかどうかに関係なく、コード所有者のレビューを通ります。

コンテナイメージは Docker Hub のものを使う決まりにしました。
uv のイメージを、ghcr.io のものから Docker Hub の `astral/uv` に替えました。中身は同じです。すると、0.13.8 ではなく、cooldown を満たす 0.13.7 が提案されました（[PR #35](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/35)、[実行 43611591787](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611591787)。ログは「Skipping tag 0.13.8 due to cooldown period」）。Docker Hub 以外のイメージを `FROM` に書くと、CI（`.github/scripts/versions.py check`）が落ちます。
Docker Hub に無いイメージを使うときは、cooldown が効かないと承知したうえで、人のレビューで守ります。
Docker Hub には、認証なしで取得できる回数に制限があります。CI が取得で失敗するようになったら、認証を足します。

## リリースの記録と、監査への答え

本番のイメージをリリースするたびに、入っているものの一覧（SBOM）と、ビルドの来歴（provenance）を自動で作ります。この 2 つには、署名付きの証明（attestation）を付けて残します。仕組みは [README](../README.md) の「リリースのときの記録」、動かし方は [マニュアル](manual.md) の「リリースの記録と、脆弱性の調べ方」にあります。実物は、試しのタグ `v0.0.2` の Release と、その実行です。

監査で聞かれることへの答えです。答えは、確かめた範囲だけで付けています。

| 聞かれること | 答え | 証拠・但し書き |
|---|---|---|
| 1. リリースしたものの中身を、全部言えるか（OS、言語のライブラリ、ベースイメージのダイジェストまで） | 一部 | OS のパッケージと Python のライブラリは、イメージの SBOM に載る（`sbom.spdx.json`、SPDX 2.3、124 件。`openssl 3.5.7-1~deb13u3` も載る）。フロントエンドの本番の依存は、`web.sbom.spdx.json`（`date-fns`、`zod`）。ベースイメージ（`python`、`node`、`astral/uv`）のダイジェストは、来歴。足りない点: フロントエンドの開発用の依存・uv・Node のイメージは、出荷されないので、イメージの SBOM には載せない（来歴とロックファイルで追う）。supplier は NOASSERTION（「残る危険」） |
| 2. その一覧はどのイメージのものか。イメージのダイジェストに結び付いているか | 答えられる | イメージの SBOM と来歴は、署名付きの証明（`actions/attest`、`attest-build-provenance`）で、イメージのダイジェストに結び付く。フロントエンドの SBOM は、同じリリースのコミットの `package-lock.json` から作り、その Release に添付して結び付ける（署名は無い。4 の下段） |
| 3. 一覧はあとから書き換えられないか。誰が、どのコミットから、どの workflow で作ったか | 一部 | イメージの SBOM と来歴は、GitHub が署名した証明なので、書き換えを検知できる。来歴に、コミット、workflow、ビルドの情報が載る。`gh attestation verify` で確かめられ、release の job の中で毎回検証している。フロントエンドの SBOM は署名が無いので、書き換えの検知は「Release の添付であること（書き込み権限が要る）」に依る |
| 4. 人の手を介さずに、毎回作られるか。作られなかったリリースが出ていかないか | 一部 | タグを打てば、人の手を介さず SBOM と証明が作られる。順番に注意: イメージが先に ghcr に push され、そのあと SBOM の取り出し・証明・Release の作成が続く。途中が失敗すると、Release（人が見る入口）は作られないが、先に push したイメージは ghcr に残る。「SBOM の無いイメージが ghcr に残る」ことは起こりうる。push を最後にする・失敗時に消す、はこの見本では入れていない |
| 5. いつまで残るか。過去のリリースのぶんを取り出せるか | 一部（分からない点あり） | Release の添付と ghcr のイメージは、消すまで残る（既定で期限なし）。過去のリリースの SBOM は、そのタグの Release の添付から取り出せる（`sbom-find <タグ>`）。署名付きの証明の保持期間は、GitHub の仕様に依り、ここでは確かめていない |
| 6. 脆弱性が出たとき、該当のリリースを、どのくらいの手間で特定できるか | 答えられる | `uv run just sbom-find <タグ> <パッケージ名>` で、1 回で、そのリリースに該当のバージョンが入っているかが分かる。複数のリリースはタグごとに繰り返す |
| 7. 形式は標準か（SPDX か CycloneDX）。項目は公的な目安に足りているか | 一部 | 形式は SPDX 2.3（標準）。公的な目安は、CISA の SBOM 最小要素（2025 年と 2026 年のもの。要件ではなく指針）。日本では、経産省の SBOM の手引が、同じ NTIA 由来の要素を指す。この目安に照らすと、名前、バージョン、一意の ID（purl、cpe）、依存関係、作成者（ツール）、時刻は載る。足りない点は 3 つ。supplier は NOASSERTION。ハッシュは、イメージの OS のパッケージで空（フロントエンドは SHA512 あり）。ライセンスは、宣言は一部あり、確定は NOASSERTION。どれも、スキャナー（syft、npm）の出力の限界 |

CISA の SBOM の種類の考え方では、ビルドの時点で作る SBOM（Build）と、出来たものをスキャンする SBOM（Analyzed）に分かれます。ここでは、BuildKit がビルドの時点でイメージをスキャンして SBOM を作り（Build に近い）、来歴がビルドの文脈（どのコミット、どの workflow）を別に記録します。載せるものの線（出荷されるコードは SBOM、ビルドのツールは来歴とロックファイル）は、この種類の分け方と食い違いません。

## 残る危険

仕組みでは塞げないものです。受け入れるかどうかの判断を、情報システム部門とリポジトリの責任者にお願いします。

- リポジトリの管理者は、environment の使えるブランチや、ruleset を変えられます。管理者は App が無くても保護を外せる立場です。管理者を絞ることが対策です
- 鍵が漏れたときにできることは、「鍵が漏れたときにできること」の表のとおりです
- 配布元で悪意のある patch が公開され、cooldown の日数を過ぎても発覚せず、CI も通ると、自動で入ります。cooldown は発覚までの時間を取るもので、防ぐものではありません
- セキュリティアップデートの patch は、cooldown なしで自動で入ります。GitHub の脆弱性のデータベース（GitHub Advisory Database）に登録された修正が対象です。この登録は歯止めにはなりません。パッケージの管理者は自分のリポジトリからセキュリティアドバイザリを出せます。乗っ取った人も同じことができます。公開した直後の悪意のあるバージョンを「修正」として登録すると、cooldown なしで Dependabot の PR が出ます。入るための条件（CI が通る、patch で、ロックファイルだけが変わる）は残りますが、cooldown による猶予はありません。要件では、セキュリティアップデートに cooldown を置かないと決めています。この危険を受け入れたうえでの判断です
- Python と Node のセキュリティアップデートは、外部の公開情報（nodejs.org、OSV、python/cpython）で見分けます。情報が誤っていると、通常のバージョンを待たずに PR にするか、修正のバージョンを見逃します。待たずに出た PR のマージには、コード所有者のレビューが要ります。見逃したバージョンは、PR になりません。2026-12-11 の決定で、ランタイムの PR をセキュリティの修正を含むものだけにし、Dependabot に Python と Node を無視させたためです。それまでは、7 日後に Dependabot が通常の更新として出していました。今は、人が時々、公式のリリースの知らせと照らして補います（[manual.md](manual.md) の「ランタイムのセキュリティリリースの照らし合わせ」）
- 人が出した PR は、人の操作では、コード所有者の承認なしに通りません。通せるのは App だけです。`dependabot-merge` の workflow の判定が対象にするのは、ロックファイルだけを変える Dependabot の PR です。この経路が開くのは、鍵が漏れたときか、判定に誤りがあるときです。開いたときはロックファイル以外の変更も通ります
- `dependabot-merge` の workflow は、リポジトリの外の action を 2 つ使います。動かすコミットは、どれも workflow のロックファイル（`.github/workflows/actions.lock`）で固定しています。action の更新は、人がレビューします
  - `actions/create-github-app-token`（GitHub 公式）。鍵を持つ `merge` の job で、鍵を受け取ってトークンを作ります。この action に悪意のある変更が入ると、鍵が漏れえます
  - `actions/checkout`（GitHub 公式）。鍵を持たない `triage` の job で、main を取り出します
- 必須のチェック `all-green` は、発行元を GitHub Actions（integration_id 15368）に固定しています。別の発行元（App や、人が貼る commit status）が同じ名前のチェックを立てても、必須のチェックとしては数えません。ただし、書き込み権限のある人は、自分のブランチに置いた workflow から、`all-green` という名前のチェックを作れます。発行元は、同じ GitHub Actions になります。これは塞ぎきれません。書き込み権限を絞ることが対策です。この固定を入れたあと、ふつうの自動マージが今までどおりマージキューを通ることを、実物で確かめました（[PR #108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108)）
- ベースイメージのダイジェストは、固定していません。同じタグのまま中身が作り直されると、記録なしに、次のビルドでその変化が入ります。だから、SBOM と来歴は、リリースのたびに作り直します。固定しないのには、理由があります。Dependabot には、同じタグのダイジェストだけの更新を止める試験的な切り替えがあります（dependabot-core の #15103）。これが有効になると、ベースイメージの修正が知らせなしに届かなくなります。GitHub の脆弱性のデータベースは、ベースイメージの OS のパッケージ（Debian の `openssl` など）を扱いません。そこは、リリースの SBOM で調べます（「リリースの記録と、監査への答え」）
- SBOM の supplier（供給元）は NOASSERTION です。スキャナー（syft、npm）が、そこを埋められないためです。埋める仕掛けは作っていません。名前・バージョン・一意の ID・依存関係は載ります
- SBOM を作るスキャナー（`docker/buildkit-syft-scanner:stable-1`）は、動くタグで引かれます。固定していません。固定するには、ビルドのときに `--sbom=generator=<イメージ>@<ダイジェスト>` を渡します。ただし、このダイジェストは Dependabot の対象にならず、人が手で保つことになります。そのため、この見本では入れていません
- リリースのガード（タグのコミットが main に入っていることの確認）は、そのタグのコミット自身の中の workflow のコードで決まります。タグを打てる管理者が、ガードを消した `release.yml` のコミットにタグを打てば、迂回できます。これは、この節の 1 つ目の危険（管理者は保護を外せる）と同じ範囲です。タグを打てる人を絞ることが対策です

悪意のある更新が入ったと分かったときの手順は次のとおりです。

1. 止める。リポジトリの書き込み権限のある人が、workflow `dependabot-merge` を無効にする。予約済みの PR は、`gh pr merge <番号> --disable-auto` で予約を外す。組織の所有者は App を止める（Suspend）こともできる。Suspend は試していない
2. 探す。`automerge` ラベルの付いたマージ済みの PR を一覧にする。PR には、更新した依存とバージョン、承認とマージの時刻が残っている
3. 戻す。その PR を打ち消す PR を出す。人が出す PR なので、通常のレビューを通る

## 作業のあとに確かめる項目

- [ ] App の権限が、Contents と Pull requests の書き込みだけになっている
- [ ] App の Webhook が無効になっている
- [ ] install 先が依頼したリポジトリ 1 つだけになっている
- [ ] environment `automerge` の使えるブランチが main だけになっている
- [ ] environment `automerge` に、変数 `AUTOMERGE_APP_ID` と secret `AUTOMERGE_APP_PRIVATE_KEY` がある
- [ ] 組織とリポジトリの「GitHub Actions による PR の承認」が無効になっている
- [ ] 鍵のファイルが手元に残っていない
- [ ] App の管理者に、不要な人が入っていない

最初の 6 つは次のコマンドで確かめられます。

```sh
repo=<owner>/<repo>
gh api "orgs/${repo%%/*}/installations" \
  --jq '.installations[] | {app_slug, repository_selection, permissions, events}'
gh api "repos/$repo/environments/automerge/deployment-branch-policies" --jq '.branch_policies[].name'
gh api "repos/$repo/environments/automerge/variables" --jq '.variables[].name'
gh api "repos/$repo/environments/automerge/secrets" --jq '.secrets[].name'
gh api "orgs/${repo%%/*}/actions/permissions/workflow" --jq '.can_approve_pull_request_reviews'
gh api "repos/$repo/actions/permissions/workflow" --jq '.can_approve_pull_request_reviews'
```
