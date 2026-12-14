# GitHub の設定と App の権限

このリポジトリの自動マージの運用で使う GitHub の設定を、1 つの文書にまとめました。
GitHub の画面や API を見られない人でも、この文書とリポジトリのファイルを読めば、次の 4 つが分かります。

- どの設定が、どの値で、どのファイルのどの項目に書いてあるか
- その設定の役割と、無いと何が起きるか
- `settings-plan` と `settings-apply` が反映するもの、読んで比べるだけのもの、手で行うもの
- 実物と宣言が合っていることを、いつ、どう確かめたか

自動マージ用の GitHub App の作り方は [github-app.md](github-app.md) に、App の作成を頼むときの依頼書は [app-request.md](app-request.md) にあります。
App の権限ごとの用途は、この文書の「GitHub App」の節に書いています。

## 確認の記録

2026-12-10 に、このリポジトリで `uv run just settings-plan <owner>/<repo>` を動かしました。
「<owner>/<repo> の設定は settings.json と同じです」と表示され、終了コードは 0 でした。

2026-12-11 に、4 つの設定を `apply` で切り替えました。
secret scanning、push protection、environment `automerge` の `can_admins_bypass`、immutable releases です。
そのあとの `plan` でも、同じ表示になりました。

同じ日に、自動マージの運用で使う設定を `gh api` の GET で洗い出しました。
洗い出しで見つかった設定のうち、宣言に無かったものを settings.json と ruleset のファイルに足しています。
足した値は、その時点の実物の値をそのまま写したものです。

今の認証では読めない項目が 4 つあり、plan は「?」の行で知らせます。
App が公開でないこと、App の Webhook が無効なこと、App のインストール先のリポジトリ、ghcr のパッケージの 4 つです。
画面で確かめる場所は、「読めない設定と比べていない設定」の節に書きました。

あとから確かめ直すときは、同じレシピを動かします。終了コードの意味は次の節にあります。

## 宣言のファイル

設定の宣言は `.github/repo-settings/` に置いています。

| ファイル | 中身 |
|---|---|
| `settings.json` | ruleset を除く設定の全部と、GitHub App の宣言（`app`） |
| `ruleset.json` | ruleset `main`。main の保護 |
| `ruleset-owners.json` | ruleset `owners`。コード所有者のレビュー |
| `ruleset-tags.json` | ruleset `tags`。タグの保護 |
| `settings.py` | 宣言と実物を比べ（plan）、差を反映する（apply）スクリプト |
| `create-app.py` | App を作るスクリプト（`uv run just settings-create-app <owner>/<repo>`）。権限などは `settings.json` の `app` から読む |
| `test_settings.py` | `settings.py` と `create-app.py` と宣言のファイルのテスト |

App の名前は、スクリプトの設定 `.github/scripts/policy.json` の `app` にもあります。
テストが、`settings.json` の `app.slug` と `ruleset-owners.json` の `app` と同じであることを確かめます。

## plan と apply

| レシピ | すること |
|---|---|
| `uv run just settings-plan <owner>/<repo>` | 実物と宣言の差を表示する。GitHub からは読むだけで、何も変えない |
| `uv run just settings-apply <owner>/<repo>` | 差を反映する。組織の所有者で、リポジトリの管理者でもある人が動かす |

表示の行の頭の記号は、次の意味です。

| 記号 | 意味 | plan の終了コード | apply の終了コード |
|---|---|---|---|
| `+` `~` `-` | apply が反映する操作。足す、変える、消す | 2 | 失敗が無ければ 0、あれば 1 |
| `!` | apply では変えられない食い違い。手で直す | 2 | 1 |
| `?` | 今の認証では読めず、確かめられなかった項目。画面で確かめる | 数えない | 数えない |

リポジトリが個人のものなら、組織の設定と App のインストールは比べず、「?」の行で知らせます。

差も「!」も無ければ、「<owner>/<repo> の設定は settings.json と同じです」と表示します。plan の終了コードは 0 です。

