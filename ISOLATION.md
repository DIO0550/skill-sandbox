# Claude Code・Codex を使い捨て環境で実行する

| 使い方 | こんなとき | AI コンテナの実行環境 |
|---|---|---|
| [gVisor を使わない](#gvisor-を使わない) | 手元の Docker Desktop でスキルを試す | Docker の既定ランタイム（通常は `runc`） |
| [gVisor を使う](#gvisor-を使う) | 未検証のコードを扱うので、ホストカーネルへの直接アクセスをさらに減らしたい | 専用 Linux VM の `runsc` を必須にする |

どちらもホストのフォルダを直接共有せず、セッション終了時に作業内容とログイン情報を破棄します。**通信の可否は別に選びます**。AI への接続が不要なら、どちらの環境でも `offline` を選びます。

Mac はターミナル、Windows は PowerShell で、信頼できるチェックアウトのルートから実行します。Python 3.10 以降と、更新済みの Docker Engine 28 以降（Linux コンテナ）が必要です。開発用 Compose の起動や `.env` は不要です。

## gVisor を使わない

Docker Desktop を Linux コンテナで起動します。`docker context ls` で接続先が手元の Docker Desktop であることを確認します。別の VM の準備は不要です。

| 操作 | Mac | Windows |
|---|---|---|
| ログインせずに Claude 用の通信を検査 | `python3 scripts/isolated/run.py claude --check` | `py -3 scripts/isolated/run.py claude --check` |
| Claude Code でスキルを試す | `python3 scripts/isolated/run.py claude --skills` | `py -3 scripts/isolated/run.py claude --skills` |
| Codex でプロジェクトを開く | `python3 scripts/isolated/run.py codex --project` | `py -3 scripts/isolated/run.py codex --project` |
| 通信なしでスキルを調べる | `python3 scripts/isolated/run.py offline --skills` | `py -3 scripts/isolated/run.py offline --skills` |

起動時の `Docker runtime: runc` が通常の目印です。`--gvisor` を省略すると Docker の既定設定に従います。既定が `runsc` の環境では gVisor が使われます。

## gVisor を使う

AI コンテナに [gVisor のシステムコール処理](https://gvisor.dev/docs/architecture_guide/security/) を追加します。Mac・Windows から自分で管理する専用 Linux VM を利用する例です。ファイルと認証情報はその VM に渡ります。ホストのホーム共有と SSH エージェント転送は無効にしてください。

1. **Linux VM 側**で Docker Engine に [gVisor を導入](https://gvisor.dev/docs/user_guide/install/)し、[Docker 用ランタイム](https://gvisor.dev/docs/user_guide/quick_start/docker/)として `runsc` を登録します。
2. **Mac・Windows 側**で VM に SSH 接続できることを確認します。初回だけ、次の例の `user@vm.example.com` を実際の接続先に置き換えて [Docker context](https://docs.docker.com/engine/security/protect-access/) を作ります。

   ```sh
   docker context create skill-vm --docker "host=ssh://user@vm.example.com"
   ```

3. 新しいターミナルを開き、リポジトリのルートで下表の「接続先を選択」を実行します。`docker context show` が `skill-vm`、`docker info --format '{{json .Runtimes}}'` に `runsc` があることを確認します。このターミナルでは以降の Docker 操作が VM に向くため、作業後は閉じてください。

| 操作 | Mac | Windows |
|---|---|---|
| このターミナルの接続先を選択 | `export DOCKER_CONTEXT=skill-vm` | `$env:DOCKER_CONTEXT='skill-vm'` |
| ログインせずに Claude 用の通信を検査 | `python3 scripts/isolated/run.py claude --gvisor --check` | `py -3 scripts/isolated/run.py claude --gvisor --check` |
| Claude Code でスキルを試す | `python3 scripts/isolated/run.py claude --gvisor --skills` | `py -3 scripts/isolated/run.py claude --gvisor --skills` |
| Codex でプロジェクトを開く | `python3 scripts/isolated/run.py codex --gvisor --project` | `py -3 scripts/isolated/run.py codex --gvisor --project` |
| 通信なしでスキルを調べる | `python3 scripts/isolated/run.py offline --gvisor --skills` | `py -3 scripts/isolated/run.py offline --gvisor --skills` |

`Docker runtime: runsc` と `Isolation checks passed` を確認します。`--gvisor` 指定時に `runsc` が未登録、または実際のランタイムが異なる場合は起動を中止します。通常の Docker への自動切り替えはありません。

VM 内で直接実行する場合は VM にも Python とリポジトリを用意し、接続先の切り替えを省いて Mac 列の `python3` コマンドを使います。

## 両方に共通する起動後の流れ

1. 初回は開発モードと同じ Dockerfile からイメージをビルドします。ビルドには通信が必要です。各コマンドに `--check` を付けるとログインせずに検査と取り込みを行って終了します。検査に失敗するとシェルは開きません。
2. `offline` はログインせずにシェルを開きます。`claude` と `codex` は入力ファイルを展開する前に、それぞれ `claude auth login` と `codex login --device-auth` を実行します。自分が開始した認証だけをホスト側のブラウザで承認します。Codex はデバイスコード認証の許可が必要です。
3. 指定した入力の展開後、シェルで `claude` または `codex` を起動します。CLI の承認確認を有効に保ちます。シェルを `exit` で終了すると作業結果・設定・認証ファイルは破棄されます。セッションは最長 2 時間です。ホストへ自動的に書き戻しません。

## 持ち込むものを絞る

- 既定は空です。`--project` は `workspace/project` から `/workspace` に、`--skills` は `workspace/skills` から Claude と Codex のスキル置き場にコピーします。両方指定できます。
- 合計 64 MiB・4096 ファイルまで。ドットで始まる項目、`node_modules`、`venv`、`__pycache__`、`target`、`dist` は除外します。リンクや典型的な鍵ファイルを検出すると中止します。**ファイル本文の秘密情報は検出しません**。取り込み中は信頼できないプロセスから入力を変更できないようにし、必要なファイルだけを専用フォルダに置いてください。
- ホストのホーム、SSH エージェント、Docker ソケット、既存の認証ボリューム、VS Code 拡張を共有しません。開発用の設定やホスト上の API キーも引き継ぎません。

## 通信と権限の境界

| モード | 外部への経路 | 書き込み |
|---|---|---|
| 引数なし・offline | Docker の `none`。外部 AI は使えません | 一時領域のみ |
| claude | 専用 Squid 経由で api.anthropic.com、claude.ai、claude.com、platform.claude.com の 443 | 同上 |
| codex | 専用 Squid 経由で auth.openai.com、chatgpt.com の 443 | 同上 |
| 従来の開発用 Compose | firewall と開発用の許可リスト経由。GitHub 等も許可 | ホストの 2 フォルダと永続設定に書き込み可能 |

専用ネットワークには AI とプロキシだけを接続します。内部ブリッジにホストの IP を付けない [isolated モード](https://docs.docker.com/engine/network/port-publishing/#gateway-modes) を使い、外部用ネットワークはプロキシだけに付けます。プロキシは CONNECT と TLS の接続先名を検査します。許可していない名前の DNS 解決、平文 HTTP、プライベート IP 宛てを制限します。ホストへのポート公開はありません。

AI は UID/GID 1000、全 capability 削除、権限昇格禁止、読み取り専用ルート、2 CPU・4 GiB・512 PID です。作業領域、ホーム、一時ファイルに上限付きの tmpfs を使います。`noexec` のため作成したバイナリの直接実行は制限されます。インタプリタによる実行は可能です。パッケージ取得、拡張機能、リモート操作などを前提にした開発モードの機能は制限されます。

gVisor は [独自のネットワークスタック](https://gvisor.dev/docs/architecture_guide/networking/) を使います。開発用の `network_mode: service:firewall` に依存せず、隔離モードでは外側のブリッジで経路を制限します。

## 残るリスク

- サブスク認証では、同じユーザーで実行されるコードからログイン情報を読み取れる可能性があります。許可先への情報送信、アカウント操作、利用枠の消費も防げません。機密データを入れず、信頼できないコード単体のテストには offline を選んでください。終了時のファイル破棄はサービス側のセッション失効を保証しません。
- TLS の内容や送信先アカウントは検査しません。悪意のある出力、プロンプトインジェクション、Docker やカーネルの脆弱性に対して完全な保護はありません。Docker 管理権限を持つ他ユーザーや、ビルド中の配布元・インストーラーも信頼境界に含まれます。offline でもイメージのビルドには通信が必要です。
- 起動元の強制終了時は `docker ps -a --filter label=skill-sandbox.isolated=true` と `docker network ls --filter name=skill-once-` を確認します。残っていれば、起動時に表示された該当セッションのコンテナだけを `docker rm -f` で、続いてそのネットワークだけを `docker network rm` で削除してください。
