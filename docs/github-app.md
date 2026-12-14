# 自動マージ用の GitHub App

patch の更新を自動で承認し、auto-merge を予約するための GitHub App を用意する手順です。
予約した PR は、CI が通ると、GitHub がマージキューに入れます。
ほかのリポジトリに同じ仕組みを入れるときも、この文書の手順で再現できます。

## App が要る理由

理由は 2 つあります。

1 つ目は、マージキューの CI を起動するためです。
workflow の `GITHUB_TOKEN` で PR をマージキューに入れると、`merge_group` の CI が起動しません。`GITHUB_TOKEN` で auto-merge を予約したときも、同じ理由でキューが止まる見込みです。
`GITHUB_TOKEN` が起こしたイベントは、workflow を起動しないためです。
このリポジトリでは、作り替える前の仕組みで、キューに入った PR が CI 待ちのまま 3 分以上動かないことを確かめました。
同じ PR を人のアカウントで入れ直すと、CI が起動し、46 秒でマージされました。
キューのブランチを指して CI を `workflow_dispatch` で起動する方法も試しました。CI は成功しましたが、キューは 16 分たっても進みませんでした。

2 つ目は、承認できる相手を絞るためです。
`GITHUB_TOKEN` に承認を許すと、書き込み権限のある人は誰でも、自分のブランチに足した workflow で PR を承認できます。
App に承認させると、承認できるのは鍵を使える workflow だけになります。
鍵は main だけが使える environment に置くので、main に入っている workflow しか承認できません。

`dependabot-merge` の workflow では、鍵を GitHub 公式の action（`actions/create-github-app-token`）に渡してトークンを作ります。
action は、workflow のロックファイル（`.github/workflows/actions.lock`）でコミットに固定しています。
`version-sync` と `security-release` では、リポジトリの中のスクリプト（`.github/scripts/dependabot_pr.py` の `app_token`）がトークンを作ります。

## 用意の手順

`uv run just settings-create-app <owner>/<repo>` を使います。中身は `.github/repo-settings/create-app.py` です。画面での操作は、ボタンを 2 回押すことと、インストール先を選ぶことだけです。
組織の所有者で、リポジトリの管理者でもある人が行います。`gh` でログインしておきます。

1. environment を作る。`uv run just settings-apply <owner>/<repo>` が、main だけが使える environment `automerge` を作る。この時点では App も変数も secret も無いので、apply はそのことを「!」の行で知らせ、終了コード 1 で終わる。environment は作られている
2. App を作るレシピを動かす

   ```sh
   uv run just settings-create-app <owner>/<repo>
   ```

   App の名前は `<owner>-dependabot-automerge` になる。変えるときは、レシピの引数の後ろに `--name <App の名前>` を付ける。名前は GitHub 全体で重ならないものにする
   名前を変えたときは、次の 3 か所を同じ名前に書き換える
   - `.github/repo-settings/settings.json` の `app.slug`
   - `.github/repo-settings/ruleset-owners.json` の `app`
   - `.github/scripts/policy.json` の `app`
3. 表示された `http://localhost:8765/` をブラウザで開き、ボタンを押す。GitHub の画面に移るので、App の作成を確かめるボタンを押す
4. スクリプトが、App の ID を environment の変数 `AUTOMERGE_APP_ID` に、秘密鍵を secret `AUTOMERGE_APP_PRIVATE_KEY` に登録する
5. スクリプトが表示するインストールの URL を開く。Only select repositories を選び、対象のリポジトリだけを選んでインストールする
6. スクリプトがインストールを確かめ、対象のリポジトリと権限を表示して終わる
7. `uv run just settings-apply <owner>/<repo>` をもう一度動かす。ruleset `owners` で App を免除する設定が入る。App を作る前の 1 回目では、この設定は入らない

スクリプトがしていることは次のとおりです。

- App の定義（manifest）を GitHub に送るページを、手元で出します。権限、購読するイベント、公開するかどうか、Webhook の有無は、`.github/repo-settings/settings.json` の `app` から読みます。今の宣言では、App を公開せず、Webhook もイベントの購読も使いません。権限は Contents と Pull requests の書き込みで、全部の App に付く Metadata の読み取りが加わります
- GitHub から戻ってきた一時的な code を、App の ID と秘密鍵に換えます。code は 1 時間で切れるので、すぐに換えます
- 秘密鍵は、`gh secret set` に標準入力で渡し、画面には出しません。インストールを確かめる API に署名するあいだだけ、一時ファイルに書きます。このファイルは自分だけが読める権限（0600）で作り、署名が済むと消します

App のトークンでする操作は、PR の承認とラベル、auto-merge の予約、バージョンを写すコミット、セキュリティアップデートの PR の作成の 4 つです。
権限の一つずつの用途と、その権限でできてしまうこと、鍵を使う job の一覧は、[GitHub の設定と App の権限](github-settings.md)の「GitHub App」の節にあります。
作った App の権限が宣言と合っているかは、`uv run just settings-plan <owner>/<repo>` で確かめます。