apply は、次の順と決まりで反映します。

- ruleset を最初に反映します。手で無効にした ruleset が、ほかの操作より先に有効へ戻ります
- App を読めないトークンで動かすと、ruleset の免除する相手だけを今のまま残します。ほかの項目（無効にした enforcement など）は、ファイルのとおりに戻します。このことは「!」で知らせ、終了コードは 0 以外になります
- 操作が失敗しても、残りの操作を続けます。失敗した操作は、最後にまとめて表示します
- どれかが失敗したあとは、消す操作を呼びません。作り直しの途中で、古い設定だけが消えるのを防ぐためです
- 宣言に無いラベル、リポジトリ変数、ruleset を消します。environment を使えるブランチも、宣言に無いものを消します
- environment 自体は消しません。消すと中の secret も消えるので、「!」で知らせるだけにします

扱いが apply の項目は、画面で変えても、次の apply で宣言の値に戻ります。
扱いが読むだけの項目は、apply では戻りません。plan と apply が「!」で知らせます。
値を変えるときは、宣言のファイルを書き換えます。

## 設定の一覧

表の「扱い」の列は、次の 3 つのどれかです。

- apply: plan が比べ、apply が反映します
- 読むだけ: plan が比べ、違えば「!」で知らせます。apply は変えません
- 画面: API では読めないか、宣言にしていません。画面で確かめます

### リポジトリの一般の設定

宣言の場所は `settings.json` の `repository` と `checks.repository` です。

| 項目 | 値 | 役割 | 扱い |
|---|---|---|---|
| `allow_squash_merge` | `true` | マージキューの `merge_method` が `SQUASH` なので、squash を許しておく | apply |
| `allow_merge_commit`、`allow_rebase_merge` | `false` | main の履歴を 1 PR 1 コミットに保つ | apply |
| `allow_auto_merge` | `true` | App が auto-merge を予約するときに使う。CI が通ると、GitHub が PR をマージキューに入れる。切ると自動マージが止まる | apply |
| `delete_branch_on_merge` | `true` | マージした PR のブランチを消し、古いブランチが溜まらないようにする | apply |
| `allow_update_branch` | `false` | PR の画面の Update branch を出さない。キューが最新の main で CI を回すので要らない | apply |
| `squash_merge_commit_title`、`squash_merge_commit_message` | `COMMIT_OR_PR_TITLE`、`COMMIT_MESSAGES` | squash のコミットに、PR のコミットのメッセージを残す。main の履歴で更新の中身が分かる | apply |
| `web_commit_signoff_required` | `false` | 画面からのコミットに署名の行を求めない | apply |
| `has_issues` | `true` | 開いている PR が上限に近いことを、Issue で知らせる。切ると知らせが届かない | apply |
| `visibility` | `public` | 公開のリポジトリ。無料のプランでマージキューと ruleset を使える条件 | 読むだけ |
| `default_branch` | `main` | ruleset の対象（`~DEFAULT_BRANCH`）と、environment を使えるブランチ | 読むだけ |
| `allow_forking` | `true` | 公開のリポジトリでは fork を止められない | 読むだけ |

`visibility` と `default_branch` は、apply で変えると取り返しが付きにくいので、読むだけにしています。

### セキュリティの機能

宣言の場所は `settings.json` の `security` です。

| 項目 | 値 | 役割 | 扱い |
|---|---|---|---|
| `vulnerability_alerts` | `true` | Dependabot アラート。セキュリティアップデートの前提 | apply |
| `automated_security_fixes` | `true` | Dependabot のセキュリティアップデート。cooldown を待たずに PR が出る | apply |
| `private_vulnerability_reporting` | `false` | 脆弱性の非公開の報告。使っていない | apply |
| `immutable_releases` | `true` | Release を公開後に変えられなくする機能。公開した Release の添付とタグを守る | apply |
| `secret_scanning` | `enabled` | リポジトリの中の secret をスキャンし、見つけたらアラートを出す | apply |
| `secret_scanning_push_protection` | `enabled` | secret を含む push を止める。`secret_scanning` が有効なことが前提 | apply |
| `secret_scanning_non_provider_patterns`、`secret_scanning_validity_checks` | `disabled` | 使っていない。Free プランの公開のリポジトリで使えるかは、公式の文書から分からない | apply |

