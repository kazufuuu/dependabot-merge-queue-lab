# GitHub App の作成の依頼書

情報システム部門の担当者に、GitHub App の作成を依頼するための文書です。
開発の文脈を知らなくても読めるように書いています。作業の手順は [github-app.md](github-app.md) にあります。

この文書の実例は、検証用の組織 `kazufuuu` のリポジトリ `dependabot-merge-queue-lab` で、2026-11-14 と 11-15 に確かめたものです。

## 依頼の要点

- GitHub App を 1 つ作り、指定したリポジトリ 1 つにだけ入れてください。App は 1 つで足ります
- 権限は、Contents と Pull requests の書き込みの 2 つだけです
- 秘密鍵は担当者が作り、担当者がリポジトリの所定の場所に登録してください。開発者は鍵の中身を見ません
- App が行うのは、条件を満たした依存の更新を承認し、マージの待ち行列に入れることだけです

## 用語

| 用語 | 意味 |
|---|---|
| Dependabot | GitHub の機能。使っているライブラリの新しいバージョンを見つけ、更新の PR を自動で出す |
| PR | pull request。変更を main に入れる前の、レビューの単位 |
| patch の更新 | バージョンの 3 つ目の数字だけが上がる更新（1.2.3 から 1.2.4）。不具合の修正が中心 |
| ロックファイル | 実際に使うバージョンを記録するファイル。人が書くのではなく、道具が書き出す |
| CI | PR ごとに自動で動くテスト |
| マージキュー | 承認済みの PR を並べ、最新の main と合わせて CI を動かし直してから入れる、GitHub の待ち行列 |
| workflow | リポジトリに置いた自動処理（GitHub Actions） |
| `GITHUB_TOKEN` | workflow に自動で渡る、そのリポジトリ用の一時的な権限 |
| environment | secret の置き場所。使えるブランチを絞れる |
| cooldown | Dependabot の設定。公開から決めた日数がたつまで、そのバージョンを提案しない |
| ruleset | ブランチやタグの保護の決まり。レビューや CI を必須にする |

## 目的

依存の更新のうち、危険の小さいものを人の手を介さずに取り込みます。
対象は、patch の更新で、ロックファイルだけが変わり、CI が通ったものです。
それ以外の更新は、これまでどおり人がレビューします。

## App が要る理由

workflow の `GITHUB_TOKEN` だけでは、マージキューを使った自動マージが成り立ちません。
`GITHUB_TOKEN` で PR をマージキューに入れると、キューの CI が起動せず、PR が待ったままになります。
`GITHUB_TOKEN` が起こした出来事は、ほかの workflow を起動しない決まりだからです。

実例は次のとおりです。