レシピは `127.0.0.1` の 8765 番で待ち受けます。WSL2 の Windows 側のブラウザから、このアドレスに届くかは確かめていません。
届かないときは、レシピの引数の後ろに `--host 0.0.0.0` を付けます。それでも届かない環境では、「手作業での用意」の手順を使います。

## 手作業での用意

スクリプトを使えないときの手順です。この手順は、このリポジトリでは試していません。

### App の作成

組織の所有者が行います。

1. `https://github.com/organizations/<組織>/settings/apps/new` を開く
2. 名前を付ける。名前は GitHub 全体で重ならないものにする
3. Homepage URL に、リポジトリの URL を入れる
4. Webhook の Active を外す
5. Repository permissions を、`.github/repo-settings/settings.json` の `app.permissions` と同じにする。今は次の 2 つで、ほかは No access のままにする
   - Contents: Read and write
   - Pull requests: Read and write
6. 「Where can this GitHub App be installed?」は Only on this account を選ぶ
7. 作成後の画面で、App の ID を控える
8. 同じ画面の Private keys で Generate a private key を押し、鍵のファイル（`.pem`）を保存する

### インストール

1. App の設定画面で Install App を開き、組織を選ぶ
2. Only select repositories を選び、対象のリポジトリだけを選ぶ

### 鍵の登録

environment は `uv run just settings-apply <owner>/<repo>` が作ります。名前は `automerge` で、使えるブランチは main だけです。
手で作る場合は、次のコマンドを使います。

```sh
repo=<owner>/<repo>
gh api -X PUT "repos/$repo/environments/automerge" --input - <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
gh api -X POST "repos/$repo/environments/automerge/deployment-branch-policies" -f name=main -f type=branch
```

App の ID と秘密鍵を、environment に置きます。

```sh
gh variable set AUTOMERGE_APP_ID --env automerge --repo "$repo" --body <App の ID>
gh secret set AUTOMERGE_APP_PRIVATE_KEY --env automerge --repo "$repo" < <保存した鍵のファイル>
```

登録が済んだら、鍵のファイルは手元から消します。

## App を入れたあとに切る設定

「GitHub Actions による PR の承認」を無効にします。

リポジトリと組織の両方を、`uv run just settings-apply <owner>/<repo>` が無効にします。
設定の場所は、`.github/repo-settings/settings.json` の `actions.workflow` と `organization.actions_workflow` にある `can_approve_pull_request_reviews` です。
画面では、Settings、Actions、General の Workflow permissions にあります。組織にも、同じ項目があります。

settings.py は、組織の設定の値を JSON で渡します。`gh api` に `-F` で渡したときは、エラーにならないまま値が変わりませんでした。

## 動作の確かめ方

このリポジトリで確かめた結果は、[app-request.md](app-request.md) に実行の URL つきで書いています。

- patch の更新で、ロックファイルだけを変える Dependabot の PR を待ちます。PR の CI が動き出した時点で App が承認し、`automerge` ラベルが付き、auto-merge が予約されます。CI が通ると、マージキューを通ってマージされます。今の仕組みで、実物で確かめました（[PR #162](https://github.com/kazufuuu/dependabot-merge-queue-lab/pull/162)。PR から約 2 分）
- main 以外のブランチに、`environment: automerge` を指定した job を足します。その job は、ブランチが許可されていないという理由で動きません
- main 以外のブランチに、`GITHUB_TOKEN` で PR を承認する workflow を足します。承認の API は 422 で失敗します

## 運用

鍵の作り直しと、App を外す手順は、このリポジトリでは試していません。
鍵が漏れたときにできることと、リポジトリを増やすときの考え方は、[app-request.md](app-request.md) にあります。

### 鍵の作り直し

1. App の設定画面の Private keys で、新しい鍵を作る
2. 「鍵の登録」のコマンドで、secret を新しい鍵に置き換える
3. 次に自動マージの対象の PR が出たとき、`dependabot-merge` の `merge` の job が成功することを確かめる。この workflow には手動の起動（`workflow_dispatch`）が無い。開いている Dependabot の PR で CI を動かし直すと、この workflow も動く見込み。試していない
4. App の設定画面で、古い鍵を消す

### 一時的に止める

`dependabot-merge` の workflow を無効にします。再開するときは `enable` を使います。

```sh
gh workflow disable dependabot-merge --repo <owner>/<repo>
```

無効にしても、予約済みの auto-merge は残ります。CI が通るとマージされます。
止めるときは、`automerge` ラベルの開いている PR ごとに、予約を外します。この操作は試していません。

```sh
gh pr merge <番号> --disable-auto --repo <owner>/<repo>
```

### App を外す

1. 組織の Settings、GitHub Apps で、App を Uninstall する
2. environment `automerge` の変数と secret を消す

App を外すと、自動マージは止まります。Dependabot の PR へのラベルは、`GITHUB_TOKEN` で続きます。レビューの依頼は、GitHub が CODEOWNERS から付けます。

### 設定を変えられる人

- App の権限と鍵: 組織の所有者と、App の管理者に加えた人です
- environment の secret と、使えるブランチ: リポジトリの管理者です
- 自動マージの判定（`.github/workflows/dependabot-merge.yml`）: main に変更を入れられる人です。変更には、コード所有者のレビューが要ります