secret scanning の 4 つの項目は、`PATCH repos/<owner>/<repo>` で変えます。
本文の `security_and_analysis` に、変える項目だけを入れます。
公式の文書「About secret scanning」には、公開のリポジトリでは secret scanning が無料で動くとあります。
一方で「About push protection」には、リポジトリの push protection に GitHub Secret Protection が要るとあります。
公開のリポジトリで無料で使えるかは、apply で有効にしたあと、plan に差が残らないことで確かめます。

`secret_scanning_non_provider_patterns` と `secret_scanning_validity_checks` は、有効にする手順の文書にしか出てきません。
どちらの文書も、手順を Secret Protection の欄に置いています。Free プランの公開のリポジトリで使えるかは、書かれていません。
そのため、宣言は今の実物と同じ `disabled` のままにしています。
`secret_scanning_validity_checks` は、`PATCH repos/<owner>/<repo>` の引数の一覧にも載っていません。

`immutable_releases` は、`PUT repos/<owner>/<repo>/immutable-releases` で有効にし、`DELETE` で無効にします。
今の値は `GET` で読みます。
API の文書によると、無効のときに 404 が返ることがあります。plan は 404 を無効として扱います。

### Actions

宣言の場所は `settings.json` の `actions` です。

| 項目 | 値 | 役割 | 扱い |
|---|---|---|---|
| `enabled` | `true` | Actions を使う | apply |
| `allowed_actions` | `all` | どの action も使える。action は SHA で固定する。`actions.lock` との照合は `uv run just lock-actions` で行い、CI では行わない | apply |
| `sha_pinning_required` | `false` | GitHub の側では SHA の固定を強制しない | apply |
| `workflow.default_workflow_permissions` | `read` | `GITHUB_TOKEN` の既定を読み取りだけにする。書き込みは job ごとに足す | apply |
| `workflow.can_approve_pull_request_reviews` | `false` | `GITHUB_TOKEN` に PR を承認させない。許すと、書き込みのできる人が、自分のブランチの workflow で PR を承認できる | apply |
| `fork_pr_approval_policy` | `first_time_contributors` | 初めての人の fork の PR では、workflow を動かす前に承認を求める | apply |
| `retention_days` | `90` | artifact とログを 90 日残す | apply |

### 組織

宣言の場所は `settings.json` の `organization` と `checks.organization` です。
組織の設定は、組織の全リポジトリに効きます。リポジトリが個人のものなら、plan と apply はこの節を飛ばします。

| 項目 | 値 | 役割 | 扱い |
|---|---|---|---|
| `actions.enabled_repositories` | `all` | 組織のどのリポジトリでも Actions を使える | apply |
| `actions.allowed_actions` | `all` | 組織の側で action を絞らない。絞るとリポジトリの設定より優先される | apply |
| `actions.sha_pinning_required` | `false` | 組織の側で SHA の固定を強制しない | apply |
| `actions_workflow.default_workflow_permissions` | `read` | 組織の既定も読み取りだけにする | apply |
| `actions_workflow.can_approve_pull_request_reviews` | `false` | 組織の側でも `GITHUB_TOKEN` の承認を許さない。組織で許すと、リポジトリの管理者がリポジトリの側で承認を許せるようになる | apply |
| `settings.default_repository_permission` | `read` | 組織のメンバーの基本の権限。メンバーになっただけでは書き込めない | apply |
| `plan` | `free` | 組織の ruleset は Team 以上のプランでしか使えない。このリポジトリは、リポジトリの ruleset だけを使う | 読むだけ |
| `two_factor_requirement_enabled` | `false` | メンバーに 2 要素認証を求めていない | 読むだけ |

