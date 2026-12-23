# Claude Code・Codex を使い捨て環境で実行する

Mac はターミナル、Windows は PowerShell でリポジトリのルートに移動します。Docker Desktop は **Linux コンテナ** に設定してください。更新済みの Docker Engine 28 以降と Python 3.10 以降を使います。現在の Docker context が自分の管理する Docker Engine を指していることを確認してください。外部の Engine を指定するとファイルも認証情報もそのマシンに渡ります。

| 用途 | macOS | Windows |
|---|---|---|
| 通信なしでシェルを開く | `python3 scripts/isolated/run.py` | `py -3 scripts/isolated/run.py` |
| Claude Code のサブスク | `python3 scripts/isolated/run.py claude --skills` | `py -3 scripts/isolated/run.py claude --skills` |
| ChatGPT のサブスクで Codex | `python3 scripts/isolated/run.py codex --project` | `py -3 scripts/isolated/run.py codex --project` |

1. 信頼できるチェックアウトから起動します。初回は開発モードと同じ Dockerfile からイメージをビルドします。既存の Compose の起動や `.env` は不要です。
2. 表のコマンドに `--check` を付けると、ログインせずに通信・権限・ファイル取り込みを検査して終了します。失敗時はシェルを開きません。
3. 通常の起動では、検査後の空の作業環境で `claude auth login` または `codex login --device-auth` が始まります。自分が開始した認証だけをホスト側のブラウザで承認します。Codex はアカウントや組織でデバイスコード認証が許可されている必要があります。
4. 認証後に指定した入力を展開します。シェルで `claude` または `codex` を起動します。CLI の承認確認を有効に保ちます。シェルを `exit` で終了すると作業結果・設定・認証ファイルは破棄されます。セッションは最長 2 時間です。ホストへ自動的に書き戻しません。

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

### gVisor を必須にする場合

Mac・Windows から、信頼できる専用 Linux VM に Docker Engine と [gVisor](https://gvisor.dev/docs/user_guide/quick_start/docker/) を導入し、その VM 上で実行するか SSH の Docker context を使います。ホーム共有や SSH agent 転送を避けてください。管理者が登録した `runsc` を確認してから、表のコマンドに `--gvisor` を追加します。未登録時は停止します。指定がない場合は Docker の既定ランタイムです。Docker Desktop 単体に gVisor が入っていることは前提にしません。

gVisor は [独自のネットワークスタック](https://gvisor.dev/docs/architecture_guide/networking/) を使います。開発用の `network_mode: service:firewall` に依存せず、隔離モードでは外側のブリッジで経路を制限します。導入後は各モードで `--gvisor --check` を実行します。

## 残るリスク

- サブスク認証では、同じユーザーで実行されるコードからログイン情報を読み取れる可能性があります。許可先への情報送信、アカウント操作、利用枠の消費も防げません。機密データを入れず、信頼できないコード単体のテストには offline を選んでください。終了時のファイル破棄はサービス側のセッション失効を保証しません。
- TLS の内容や送信先アカウントは検査しません。悪意のある出力、プロンプトインジェクション、Docker やカーネルの脆弱性に対して完全な保護はありません。Docker 管理権限を持つ他ユーザーや、ビルド中の配布元・インストーラーも信頼境界に含まれます。offline でもイメージのビルドには通信が必要です。
- 起動元の強制終了時は `docker ps -a --filter label=skill-sandbox.isolated=true` と `docker network ls --filter name=skill-once-` を確認します。残っていれば、起動時に表示された該当セッションのコンテナだけを `docker rm -f` で、続いてそのネットワークだけを `docker network rm` で削除してください。