| 入れた主体 | 結果 | 証拠 |
|---|---|---|
| `GITHUB_TOKEN` | キューの CI が起動しない。3 分待っても CI 待ちのまま | [PR #12 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12)（13:30:23 に `github-actions` が投入） |
| `GITHUB_TOKEN`、CI を別の方法で起動 | CI は成功したが、キューは 16 分進まない | [実行 43600679442](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43600679442)、[PR #15 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/15) |
| 人のアカウント | キューの CI が起動し、46 秒後にマージ | [実行 43602072881](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43602072881) |
| GitHub App | キューの CI が起動し、71 秒後にマージ | [実行 43605089530](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605089530)、[PR #12](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12) |

## 退けた案

### 個人のトークン

- 権限が人に紐づきます。その人が持つほかの権限と切り離せません
- マージの記録に、その人の名前が残ります。機械の操作と人の操作を見分けられません
- 異動や退職で止まります

### workflow に承認を許す設定

GitHub には、workflow の `GITHUB_TOKEN` に PR の承認を許す設定があります。この設定は使いません。

- 書き込み権限のある人は誰でも、自分のブランチに workflow を足して、PR を承認させられます
- 承認できても、上の理由でマージキューは動きません

App を入れたあと、この設定は組織とリポジトリの両方で無効にします。無効の状態で workflow から承認を試すと、拒否されます（「悪用への備え」の表を見てください）。

## 権限

App の用途は 3 つです。条件を満たした PR の承認とマージ、Dependabot が上げたバージョンを`.python-version` などのファイルへ写すコミット（README の「バージョンの更新の流れ」）、そして、Python と Node のセキュリティアップデートに上げる PR の作成です（README の「セキュリティアップデートへの追随」）。

| 権限 | 水準 | 使う操作 |
|---|---|---|
| Contents | 書き込み | PR をマージキューに入れ、main に入れる。Dependabot の PR のブランチに、バージョンを写すコミットを積む。セキュリティアップデートに上げるブランチを作る |
| Pull requests | 書き込み | PR を承認する。`automerge` ラベルを付ける。セキュリティアップデートに上げる PR を出す |
| Metadata | 読み取り | GitHub が自動で付ける |

この 2 つで足りることは、実物で確かめました。[PR #12](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/12) と [PR #34](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/34) は、この権限だけの App が承認し、マージしています。
Webhook は使いません。App は外部のサーバーを持たず、通知も受け取りません。

## 範囲

- 入れるのは、依頼するリポジトリ 1 つだけです。install のときに「Only select repositories」で選びます
- 組織全体には入れません
- App は公開しません。ほかの組織からは install できません

## App の動き

App のトークンを使う job は 3 つです。どれも main のバージョンで動き、PR の中身を実行しません。

| workflow と job | すること |
|---|---|
| `dependabot-merge` の `merge` | 条件を満たした PR を承認し、マージキューに入れる |
| `version-sync` の `push` | Dependabot が Dependabot 用の Dockerfile のバージョンを上げた PR に、`.python-version` などのファイルの変更を積む |
| `security-release` の `open` | Python と Node のセキュリティアップデートに上げる PR を出す |

`merge` は、次の条件をすべて満たす PR だけを承認し、マージキューに入れます。

1. PR の作成者が Dependabot である
2. コミットが 1 つだけである
3. そのコミットの作者が Dependabot で、GitHub 自身の鍵で署名されている
4. その head を push したのが Dependabot である
5. 変わったファイルがロックファイルだけである
6. 更新がすべて patch である。脆弱性の修正として出る更新（セキュリティアップデート）も、同じ条件で扱う。違いは、cooldown がかからないことだけ。例外として、リポジトリ変数 `AUTOMERGE_DEV_MINOR` を `true` にすると、開発用の依存（ruff、pytest など、本番には入らないもの）の minor も対象に入る。既定は未設定で、このときは patch だけ。patch、minor、major は、更新の対象として名指しされた直接の依存の上がり幅で判定する。ロックファイルの中で動く間接の依存の上がり幅は、判定に使わない。壊れる更新は、テストで止める
7. CI がすべて通っている

3 と 4 の確かめ方は次のとおりです。

- コミットの作者の欄は、誰でも自由に書けます。作者の欄だけでは Dependabot と判断しません
- 署名は、GitHub の API が返す `wasSignedByGitHub` を見ます。Dependabot のコミットは、GitHub 自身の鍵（署名者は `web-flow`）で署名されます。人が自分の鍵で署名したコミットは、署名が有効でも対象にしません
- head を push した主体は、その head で CI を起こした主体（workflow の実行の `actor`）で確かめます。過去の本物のコミットを人が別のブランチへ持ってきた場合は、主体が人になるので対象にしません

判定の実装は `.github/scripts/dependabot_merge.py` の `classify` と `normalize` です。

App がしないことは次のとおりです。

- 人が出した PR を承認しない
- ロックファイル以外が変わる PR を承認しない。振り分けの判定が、この PR を対象から外します
- CI が落ちた PR を承認しない
- Python と Node のランタイム、Terraform 本体のバージョンを上げる PR を承認しない。patch も含めて、すべて人が判断します
- main に直接 push しない。main への変更は、PR とマージキューを必ず通ります

この動きを保証している仕組みは次のとおりです。

| 仕組み | 効き目 |
|---|---|
| 判定は main に入っているバージョンで動く | PR の中身で判定を書き換えられない。判定を変えるには、所有者のレビューを通す必要がある |
| 鍵は environment `automerge` の secret に置く。この environment は main だけが使える | main 以外のブランチの workflow は、鍵を読めない |
| 鍵を持つ job で動くスクリプト（`.github/scripts/`）は、Python の標準ライブラリだけで書く。外部のパッケージを入れない | 入れたパッケージに悪意があっても、鍵に触れられる、ということが起きない。入れるものが無いため |
| ブランチ保護（ruleset）で、すべての PR に所有者のレビューを必須にする。自動マージの App だけを対象から外す | 人の操作では、所有者の承認なしに PR は通らない。App が通す PR をロックファイルだけに絞るのは、振り分けの判定 |
| 必須のチェックは、全部のテストをまとめた 1 つ | テストの一部だけが動いて通る、ということが起きない |
| マージキューで、最新の main と合わせて CI を動かし直す | 単独では通るが、合わせると壊れる変更が入らない |

鍵を使う job は、PR の中身を取り出しません。実行もしません。次の 2 か所で確かめられます。

- `.github/workflows/dependabot-merge.yml` の `merge` job。`actions/checkout` の `ref` が既定のブランチ（main）で、動かすのは main の `.github/scripts/dependabot_merge.py` だけ
- `.github/scripts/dependabot_merge.py`。PR については GitHub の API を呼ぶだけで、PR のブランチを取得する処理も、PR のファイルを実行する処理も無い

## 悪用への備え

実際に試した結果です。
「App のトークンを直接使い」と書いた行は、main に一時的な workflow を置いて試しました。試験のあと、この workflow は消しています。

| 試したこと | 結果 | 証拠 |
|---|---|---|
| main 以外のブランチの workflow から、鍵を読む | job が起動しない。「Branch "probe/approval-bypass" is not allowed to deploy to automerge due to environment protection rules.」 | [実行 43605292206](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605292206) の `read-key` |
| main 以外のブランチの workflow から、`GITHUB_TOKEN` で PR を承認する | 422 で拒否。「GitHub Actions is not permitted to approve pull requests.」 | 同じ実行の `approve-with-github-token` |
| Dependabot の PR のブランチに、人がコミットを積む | 対象から外れ、人に依頼が回る。「コミットが 2 個あります / Dependabot の署名の無いコミットがあります」 | [実行 43605421916](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43605421916)、[PR #34 の経過](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/34) |
| 作者を Dependabot と偽り、署名の無いコミットを Dependabot の PR に push する（中身とメッセージは本物と同じ） | 対象から外れる。「Dependabot の署名の無いコミットがあります / head を push したのが Dependabot ではありません: kazufusa」 | [実行 43611062711](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611062711) |
| GitHub の API でコミットを作り、作者を Dependabot と指定する | コミットは署名なし（`verified: false`、`reason: unsigned`）になり、対象から外れる | [実行 43611181132](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611181132) |
| 本物の Dependabot のコミットを、人が push し直す | 対象から外れる。「head を push したのが Dependabot ではありません: dependabot[bot], kazufusa」 | [実行 43611286487](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611286487) |
| CI が落ちる patch の更新 | 承認されない。`needs-review` ラベルが付き、人に依頼が回る | [PR #16](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/16) |
| ロックファイル以外も変わるセキュリティアップデート | 承認されない。人に依頼が回る | [PR #10](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/10)（workflow のファイルなど、41 個のファイルが変わっていた） |
| App のトークンを直接使い、ロックファイル以外を変える PR を承認して、マージキューに入れる。直接のマージも試す（判定を通さない。鍵が漏れた場合の再現） | どちらも拒否。「Waiting on required approvals from 1 team.」 | [実行 43676254642](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676254642)、[PR #54](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/54) |
| App のトークンを直接使い、CI が落ちているロックファイルだけの PR を、マージキューに入れる | 拒否。「Required status check "all-green" is failing.」 | 同じ実行、[PR #41](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/41) |
| 人が出したロックファイルだけの PR を、App の承認だけで、人がマージキューに入れる | 拒否。「Waiting on required approvals from kazufuuu/reviewers.」 | [PR #55](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/55)。App の承認は付いている |
| App のトークンを直接使い、ロックファイルとそれ以外の両方を変える PR を通す | 拒否。「Waiting on required approvals from 1 team.」 | [実行 43675757390](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43675757390)、[PR #53](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/53)（試験用のブランチ `lab-base` で確かめた） |

所有者の承認待ちで拒否された 3 行（「1 team」と「kazufuuu/reviewers」）は、所有者を team にし、ロックファイルとそれ以外で規則を分けていたときの結果です。
今は所有者を個人にし、App を所有者のレビューの規則から外しています（2026-12-05）。
今の形では、App のトークンを直接使うと、CI が通る PR はファイルを問わず通ります。App のトークンを直接使い、「1 team」で拒否された 2 行は、今の形では拒否されません。人がマージキューに入れる行は、今も拒否されるはずですが、試し直していません。

試していない偽装が 2 つあります。

- 人が、GitHub に登録した自分の鍵で署名し、作者を Dependabot と偽ったコミット。試験に使える登録済みの鍵が無く、実物では試していません。判定は `wasSignedByGitHub` が偽のコミットを弾きます。この分岐は `.github/scripts/test_dependabot_merge.py` の `SignatureTest` で確かめています。head を push した主体の条件でも弾かれます
- GitHub の画面で作ったコミット（GitHub の鍵で署名される）。画面では作者が操作した人になり、Dependabot を名乗れません。Dependabot の PR に積むと、コミットが 2 つになるか、head を push した主体が人になります

条件 4 は、この検証の途中で足しました。足す前は、人が Dependabot のコミットに戻した PR #34 が自動マージされました（14:34 に kazufusa が戻し、14:36 にマージ）。入った内容は Dependabot が作ったものですが、過去の更新を人の判断で入れ直せる状態でした。足したあとは、同じ操作が弾かれます（上の表の 3 行目）。

条件 4 の確かめ方を、さらに絞り込みました。前は、head のコミットで動いた CI の実行の主体だけを見ていました。この見方には、穴がありました。書き込み権限のある人が、自分のブランチに置いた workflow の `GITHUB_TOKEN` で、Dependabot の PR のブランチに、過去の本物の Dependabot のコミットを force push したとします。`GITHUB_TOKEN` の push は workflow を起こさないので、人を主体とする新しい実行ができません。その SHA には、元の PR で Dependabot が起こした成功の実行だけが残り、前の見方では通ってしまいます。入る中身は本物の Dependabot の patch ですが、人が閉じた更新を、人の判断で入れ直せます。

直して、CI の実行を、その PR 自身のブランチのものだけに絞りました（`head_branch` と `head_repository` で選ぶ）。実物で確かめた前後の違いは、次のとおりです。本物の Dependabot のコミット（開いている [PR #80](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/80) の head）で見ました。

- 前（ブランチで絞らない）: その SHA の実行の主体は `["dependabot[bot]"]`。どの PR のブランチに据えても通る。
- 後、その SHA 自身のブランチに絞る: `["dependabot[bot]"]`。本物の PR は、今までどおり通る（実物の自動マージ [PR #108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108)、[PR #109](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/109) で確かめた）。
- 後、別のブランチに絞る: `[]`。別の PR のブランチに据えられた SHA は、主体を確かめられず、人に回る。

この絞り込みで塞がる形と、残る形は、次のとおりです。

- 塞がる: 別のブランチ（別の PR）にあった過去の Dependabot のコミットを、この PR のブランチに据える形。その SHA には、このブランチでの CI の実行が無いので、主体を確かめられず、人に回ります。
- 残る: 同じブランチの過去の head（Dependabot が前に push し、CI が通ったコミット）に、人が戻す形。その SHA には、このブランチで Dependabot が起こした実行が残るので、判定を通りえます。入りうるのは、Dependabot が同じブランチに前に push した、CI の通ったコミットに限られます。人が書いた変更は入りません。依存ごとの PR のブランチ名にはバージョンが入るので、同じブランチの過去の head は、同じ更新を古い main の上に作ったものです。中身は Dependabot が作った同じ patch で、マージキューが最新の main と合わせて CI を動かし直します。まとめた PR（vitest の群）だけは、ブランチ名にバージョンが入らないので、過去の head が別のバージョンの組になりえます。残る形の害は小さいと判断し、さらに仕組みで塞ぐことはしていません。

攻撃そのもの（人のブランチの workflow から force push する）は、再現のために main へ攻撃用の workflow を置く必要があり、置きたくないので、実物では流していません。判定の分かれ目（CI の実行の絞り込み）を、実物のデータで前後に当てて確かめました。

## 鍵の扱い

基本の形は次のとおりです。

- 担当者が App を作り、秘密鍵を生成する
- 担当者が、リポジトリの environment `automerge` に登録する。変数 `AUTOMERGE_APP_ID` に App ID、secret `AUTOMERGE_APP_PRIVATE_KEY` に秘密鍵
- 登録が済んだら、鍵のファイルを消す
- 開発者も、開発に使う AI エージェントも、鍵の中身を見ない。secret は、登録したあとは誰も読み出せない

担当者が単独で実行できる手順とコマンドは、[github-app.md](github-app.md) の「手作業での用意」にあります。この手順の画面操作は、検証用の組織では試していません。
検証用の組織では、同じ内容をスクリプト（`.github/repo-settings/create-app.py`）で行いました。スクリプトも、鍵を画面とファイルに残しません。

登録には、リポジトリの管理者の権限が要ります。担当者に権限が無い場合は、environment の作成までを開発側が行い、登録のあいだだけ権限を渡す形を相談させてください。

## 運用

| 項目 | 内容 | 確かめたか |
|---|---|---|
| 鍵の作り直し | 担当者の交代のときと、漏れの疑いがあるときに行う。定期の周期は、情報システム部門のほかの鍵の決まりに合わせる。この鍵には期限が無く、周期を決める技術上の根拠は無い。手順は github-app.md の「鍵の作り直し」 | 試していない |
| 一時的に止める | リポジトリの workflow `dependabot-merge` を無効にする。または secret を消す。workflow の無効化は、書き込み権限のある人ができる | workflow の無効化と再開は行った。無効の間、振り分けは起動しなかった。secret を消す方法は試していない |
| 完全に外す | 組織の設定で App を Uninstall し、environment の変数と secret を消す | 試していない |
| 記録の追い方 | PR の画面に、App の承認、`automerge` ラベル、キューへの投入、マージが、時刻と主体つきで残る。判定の理由は workflow `dependabot-merge` の実行ログに残る | 試した。上の各 PR の経過がその例 |
| 組織の監査ログ | App の作成、install、ruleset の変更が残るはず | 見ていない。検証用の組織は Free プランで、監査ログの API は 404 を返した。画面は確かめていない |

## 鍵が漏れたときにできること

鍵の持ち主は、App の権限でできることを、このリポジトリに対してすべて行えます。承認だけではありません。

| できること | 止めるもの | 確かめたか |
|---|---|---|
| PR の承認 | App が出した PR を App 自身は承認できない。ほかの PR は、App が承認してマージキューに入れると、所有者のレビューなしで通る | 所有者を個人にしてからは試していない |
| main へのマージ | ruleset `main`。PR、承認、CI、マージキューを通す必要がある | CI が落ちた PR は、マージキューにも直接のマージにも拒否された（[実行 43676254642](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676254642)） |
| main への直接の push、main の削除 | ruleset `main`。対象から外す主体は登録していない | 人のアカウントで、push が拒否されることを確かめた。App では試していない |
| main 以外のブランチへの push、作成、削除 | 止めない | 試していない |
| タグの作成、更新、削除。リリースの作成 | タグの ruleset（`.github/repo-settings/ruleset-tags.json`）。管理者だけがタグを作れる | ruleset は入れた。App で拒否されることは試していない |
| workflow のファイル（`.github/workflows/`）の変更 | App に Workflows の権限が無い | 試していない |
| PR へのコメント、ラベル、レビュー依頼、クローズ | 止めない | 試していない |
| ほかのリポジトリへの操作 | install 先がこのリポジトリだけ | install 先は API で確かめた |

止めないものの影響は次のとおりです。

- main 以外のブランチに push できても、main に入れるにはレビューと CI が要ります
- Dependabot の PR のブランチに push すると、その PR は自動マージの対象から外れます（条件 4）
- 人が出した PR は、鍵の持ち主が App で承認し、App でマージキューに入れると通ります。ファイルは問いません。書き込み権限のある人と鍵の持ち主が組むと、どの変更でも人のレビューなしで入れられます。CI は通す必要があります。所有者を team にしていたときは、ロックファイルだけの PR に限られていました。人が出したロックファイルだけの PR を App がキューに入れられることは、所有者を team にしていたときに実物で確かめました（[実行 43676422072](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43676422072)。キューからは、マージの前に外しました）
- main 以外のブランチやタグから配布や公開をしているリポジトリでは、そのブランチとタグにも ruleset が要ります

漏れに気づいたときは、App の設定画面で鍵を消します。消した鍵は、その時点で使えなくなります。

## リポジトリを増やすとき

リポジトリを増やす予定はありません。App を分けるか、使い回すかは、検討していません。

## 検証で行った保護の一時解除

この検証は、人が 1 人だけの組織で行いました。
ruleset は「自分の PR を自分で承認できない」ので、ruleset を入れたあとは、main を変える手段がありません。
そのため、main の変更のたびに、main にかかる ruleset を無効にし、push し、すぐ有効に戻しました。回数は 77 回です（2026-11-14 に 15 回、11-15 に 43 回、11-16 に 10 回、11-18 に 9 回）。11-18 の 9 回は、ダイジェストの試しと、その戻しと reset、リリースの SBOM の作業、ここまでの知見の文書への記載で、main を変えたぶんです。
11-15 の途中からは、`owners-lockfiles` と `owners-others` も同時に無効にしています。2026-12-05 からは、この 2 つに代わる `owners` を無効にしています。無効の時間は、それぞれ数秒です。
リリースの試しのタグ（`v*`）を打つときは、tags の ruleset は無効にしていません。リポジトリの所有者が、tags の ruleset の bypass（RepositoryRole）で、そのまま打ちました。
組織の監査ログには、ruleset の変更として残るはずです。
人が 2 人以上いる組織では、この操作は要りません。

ruleset の対象から外す主体は、1 つだけ登録しています。`owners`（所有者のレビュー）に、自動マージの App です。
`main`（PR、承認、CI、マージキュー）には、登録していません。

## cooldown の効く範囲

cooldown は 7 日に設定しています。ただし、配布元によって効くものと効かないものがあります。
設定は受け付けられ、警告も出ないので、効いていないことに気づきにくい点に注意が要ります。

| 配布元 | cooldown | 確かめ方 | 実例 |
|---|---|---|---|
| Docker Hub のイメージ | 効く | このリポジトリの Dependabot の実行 | terraform は 1.17.2（公開 3 日後）ではなく 1.17.1、node は 24.22.3 ではなく 24.22.2、python は 3.13.18 ではなく 3.13.17 が選ばれた。ログは「Skipping tag 1.17.2 due to cooldown period」 |
| Docker Hub 以外のイメージ（ghcr.io など） | 効かない | このリポジトリの Dependabot の実行 | ghcr.io の uv は、公開 2 日後の 0.13.8 が選ばれた（[PR #23](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/23)）。ログは「No verified registry publication date source for ghcr.io; skipping cooldown for astral-sh/uv:0.13.8」 |
| PyPI | 効く | このリポジトリの Dependabot の実行 | humanize は 4.17.0（公開 2 日後）ではなく 4.16.0 が選ばれた。ログは「Filtered out 1 versions due to cooldown」 |
| npm | 効く | 手元で Dependabot の本体を動かした | libphonenumber-js は、公開 4 日後の 1.13.16 が提案されなかった。cooldown を 0 日にすると提案された |
| Terraform のレジストリ | 効く | 手元で Dependabot の本体を動かした | hashicorp/azurerm は、公開 1 日後の 5.14.0 が提案されなかった。cooldown を 0 日にすると提案された |
| GitHub Actions | 効く。ただし数え方が違う | 手元で Dependabot の本体を動かした | 公開 4 日後のバージョンは提案されず、1 つ前のバージョンが提案された。日数は、公開日ではなく、タグが指すコミットの日付で数えていた。古いコミットにあとからタグを付けたバージョンは、公開の直後でも cooldown を通る |
| セキュリティアップデート | かからない | 試していない | GitHub の仕様では、cooldown はセキュリティアップデートにかからない。このリポジトリで出たセキュリティアップデートは、どれも公開から 7 日以上たったバージョンだったので、実例にならない |

「手元で動かした」は、Dependabot の本体（dependabot-core）を dependabot CLI で動かした結果です。GitHub のサービス上の実行ではありません。
Docker Hub 以外で効かない理由は、Dependabot の実装にあります。イメージの公開日を取る処理が Docker Hub にしか無く、取れないときは cooldown を飛ばします（dependabot-core の `docker/lib/dependabot/docker/update_checker.rb`）。ghcr.io に限らず、Docker Hub 以外のレジストリは同じ扱いです。
cooldown を設定に書かない場合も、Dependabot の本体は 3 日の cooldown をかけます。

自動マージの対象になるのは、ロックファイルだけを変える更新です。配布元は PyPI、npm、Terraform のレジストリの 3 つです。
コンテナイメージと GitHub Actions の更新は、バージョンを書いたファイルが変わるので、cooldown が効くかどうかに関係なく、所有者のレビューを通ります。

コンテナイメージは Docker Hub のものを使う決まりにしました。
uv のイメージを ghcr.io から Docker Hub（`astral/uv`、中身は同じ）に替えたところ、0.13.8 ではなく、cooldown を満たす 0.13.7 が提案されました（[PR #35](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/35)、[実行 43611591787](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/43611591787)。ログは「Skipping tag 0.13.8 due to cooldown period」）。Docker Hub 以外のイメージを `FROM` に書くと、CI（`.github/scripts/versions.py check`）が落ちます。
Docker Hub に無いイメージを使うときは、cooldown が効かないと承知したうえで、人のレビューで守ります。
Docker Hub には、認証なしで取得できる回数に制限があります。CI が取得で失敗するようになったら、認証を足します。

## リリースの記録と、監査への答え

本番のイメージをリリースするたびに、入っているものの一覧（SBOM）と、ビルドの来歴（provenance）を、自動で作り、署名付きの証明（attestation）を付けて残します。仕組みは[README](../README.md)の「リリースのときの記録」、動かし方は[マニュアル](manual.md)の「リリースの記録と、脆弱性の調べ方」にあります。実物は、試しのタグ `v0.0.2` の Release と、その実行です。

監査で聞かれることへの答えです。甘く付けないようにしています。

| 聞かれること | 答え | 証拠・但し書き |
|---|---|---|
| 1. リリースしたものの中身を、全部言えるか（OS、言語のライブラリ、ベースイメージのダイジェストまで） | 一部 | OS のパッケージと Python のライブラリは、イメージの SBOM（`sbom.spdx.json`、SPDX 2.3、124 件、`openssl 3.5.7-1~deb13u3` が載る）。フロントの本番の依存は、`web.sbom.spdx.json`（`date-fns`、`zod`）。ベースイメージ（`python`、`node`、`astral/uv`）のダイジェストは、来歴。足りない点: フロントの開発用の依存・uv・Node のイメージは、出荷されないので、イメージの SBOM には載せない（来歴とロックファイルで追う）。supplier は NOASSERTION（下の「残る危険」） |
| 2. その一覧は、どのイメージのものか。イメージのダイジェストに結び付いているか | 答えられる | イメージの SBOM と来歴は、署名付きの証明（`attest-sbom`、`attest-build-provenance`）で、イメージのダイジェストに結び付く。フロントの SBOM は、同じリリースのコミットの `package-lock.json` から作り、その Release に添付して結び付ける（署名は無い。4 の下段） |
| 3. 一覧は、あとから書き換えられないか。誰が、どのコミットから、どの workflow で作ったか | 一部 | イメージの SBOM と来歴は、GitHub が署名した証明なので、書き換えを検知できる。来歴に、コミット、workflow、ビルドの情報が載る。`gh attestation verify` で確かめられ、release の job の中で毎回検証している。フロントの SBOM は署名が無いので、書き換えの検知は「Release の添付であること（書き込み権限が要る）」に依る |
| 4. 人の手を介さずに、毎回作られるか。作られなかったリリースが出ていかないか | 一部 | タグを打てば、人の手を介さず SBOM と証明が作られる。順番に注意: イメージが先に ghcr に push され、そのあと SBOM の取り出し・証明・Release の作成が続く。途中が失敗すると、Release（人が見る入口）は作られないが、先に push したイメージは ghcr に残る。「SBOM の無いイメージが ghcr に残る」ことは起こりうる。push を最後にする・失敗時に消す、はこの見本では入れていない |
| 5. いつまで残るか。過去のリリースのぶんを取り出せるか | 一部（分からない点あり） | Release の添付と ghcr のイメージは、消すまで残る（既定で期限なし）。過去のリリースの SBOM は、そのタグの Release の添付から取り出せる（`sbom-find <タグ>`）。署名付きの証明の保持期間は、GitHub の仕様に依り、ここでは確かめていない |
| 6. 脆弱性が出たとき、該当のリリースを、どのくらいの手間で特定できるか | 答えられる | `uv run just sbom-find <タグ> <パッケージ名>` で、1 回で、そのリリースに該当のバージョンが入っているかが分かる。複数のリリースは、タグごとに繰り返す |
| 7. 形式は標準か（SPDX か CycloneDX）。項目は、公的な目安に足りているか | 一部 | 形式は SPDX 2.3（標準）。公的な目安（CISA の SBOM 最小要素。2025・2026 の版。要件ではなく指針。日本では経産省の SBOM の手引が、同じ NTIA 由来の要素を指す）に照らすと、名前・バージョン・一意の ID（purl、cpe）・依存関係・作成者（道具）・時刻は載る。足りない点: supplier（NOASSERTION）、ハッシュ（イメージの OS のパッケージは空、フロントは SHA512 あり）、ライセンス（宣言は一部あり、確定は NOASSERTION）。これらは走査の道具（syft、npm）の出力の限界 |

CISA の SBOM の種類の考え方では、ビルドの時点で作る SBOM（Build）と、出来たものを走査する SBOM（Analyzed）に分かれます。ここでは、BuildKit がビルドの時点でイメージを走査して SBOM を作り（Build に近い）、来歴がビルドの文脈（どのコミット、どの workflow）を別に記録します。載せるものの線（出荷されるコードは SBOM、ビルドの道具は来歴とロックファイル）は、この種類の分け方と食い違いません。

## 残る危険

仕組みでは塞げないものです。受け入れるかどうかの判断を、情報システム部門とリポジトリの責任者にお願いします。

- リポジトリの管理者は、environment の使えるブランチや、ruleset を変えられます。管理者は、App が無くても保護を外せる立場です。管理者を絞ることが対策です
- 鍵が漏れたときにできることは、上の表のとおりです
- 配布元で悪意のある patch が公開され、cooldown の日数を過ぎても発覚せず、CI も通ると、自動で入ります。cooldown は発覚までの時間を取るもので、防ぐものではありません
- セキュリティアップデートの patch は、cooldown なしで自動で入ります。GitHub の脆弱性のデータベース（GitHub Advisory Database）に登録された修正が対象です。この登録は、歯止めにはなりません。パッケージの管理者は、自分のリポジトリから勧告を出せます。乗っ取った人も、同じことができます。公開した直後の悪意のあるバージョンを「修正」として登録すると、cooldown なしで PR が出ます。入るための条件（CI が通る、patch で、ロックファイルだけが変わる）は残りますが、cooldown による猶予はありません。要件では、セキュリティアップデートに cooldown を置かないと決めています。この危険を受け入れたうえでの判断です
- Python と Node のセキュリティアップデートは、外部の公開情報（nodejs.org、OSV、python/cpython）で見分けます。情報が誤っていると、通常のバージョンを待たずに PR にするか、修正のバージョンを見逃します。どちらの場合も、PR のマージには所有者のレビューが要り、見逃したバージョンは 7 日後に通常の更新として出ます
- 人が出した PR は、人の操作では、所有者の承認なしに通りません。通せるのは App だけです。振り分けの判定が対象にするのは、ロックファイルだけを変える Dependabot の PR です。この経路が開くのは、鍵が漏れたときか、判定に誤りがあるときです。開いたときは、ロックファイル以外の変更も通ります
- 判定の workflow は、GitHub が配る部品（`actions/checkout`）を 1 つ使います。動かすコミットは、workflow のロックファイル（`.github/workflows/actions.lock`）で固定しています
- 必須のチェック `all-green` は、発行元を GitHub Actions（integration_id 15368）に固定しています。別の発行元（App や、人が貼る commit status）が同じ名前のチェックを立てても、必須のチェックとしては数えません。ただし、書き込み権限のある人が、自分のブランチに置いた workflow からも、同じ GitHub Actions の発行元で `all-green` という名前のチェックを作れます。これは塞ぎきれません。書き込み権限を絞ることが対策です。この固定を入れたあと、ふつうの auto-merge が今までどおりマージキューを通ることを、実物で確かめました（[PR #108](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/108)）
- ベースイメージのダイジェストは、固定していません。同じタグのまま中身が作り直されると、記録なしに、次のビルドでその変化が入ります。だから、SBOM と来歴は、リリースのたびに作り直します。固定しない理由は、Dependabot の側に、同じタグのダイジェストだけの更新を止める試験的な切り替え（dependabot-core の #15103）があり、有効にされると土台の修正が知らせなしに止まるためです。GitHub の脆弱性のデータベースは、ベースイメージの OS のパッケージ（Debian の `openssl` など）を扱いません。そこは、リリースの SBOM で調べます（上の「リリースの記録と、監査への答え」）
- SBOM の supplier（配布元）は NOASSERTION です。走査の道具（syft、npm）が、そこを埋められないためです。埋める仕掛けは作っていません。名前・バージョン・一意の ID・依存関係は載ります
- SBOM を走査する道具（`docker/buildkit-syft-scanner:stable-1`）は、動くタグで引かれます。固定していません。固定するには、ビルドのときに `--sbom=generator=<イメージ>@<ダイジェスト>` を渡しますが、そのダイジェストは Dependabot の対象に乗らず、人が手で保つことになるので、この見本では入れていません
- リリースのガード（タグのコミットが main に入っていることの確認）は、そのタグのコミット自身の中の workflow のコードで決まります。タグを打てる管理者が、ガードを消した `release.yml` のコミットにタグを打てば、迂回できます。これは「管理者は保護を外せる」という、上の 1 つ目の危険と同じ範囲です。タグを打てる人を絞ることが対策です

悪意のある更新が入ったと分かったときの手順は次のとおりです。

1. 止める。リポジトリの書き込み権限のある人が、workflow `dependabot-merge` を無効にする。組織の所有者は、App を止める（Suspend）こともできる。Suspend は試していない
2. 探す。`automerge` ラベルの付いたマージ済みの PR を一覧にする。PR には、更新した依存とバージョン、承認とマージの時刻が残っている
3. 戻す。その PR を打ち消す PR を出す。人が出す PR なので、通常のレビューを通る

## 作業のあとに確かめる項目

- [ ] App の権限が、Contents と Pull requests の書き込みだけになっている
- [ ] App の Webhook が無効になっている
- [ ] install 先が、依頼したリポジトリ 1 つだけになっている
- [ ] environment `automerge` の使えるブランチが main だけになっている
- [ ] environment `automerge` に、変数 `AUTOMERGE_APP_ID` と secret `AUTOMERGE_APP_PRIVATE_KEY` がある
- [ ] 組織とリポジトリの「GitHub Actions による PR の承認」が無効になっている
- [ ] 鍵のファイルが、手元に残っていない
- [ ] App の管理者に、不要な人が入っていない

最初の 6 つは、次のコマンドで確かめられます。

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