2 要素認証の必須は、API では変えられません。組織の Settings、Authentication security で変えます。

### environment

宣言の場所は `settings.json` の `environments.automerge` です。App の鍵を置く environment です。

| 項目 | 値 | 役割 | 扱い |
|---|---|---|---|
| `branches` | `["main"]` | main の workflow だけが鍵を読める。ほかのブランチに足した workflow からは読めない | apply |
| `can_admins_bypass` | `false` | 管理者も保護の規則を免除されない。`true` にすると、管理者はこの environment へ強制的にデプロイできる。使えるブランチの制限も免除されるかは、公式の文書に記述が無い | apply |
| `wait_timer` | `0` | 待ち時間を置かない | apply |
| `reviewers` | `[]` | 鍵を使う job に、人の承認を求めない。求めると自動マージが人の操作待ちになる | apply |
| `variables` | `AUTOMERGE_APP_ID` | App の ID。名前だけを宣言する | 読むだけ |
| `secrets` | `AUTOMERGE_APP_PRIVATE_KEY` | App の秘密鍵。名前だけを宣言する | 読むだけ |

`can_admins_bypass` は GET の応答にはありますが、environment を変える API の引数として公式の文書に載っていません（2026-12-11 に確かめました）。
文書に載っている引数は、`wait_timer`、`prevent_self_review`、`reviewers`、`deployment_branch_policy` です。
2026-12-11 に、仮の environment で `PUT repos/<owner>/<repo>/environments/<name>` の動きを確かめました。
`{"can_admins_bypass": true}` だけを渡すと、その値だけが変わりました。待ち時間、レビュアー、使えるブランチの制限は残りました。
`{}` を渡すと、何も変わりませんでした。
この結果から、apply は `can_admins_bypass` を比べ、違えば environment の PUT の本文に入れて反映します。
文書に無い引数なので、GitHub が予告なく扱いを変えることもありえます。そのときは plan に差が残り続けるので分かります。
PUT の本文には、宣言の `wait_timer`、`reviewers`、使えるブランチの制限も入れます。
この 3 つも apply の項目なので、本文に入れて宣言の値に揃えます。
宣言に `can_admins_bypass` が無ければ、比べず、本文にも入れません。
画面では、リポジトリの Settings、Environments、`automerge` の Allow administrators to bypass configured protection rules で確かめられます。

使えるブランチは、名前と種類（branch か tag か）の組で比べます。同じ名前の tag の規則は、別のものとして消します。
変数と secret は、宣言に無い名前があっても「!」で知らせます。

### リポジトリ変数と secret

| 項目 | 値 | 宣言の場所 | 扱い |
|---|---|---|---|
| リポジトリ変数 | なし | `settings.json` の `variables` | apply |
| Actions の secret | なし | `settings.json` の `checks.actions_secrets` | 読むだけ |
| Dependabot の secret | なし | `settings.json` の `checks.dependabot_secrets` | 読むだけ |

リポジトリ変数 `AUTOMERGE_DEV_MINOR` を `true` にすると、開発用の依存の minor も自動マージの対象になります。今は置いていません。
secret は値をファイルに置けないので、名前だけを比べます。

### ラベル

宣言の場所は `settings.json` の `labels` で、扱いは apply です。
`dependabot-merge` の workflow が使うのは `automerge` と `needs-review` です。`dependencies` などは、Dependabot が PR に付けます。
セキュリティアップデートの PR を出す job も、`dependencies` と `needs-review` を付けます。
宣言に無いラベルは、apply が消します。

### ruleset

宣言の場所は `settings.json` の `rulesets` に並べた 3 つのファイルで、扱いは apply です。
3 つとも `enforcement` は `active` です。

| ruleset | 対象 | 規則 | 免除する相手（bypass） |
|---|---|---|---|
| `main` | 既定のブランチ | 削除と強制 push の禁止、PR、必須のチェック `all-green`、マージキュー | なし |
| `owners` | 既定のブランチ | PR にコード所有者のレビューを求める | 自動マージの App（`exempt`） |
| `tags` | 全部のタグ | 作成、更新、削除の禁止 | リポジトリの管理者の役（`RepositoryRole` の 5、`always`） |

`main` と `owners` の PR の規則の引数は次のとおりです。役割は `main` の値についての説明です。
`require_extra_approval_for_unattributed_changes` の役割は、公式の文書の「Additional approval for unattributed Copilot pull requests」の説明から対応づけました。
文書は API の項目名を挙げていません。

| 引数 | `main` | `owners` | 役割 |
|---|---|---|---|
| `required_approving_review_count` | `1` | `1` | 承認 1 件を求める。App の承認でも数に入る |
| `require_last_push_approval` | `true` | `false` | 最後の push のあとの承認を求める。push した人の承認は数えない |
| `dismiss_stale_reviews_on_push` | `true` | `false` | push で古い承認を取り消す。App は CI の結果を待たずに承認するので、そのあと誰かが push すると、App の承認が消える |
| `required_review_thread_resolution` | `true` | `false` | 未解決のスレッドが残る PR を通さない |
| `require_code_owner_review` | `false` | `true` | コード所有者のレビューは `owners` で求める |
| `allowed_merge_methods` | `["squash"]` | `["squash"]` | squash だけを許す |
| `required_reviewers` | `[]` | `[]` | パスごとに、レビューを必須にする相手を置かない |
| `dismissal_restriction` | 無効 | 無効 | 承認を取り消せる人を絞らない |
| `require_extra_approval_for_unattributed_changes` | `true` | `true` | Copilot が人に紐づかない形で開いた PR に、承認を 1 件多く求める（公開プレビュー） |

`owners` が App を免除するのは、App がコード所有者になれないためです。
App が通す PR を、ロックファイルだけを変える Dependabot の PR に絞るのは、`.github/workflows/dependabot-merge.yml` の `triage` の job です。ruleset はこの絞り込みを強制しません。
App の名前は、ファイルには `app` として書きます。plan と apply が、名前を App の ID に置き換えます。

人が 1 人だけの組織で人の PR を main に入れるときは、ruleset を一時的に緩めます。
変えるのは、`owners` の `enforcement`、`main` の `required_approving_review_count`、`require_last_push_approval` の 3 つです。マージキューと必須のチェックは変えません。
手順は [manual.md](manual.md) の「人が 1 人の組織で、人の PR を main に入れる手順」にあります。戻したあとは、`uv run just settings-plan <owner>/<repo>` で宣言と同じことを確かめます。

必須のチェックとマージキューの引数は、`ruleset.json` に書いたとおりです。
`all-green` は GitHub Actions（`integration_id` 15368）が出すものに限ります。
マージキューは squash で、5 件まで一度にまとめ、30 分応答の無い CI を失敗として扱います。

plan は、規則の引数を GitHub が返すものと全部比べます。
画面で引数を変えたときも、ファイルに無い引数が増えたときも、差として出ます。
GitHub が新しい引数を足したときは、plan に差が出るので、その値をファイルに書き足します。
id、作成日時、`current_user_can_bypass` のように、GitHub が付ける情報は比べません。

2026-12-11 に、`enforcement` を `disabled` にした仮の ruleset で、`PUT repos/<owner>/<repo>/rulesets/<id>` の動きを確かめました。この ruleset は、終わったあとで消しました。

- `name` だけを渡すと、`name` だけが変わりました。`enforcement`、`conditions`、`rules` は残りました
- `rules` に `deletion` の規則 1 つだけを渡すと、規則はその 1 つだけになりました。渡さなかった `non_fast_forward` と `pull_request` の規則は消えました。`name`、`enforcement`、`conditions` は残りました
- `pull_request` の規則に、引数を `required_approving_review_count` だけ渡すと、HTTP 422（`Invalid property /rules/0`）で断られました。何も変わりませんでした

最上位の項目は、渡したものだけが変わります。`rules` の配列は丸ごと置き換わります。規則の引数は省かずに書きます。足りないと HTTP 422 で断られます。
そのため apply は、ファイルに書いた ruleset の全体を PUT の本文にします（`settings.py` の `diff_rulesets`）。
人が ruleset を一時的に緩めるときも、今の ruleset を読み、変えたい値だけを書き換えて、全体を送ります。

### アクセスの経路

宣言の場所は `settings.json` の `checks` で、扱いはすべて読むだけです。

| 項目 | 値 | 役割 |
|---|---|---|
| `collaborators` | `kazufusa` の 1 人が `admin` | 書き込みのできる人を限る。増えたら plan が知らせる |
| `branch_protection` | `[]` | 古い branch protection が無いこと。main は ruleset だけで守る |
| `deploy_keys` | `[]` | 鍵で push できる経路が無いこと |
| `webhooks` | `[]` | 外へイベントを送る経路が無いこと |
| `codeowners_errors` | `[]` | CODEOWNERS に誤りが無いこと。誤りがあると、コード所有者へのレビューの依頼が付かない |

組織の team は使いません。洗い出しの時点では、リポジトリに team の権限はありませんでした。plan は team を比べません。

### パッケージ

宣言の場所は `settings.json` の `checks.packages` です。
リリースの workflow が、api のイメージを ghcr の `dependabot-merge-queue-lab/api` に push します。
宣言の値は、visibility が `private` で、このリポジトリに結び付いていることです。

この値は API では確かめられていません。今のトークンに `read:packages` が無く、plan は「?」で知らせます。
`gh auth refresh -s read:packages` で権限を足すと、plan が読んで比べます。

## GitHub App

自動マージ用の App の宣言は、`settings.json` の `app` にあります。
`create-app.py` は、この宣言から App の定義（manifest）を作ります。plan は、同じ宣言を実物の App と比べます。

| 項目 | 値 | 扱い |
|---|---|---|
| `slug` | `kazufuuu-dependabot-automerge` | 読むだけ。App が無ければ「!」 |
| `permissions` | `contents: write`、`metadata: read`、`pull_requests: write` | 読むだけ |
| `events` | `[]`（購読しない） | 読むだけ |
| `installation.repository_selection` | `selected` | 読むだけ |
| `installation.repositories` | このリポジトリだけ | 画面 |
| `public` | `false` | 画面 |
| `webhook_active` | `false` | 画面 |
| `description` | App の説明 | 作るときに使う。比べない |
| `environment`、`id_variable`、`key_secret` | 鍵を置く environment と、変数と secret の名前 | 作るときに使う |

App の権限は、API では変えられません。App の設定画面で変え、インストールの側で変更を承認します。
そのため apply は App を変えず、違いを「!」で知らせます。
plan は、App の権限とインストールの権限を別々に比べます。
インストールの側だけが古いままなら、権限の変更の承認が済んでいないと分かります。

### 権限ごとの用途

| 権限 | 使う操作 | その権限でできてしまうこと |
|---|---|---|
| `pull_requests: write` | PR の承認。PR へのラベル `automerge` の付与と `needs-review` の除去。auto-merge の予約。セキュリティアップデートの PR の作成 | どの PR でも承認、ラベル、コメント、閉じることができる。承認は `main` の承認 1 件に数えられる |
| `contents: write` | auto-merge の予約。PR のブランチへ、バージョンを写すコミットを足す。セキュリティアップデートのブランチを作る | main 以外のブランチを作り、書き換え、消せる。Release を作れる |
| `metadata: read` | GitHub が全部の App に付ける読み取りの権限 | リポジトリの基本の情報（名前や説明、タグ、トピック、コラボレーターなど）を読める。ファイルの中身、PR、secrets は読めない |

`metadata: read` で読める API は、[GitHub App に必要な権限の一覧](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps)の「Metadata」の節にあります。
ファイルの中身、PR、secrets の API は、この節に無く、別の権限の節にあります。

権限が広い分は、次の設定で抑えています。

- main への直接の push、強制 push、削除は、ruleset `main` が止めます。`main` に免除する相手はいません
- タグの作成、更新、削除は、ruleset `tags` が止めます。免除されるのは、リポジトリの管理者の役だけです
- workflow のファイルは、`workflows` の権限が無いので、App では変えられません
- 鍵は environment `automerge` に置き、main の workflow だけが読めます。人が main の workflow を変えるには、コード所有者のレビューが要ります
- App のトークンは、作るたびに、このリポジトリだけに絞ります。`dependabot-merge` では `actions/create-github-app-token` の既定の動きで、ほかでは `.github/scripts/dependabot_pr.py` の `app_token` で絞ります
- トークンに付ける権限も、job ごとに、使う分だけに絞ります（「鍵を使う workflow と job」の表）

App は ruleset `owners` で免除されています。
そのため、鍵を使える人は、コード所有者のレビューなしで PR をキューに入れられます。auto-merge の予約でも同じです。
鍵を main の workflow だけに閉じ込めるのは、このためです。

### 鍵の置き場所と ID

秘密鍵は、environment `automerge` の secret `AUTOMERGE_APP_PRIVATE_KEY` に置きます。リポジトリのファイルには置きません。
App の ID は、environment `automerge` の変数 `AUTOMERGE_APP_ID` に置きます。

App の ID とインストールの ID は秘密ではありませんが、リポジトリのファイルには書いていません。理由は次のとおりです。

- App を作り直すと、ID が変わります。名前（slug）は、作り直しても同じにできます
- ID を使うのはトークンを作るときだけで、そのときは鍵と一緒に要ります。鍵の隣の変数に置くと、作り直しで更新する場所が 1 か所で済みます
- インストールの ID は、トークンを作るたびに `repos/<owner>/<repo>/installation` で引きます

宣言には、ID ではなく名前（`app.slug`）を書きます。plan は、名前から引いた App の ID と、変数 `AUTOMERGE_APP_ID` の値を比べます。
違えば「!」で知らせます。

### 鍵を使う workflow と job

3 つの job が鍵を使います。どれも `environment: automerge` を指定し、main の workflow として動きます。
`dependabot-merge` の `merge` は、GitHub 公式の action（`actions/create-github-app-token`）に鍵を渡してトークンを作ります。ほかの 2 つは、リポジトリの中のスクリプトで作ります。

| workflow | job | App のトークンでする操作 | トークンに付ける権限 |
|---|---|---|---|
| `.github/workflows/dependabot-merge.yml` | `merge` | `triage` の job が条件を確かめた PR を承認し、ラベル `automerge` を付け、auto-merge を予約する | `contents: write`、`pull_requests: write`、`metadata: read` |
| `.github/workflows/version-sync.yml` | `push` | Dependabot の PR のブランチに、バージョンを写したファイルのコミットを足す | `contents: write`、`metadata: read` |
| `.github/workflows/security-release.yml` | `open` | Python と Node のセキュリティアップデートのブランチを作り、PR を出し、ラベルを付ける | `contents: write`、`pull_requests: write`、`metadata: read` |

App の名前は `kazufuuu-dependabot-automerge` ですが、Dependabot の PR のためだけには使いません。`security-release` は、App で PR を出します。
承認する PR を Dependabot の PR に絞るのは、App の設定ではありません。`dependabot-merge` の workflow が確かめます。
`triage` の job は、Dependabot のブランチ（`dependabot/` で始まる）で CI が動いたときだけ動きます（job の `if`）。
PR の作者が Dependabot か、コミットが Dependabot の署名つきかは、`.github/scripts/dependabot_triage.py` と、その手前の PR の検索が確かめます。
`security-release` が出す PR は、ブランチが `security-release/` で始まり、作者が App なので、`triage` の job が動きません。自動マージされず、人が判断します。
App の説明（`description`）は「CI の通った patch の更新を承認し、マージキューに入れる」です。今の動き（CI の結果を待たずに承認し、auto-merge を予約する）と合わず、PR を出す役割にも触れていません。
説明は App の設定画面でしか変えられず、直していません（「読めない設定と比べていない設定」）。

トークンに付ける権限は、次の場所に書いてあります。`dependabot-merge.yml` の `merge` の job では、action の引数 `permission-contents` と `permission-pull-requests` です。スクリプトでは、`version_sync.py` の `PUSH_PERMISSIONS` と `security_release.py` の `OPEN_PERMISSIONS` です。
トークンを作るときに、この権限をインストールのトークンの API（`access_tokens`）に渡します。
App が持たない権限は頼めません。スクリプトの 2 つの組は、`app.permissions` の範囲に収まることを単体テストで確かめています。workflow に書いた `merge` の権限は、単体テストでは確かめていません。
この権限で、3 つの job が実物で動きました（2026-12-11、JST）。
`merge` は、作り替える前の仕組みで、[PR #131](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/131) を承認してマージキューに入れました。
`push` は [PR #102](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/102) と、それを置き換えた [PR #134](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/134) にコミットを足し、`open` は [PR #132](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/132) を出しました。
今の `merge` の job も、この権限で [PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162) を承認し、auto-merge を予約しました（[実行 49320450194](https://github.com/kazufuuu/dependabot-merge-queue-lab/actions/runs/49320450194)。2026-12-15）。`client-id` に App ID の変数を渡して、トークンを作れました。
`merge` に `contents: write` を付けるのは、auto-merge の予約が、マージする権限を求めると見込んでいるためです。権限を外して試してはいません。
`version-sync` の `push` は PR に触らないので、`pull_requests` を付けません。

どの job も、PR の中身を checkout しません。main のファイルと、同じ workflow で先に動く、鍵を持たない job が渡した値だけを使います。

## 読めない設定と比べていない設定

次の項目は、今の認証では API で読めません。plan は「?」で知らせ、終了コードには数えません。

| 項目 | 読めない理由 | 画面で確かめる場所 |
|---|---|---|
| App が公開でないこと | App の秘密鍵が要る | App の設定画面の Advanced。Make public のボタンが出ていれば非公開 |
| App の Webhook が無効なこと | App の秘密鍵が要る | App の設定画面の General の Webhook。Active が外れていること |
| App のインストール先のリポジトリ | App の秘密鍵が要る | 組織の Settings、GitHub Apps、App の Configure。Only select repositories で、このリポジトリだけ |
| ghcr のパッケージの visibility と結び付き | トークンに `read:packages` が無い | リポジトリの Packages から、パッケージの Package settings |

次の項目は、宣言にしていないか、plan が比べていません。

| 項目 | 理由 | 確かめる場所 |
|---|---|---|
| App の説明（`app.description`） | 運用に効かない。作るときにだけ使う | App の設定画面の General |
| リポジトリへの team の権限 | team を使わないので、宣言にしていない | リポジトリの Settings、Collaborators and teams |
| リポジトリの code security configuration | 今の認証では読めない。組織の側の既定（GitHub recommended）は適用していない | 組織の Settings、Code security、Configurations |

組織の 2 要素認証の必須と組織のプランは、API で読めますが変えられません。
`checks.organization` で読んで比べるだけにしています。

洗い出しの時点で空だったので、宣言にしていない項目もあります。組織の変数と secret、組織の ruleset、autolink、self-hosted runner、custom property、interaction limit です。

これらを使い始めるときは、宣言に足します。
