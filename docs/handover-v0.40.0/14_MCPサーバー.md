# 14 MCP サーバー（`scripts/mcp.py`）

`plugins/agent-coordinator/scripts/mcp.py` は、スレッドの操作（`scripts/thread.py` のコマンド）を、MCP の道具として出すサーバーです（stdio）。道具は 12 個で、`thread.py` のコマンドと、同じ名前で 1 対 1 に対応します。道具が呼ばれると、`thread.py` を、会話の作業フォルダで実行し、その出力を返します。スレッドの操作の中身は [06_スレッドのコマンド.md](06_スレッドのコマンド.md) が持ち、このサーバーは引数の変換と実行だけをします。

承認画面の Skill の MCP サーバー（[04_承認画面.md](04_承認画面.md)）とは別の物で、コードも共有しません。

## 1. このサーバーを設けた理由と、道具 `wait` を使う相手

| 決めたこと | 理由 |
|---|---|
| `thread.py` を、MCP の道具でも呼べるようにする | Codex は、シェルのコマンドをサンドボックスの中で実行するので、スレッドを扱う `thread.py` が動かない。MCP のサーバーは、サンドボックスの外で動く |
| 道具 `wait` に、時間の上限を付ける | Codex は、道具の呼び出しを 300 秒で打ち切る（Codex 0.179.0 の実測）。1 回の既定を、それより短い 240 秒にし、続きはもう一度呼んでもらう |
| Claude Code のコーディネーターは、道具 `wait` を使わない | Claude Code の見張り（止まったら知らせが来る）は、`thread.py wait` を `Monitor` で動かす |
| MCP のやり取りを、公式の MCP Python SDK に任せる | JSON-RPC、プロトコルの版の合わせ方、stdio の文字コードを、手で書かないため。道具の説明と引数の形は手で書き、SDK の型ヒントからの推し量りは使わない（低レベルの `Server` を使う） |
| SDK を、`build_server` と `serve` の中でだけ読む | 道具の部分の試験が、SDK の無い環境でも動くため。モジュールを読み込んだだけでは、SDK を読まず、`sys.path` から何も外さない |

## 2. ファイルの先頭：依存の宣言と、読み込む物

ファイルの実行の権限は付けません（git のモードは 100644）。`uv run` が Python に渡すためです。

1 行目は `#!/usr/bin/env python3`。その次の行から、PEP 723 の形（種類は `script`）で、依存を宣言します。`#` と半角の空白で始まるコメントが 4 行で、間に空の行を入れません。

| 行 | 中身（`#` と空白の後ろ） |
|---|---|
| 1 | 始まりの印。`///`、空白、`script` |
| 2 | 項目 `requires-python`。値は文字列 `>=3.11` |
| 3 | 項目 `dependencies`。値は配列で、要素は文字列 `mcp>=2.4,<3` の 1 つだけ。配列は、改行せずに 1 行で書く |
| 4 | 終わりの印。`///` |

2 行目と 3 行目は、TOML の書き方です（項目の名前、前後に空白のある等号、値。文字列は二重引用符で囲む）。`uv run` がこれを読み、SDK（パッケージ `mcp` の 2.4 以上 3 未満）を入れた環境で、このファイルを動かします。

その後ろに、モジュールの説明の文字列と、次の読み込みが続きます。

| 順 | すること |
|---|---|
| 1 | 標準ライブラリの `os`・`pathlib`・`subprocess`・`sys`・`tempfile` を、モジュールの名前のまま読む（試験が、このモジュールの `os` を通して、環境変数と作業フォルダを見る） |
| 2 | プラグインの `hooks` のフォルダ（このファイルの絶対パスの、親の親の下の `hooks`）を、`sys.path` の先頭に足す |
| 3 | `role`（`hooks/role.py`）を、モジュールの名前のまま読む（試験が、このモジュールの `role` の `remember` と `start_sweep` を差し替える） |

SDK と、SDK と一緒に入る `anyio` は、ここでは読みません（9 章から 11 章）。試験は、このファイルを `coordinator_mcp` という別の名前のモジュールとして読み込みます。

## 3. 起動のしかた

`uv run <プラグインのフォルダ>/scripts/mcp.py` で起動します。登録は、Claude Code 用の `.mcp.json` と、Codex 用の `mcp.json` の 2 つのファイルで行います。どちらも、サーバーの名前は `agent-coordinator`、コマンドは `uv`、引数は `run` とこのファイルのパスです。パスの先頭は、Claude Code が `${CLAUDE_PLUGIN_ROOT}`、Codex が `${PLUGIN_ROOT}` です（2 つのファイルの全部のキーは [08_データ仕様.md](08_データ仕様.md)）。環境変数も作業フォルダも指定しません。サーバーが会話の作業フォルダで起きるとは限らないので、作業フォルダは、呼び出しごとに 7 章の `folder` で決めます。

## 4. モジュールの直下の名前の一覧

| 名前 | 引数（既定値） | 戻り値 |
|---|---|---|
| `spec` | `description`、`properties`（`None`）、`required`（空の組） | 道具 1 つの定義の辞書 |
| `command` | `name`、`a`、`on_codex`（偽） | （`thread.py` の引数のリスト、足す環境変数の辞書）の組。作れないときは、（理由の文、環境変数の辞書）の組 |
| `session_env` | `meta` | 足す環境変数の辞書 |
| `folder` | `meta`、`env`（`None`） | 作業フォルダのパス（文字列） |
| `call` | `name`、`arguments`、`meta`、`run`（`subprocess.run`） | 道具の返事の辞書 |
| `failure` | `text` | 失敗の返事の辞書 |
| `load_sdk` | 無し | 無し。読めなければ `ImportError` |
| `sdk_available` | 無し | SDK を読めれば真、読めなければ偽 |
| `build_server` | 無し | SDK の `Server` |
| `serve` | 無し | 0（やり取りが終わったとき） |

| 定数 | 値 |
|---|---|
| `THREAD` | このファイルと同じフォルダの `thread.py` の絶対パス（`pathlib.Path`） |
| `WAIT_SECONDS` | 240。道具 `wait` が、1 回の呼び出しで待つ秒数の既定 |
| `NAME` | 引数 `name` の形。`type` は `string`、`description` は `スレッドの名前（小文字の英数字とハイフン）` |
| `TEXT` | 文字列の引数の、もとの形。`type` が `string` だけ |
| `TOOLS` | 道具の名前から、定義（`spec` の戻り値）への辞書。並びは 5 章の表の順で、道具の一覧もこの順で返す |

## 5. `TOOLS`：道具 12 個の説明と引数

### `spec`：道具 1 つの定義を作る

戻り値は、キー `description`（説明の文）と `inputSchema` の辞書です。`inputSchema` は、キー `type`（値は `object`）、`properties`（渡された辞書。無ければ空の辞書）、`required`（渡された名前のリスト。無ければ空のリスト）を持ちます。引数の無い道具も、空の `properties` と空の `required` を持ちます。ほかのキー（`additionalProperties` など）は付けません。

### 道具の説明の文

| 順 | 道具 | 説明（`description`） | 必須の引数（`required`、この順） |
|---|---|---|---|
| 1 | `start` | `スレッドを立てる` | `name`、`request` |
| 2 | `resume` | `止まっているスレッドに、続きを頼む` | `name`、`request` |
| 3 | `follow` | `続きの頼み方を 1 行で返す（先頭の語：start ・ wait ・ send ・ resume ・ new）` | `name` |
| 4 | `list` | `このリポジトリのスレッドの一覧（名前 ・ 状態 ・ PR ・ 報告のファイルなど）を返す` | 無し |
| 5 | `wait` | `スレッドが止まるのを待ち、「<名前> <状態>」を返す。seconds を過ぎても動いていれば「<名前> working」を返すので、もう一度呼ぶ` | `name` |
| 6 | `merge` | `承認 ・ 食い違い ・ チェックを確かめて、スレッドの PR をマージする` | `name` |
| 7 | `end` | `スレッドを片づける` | `name` |
| 8 | `accept` | `利用者の指摘を受け入れの一覧に足す（note）か、その番号の指摘を確かめ済みにして（done）、一覧の全部を返す` | `name` |
| 9 | `events` | `このリポジトリの記録の新しい順の件数を、古い順に返す` | 無し |
| 10 | `cost` | `スレッドごとの実績（置き場所 ・ トークン ・ 費用の目安 ・ PR ・ 受け入れの指摘）を返す` | 無し |
| 11 | `sweep` | `PR が MERGED か CLOSED のスレッドを片づける` | 無し |
| 12 | `keypoints` | `プロジェクトの要点を返す。text を渡すと、要点をその全文に置き換える` | 無し |

道具 `wait` の説明の `<名前>` と `<状態>` は、埋め込む値ではなく、この字のままです。

### 道具の引数の形

引数を持つ道具だけを、`properties` の順に並べます。`name` は、どの道具でも定数 `NAME` をそのまま使います（表では「`NAME`」と書く）。ほかの引数のキーは、表の「型」「ほかの制約」「説明」の順に並べます。

| 道具 | 引数 | 型（`type`） | ほかの制約 | 説明（`description`） |
|---|---|---|---|---|
| `start` | `name` | `NAME` | 無し | `NAME` |
| `start` | `request` | `string` | 無し | `依頼文` |
| `start` | `model` | `string` | 無し | `モデルの名前。渡さなければ、置き場所の既定のモデル` |
| `start` | `agent` | `string` | 無し | `Claude Code のスレッドの Agent の名前（既定は agent-coordinator:thread）。Codex のスレッドには渡さない` |
| `start` | `place` | `string` | `enum` は、順に `claude`、`codex`、`codex-cloud` | `スレッドの置き場所。渡さなければ、今のコーディングエージェント` |
| `resume` | `name` | `NAME` | 無し | `NAME` |
| `resume` | `request` | `string` | 無し | `続きの依頼` |
| `follow` | `name` | `NAME` | 無し | `NAME` |
| `wait` | `name` | `NAME` | 無し | `NAME` |
| `wait` | `seconds` | `integer` | `minimum` は 1 | `待つ長さ（秒）。既定は 240`（数字は `WAIT_SECONDS` を埋め込む） |
| `merge` | `name` | `NAME` | 無し | `NAME` |
| `merge` | `approved` | `boolean` | 無し | `人の承認が要る PR を、利用者が承認したあとに true` |
| `end` | `name` | `NAME` | 無し | `NAME` |
| `accept` | `name` | `NAME` | 無し | `NAME` |
| `accept` | `note` | `string` | 無し | `足す指摘` |
| `accept` | `done` | `integer` | `minimum` は 0 | `確かめ済みにする指摘の番号` |
| `events` | `count` | `integer` | `minimum` は 1 | `件数。既定は 30` |
| `keypoints` | `text` | `string` | 無し | `新しい要点の全文` |

`events` の既定の 30 は、`thread.py` が持つ値です。

## 6. `command`：道具の引数を、`thread.py` の引数と環境変数に変える

`a` は道具の引数の辞書、`on_codex` は、Codex の会話からの呼び出しかどうかです。

| 道具 | `thread.py` の引数（この順） |
|---|---|
| `start` | `start`、`name` の値、Agent、`model` の値（無いか空なら `default`）、`request` の値 |
| `resume` | `resume`、`name` の値、`request` の値 |
| `follow`、`end` | 道具の名前、`name` の値 |
| `wait` | `wait`、`name` の値、`seconds` の値（無いか 0 なら `WAIT_SECONDS`）を整数にして文字列にした物 |
| `merge` | `merge`、`name` の値。`approved` が真のときだけ、後ろに `--approved` |
| `accept` | `note` があれば、`accept`、`name` の値、`note` の値。`done` があれば、`accept`、`name` の値、`--done`、`done` の値を整数にして文字列にした物（0 も渡す） |
| `events` | `events`。`count` があって 0 でないときだけ、後ろに、整数にして文字列にした物 |
| `list`、`cost`、`sweep`、`keypoints` | 道具の名前だけ（`keypoints` の `text` は、8 章の `call` が扱う） |

`start` の Agent と環境変数は、次のように決めます。Agent を使うのは、Claude Code のスレッドだけだからです。

| 条件 | Agent の引数 | 足す環境変数 |
|---|---|---|
| `place` が `claude` | `agent` の値（無いか空なら `agent-coordinator:thread`） | `AGENT_COORDINATOR_TOOL` に `claude` |
| `place` が、ほかの値 | `-`（`agent` を渡されても使わない） | `AGENT_COORDINATOR_TOOL` に `place` の値 |
| `place` が無いか空で、`on_codex` が偽 | `agent` の値（無いか空なら `agent-coordinator:thread`） | 無し |
| `place` が無いか空で、`on_codex` が真 | `-` | 無し（置き場所は、`thread.py` が `CODEX_THREAD_ID` を見て `codex` に決める） |

`accept` で、`note` と `done` の両方があるときと、どちらも無いときは、引数のリストの代わりに、理由の文 `note か done の、どちらか 1 つを渡す` を返します。あるかどうかは、値ではなく、キーがあるかで見ます。ほかの道具では、環境変数は空の辞書です。

## 7. Codex の会話の見分けと、作業フォルダの決め方

`meta` は、道具の呼び出しに付いた `_meta` の辞書です（無ければ `None`）。

### `session_env`：Codex の会話の id を、環境変数にする

次の 3 つを全部満たすとき、キー `CODEX_THREAD_ID`、値 `threadId` の値の辞書を返します。ほかは、空の辞書を返します。

- `meta` が辞書
- `meta` に、キー `x-codex-turn-metadata` がある（値は何でもよい）
- `meta` の `threadId` が文字列

この辞書が空でないことを、Codex の会話からの呼び出しの印にします。`threadId` があっても、`x-codex-turn-metadata` が無ければ、Codex とみなしません。`thread.py` は、この環境変数で、スレッドの置き場所の既定を `codex` にします。

### `folder`：`thread.py` を実行するフォルダを決める

`env` が `None` なら、`os.environ` を使います。上から順に見ます。

| 順 | 条件 | 返す物 |
|---|---|---|
| 1 | `meta` が辞書で、`x-codex-turn-metadata` の値が辞書。その中の `workspaces` が、空でない辞書 | `workspaces` の最初のキー（Codex が伝える、会話の作業フォルダ） |
| 2 | 同じく `x-codex-turn-metadata` の値が辞書だが、`workspaces` が無い、空、または辞書でない | サーバーの作業フォルダ（`os.getcwd()`）。このときは、`CLAUDE_PROJECT_DIR` を見ない |
| 3 | `env` の `CLAUDE_PROJECT_DIR` が空でない | その値（Claude Code が伝える、会話の作業フォルダ） |
| 4 | どれでもない | サーバーの作業フォルダ（`os.getcwd()`） |

## 8. `call`：道具を 1 回実行して、返事を作る

`run` は、`subprocess.run` と同じ呼び方の物です（試験が差し替える）。`name` が `TOOLS` にあることは、呼ぶ側（10 章）が確かめています。

1. その道具の必須の引数のうち、`arguments` にキーが無い物を、`required` の順に集める。あれば、`failure` で `引数 <名前> が無い` を返す（2 つ以上なら `, ` でつなぐ。例：`引数 name, request が無い`）。SDK の低レベルの `Server` は、引数を確かめないため。
2. `session_env` で、Codex の会話かを見る。
3. `command` で、`thread.py` の引数と環境変数を作る。理由の文が返ったら、`failure` で返す。
4. 道具が `keypoints` で、`arguments` に `text` があれば、一時ファイルを作り、`text` の値をそのまま書いて閉じる。文字コードは UTF-8、名前の末尾は `.md`、閉じても消えない指定（`tempfile.NamedTemporaryFile` の `delete` が偽）。改行の扱いは指定しない（既定のまま）。`thread.py` の引数は、`keypoints` と、このファイルのパスの 2 つにする。`thread.py` が、要点の全文をファイルで受け取るため。
5. Codex の会話なら、`role.remember` に会話の id だけを渡し、その会話をコーディネーターとして記録する。真が返ったら（新しく記録したとき）、`role.start_sweep` に、`folder(meta)` と会話の id を渡し、終わったスレッドの片づけを、待たずに始める（12 章）。
6. `run` に、今の Python（`sys.executable`）、`THREAD` のパス、3（か 4）の引数を、この順に並べた 1 つのリストを渡して実行する（シェルは通さない）。ほかの指定は、次の表のとおり。
7. 4 から 6 の途中の `OSError` は、`failure` で `thread.py を実行できない（<例外の文>）` を返す。
8. 4 で作った一時ファイルは、成功しても失敗しても、最後に消す（もう無くてもよい）。
9. 標準出力の後ろに標準エラーをつなぎ、前後の空白を除く。空なら `（出力は無い）` にする。
10. 返事の辞書を返す。キー `content` は、要素 1 つのリストで、要素は `type` が `text`、`text` が 9 の文の辞書。キー `isError` は、終了コードが 0 でなければ真。

| `run` に渡す指定 | 値 |
|---|---|
| `cwd` | `folder(meta)` |
| `env` | サーバーの環境変数に、`session_env` の辞書、`command` の環境変数を、この順で重ねた物（後ろが勝つ） |
| `stdin` | `subprocess.DEVNULL` |
| `capture_output`、`text` | 真 |
| `encoding`、`errors` | `utf-8`、`replace` |

`text=True` と `encoding=` は、ソースの同じ 1 行に書きます（`tests/test_utf8_io.py` が確かめる）。時間の上限は付けません。`thread.py` が出す文（引数の誤りのときの使い方の一覧も）は、そのまま返事の `text` になります。

### `failure`：失敗の返事を作る

`content` が、`type` が `text`、`text` が渡された文の辞書 1 つのリスト、`isError` が真の辞書を返します。

### 引数の値の誤りの扱い

`inputSchema` の `type`・`enum`・`minimum` は、モデルに伝えるための物で、このサーバーも SDK も、値を確かめません。

| 渡された値 | 起きること |
|---|---|
| 道具に無い引数 | 無視する |
| `place` が `enum` に無い値 | `AGENT_COORDINATOR_TOOL` にそのまま入り、`thread.py` が無いのと同じに扱う（`CODEX_THREAD_ID` があれば `codex`、無ければ `claude`）。Agent の引数は `-` になる |
| `seconds`・`count`・`done` が負の数 | `thread.py` が、使い方の一覧を出して終了コード 1 で終わるので、`isError` が真の返事になる |
| `seconds`・`count`・`done` が、整数に直せない | `command` の例外がそのまま上がり、SDK が JSON-RPC のエラー（番号 -32603、文 `Internal server error`）にして返す。サーバーは動き続ける |

## 9. `load_sdk`：ファイル名 `mcp.py` と、SDK のパッケージ名 `mcp` の衝突を避けて読む

このファイルの名前は、SDK のパッケージの名前と同じです。`mcp.py` のあるフォルダが `sys.path` にあると（`scripts` のファイルを直に動かすと、先頭に入る）、SDK でなく、このファイルが読まれます。そこで、次の順で読みます。

1. `sys.modules` の `mcp` が、パッケージなら（属性 `__path__` があれば）、SDK がもう読まれているので、何もせずに戻る。
2. ほかの `mcp`（このファイルなど）が `sys.modules` に入っていれば、外す。
3. `sys.path` の写しを取っておく。
4. `sys.path` を、新しいリストに替えずに、中身だけを、`mcp.py` というファイルが直下にあるフォルダを除いた物に入れ替える。空文字の要素は、今のフォルダとして調べる。
5. SDK の `mcp.server.stdio` と `mcp.types` を読む。
6. 読めても読めなくても、`sys.path` の中身を 3 の写しに戻す。読んだ後は、SDK の中の読み込みは、SDK のパッケージから探すので、戻してよい。

読めなければ、`ImportError` がそのまま上がります。`sys.path` からフォルダを外すのは、この関数の中だけで、モジュールを読み込んだときには外しません。ほかの試験が `scripts` を `sys.path` に足していても、SDK の無い環境でも、試験の読み込みが落ちないようにするためです。

### `sdk_available`：SDK を読めるか

`load_sdk` を呼び、`ImportError` なら偽、ほかは真を返します。試験は、これが偽のとき、MCP のやり取りの試験を飛ばします。

## 10. `build_server`：道具の一覧から、SDK の低レベルの `Server` を組み立てる

1. `load_sdk` を呼ぶ。`mcp` の読み込みより先に呼ぶ（このファイルでなく、SDK を読むため）。
2. `anyio` の `to_thread`、`mcp` の `MCPError`、`mcp.server` の `Server`、`mcp.types` の `INVALID_PARAMS`・`CallToolResult`・`ListToolsResult`・`Tool` を読む。
3. `TOOLS` の順に、`name` と、定義の `description`・`inputSchema` を合わせた辞書を、`Tool` の `model_validate` で `Tool` にする。手で書いた説明と `inputSchema` が、そのまま出る。
4. 道具の一覧の処理と、道具の呼び出しの処理（どちらも非同期で、引数は `ctx` と `params` の 2 つ）を作る。
5. `Server` を、名前 `agent-coordinator`、`version` は文字列 `1`、`on_list_tools` に一覧の処理、`on_call_tool` に呼び出しの処理を渡して作り、返す。プロトコルの版と、サーバーのできること（道具だけ）は、SDK が決める。

一覧の処理は、3 で作ったリストを、`ListToolsResult` の `tools` に入れて返します。

呼び出しの処理は、次の順です。

1. `params.name` が `TOOLS` に無ければ、`MCPError` を上げる。`code` は `INVALID_PARAMS`（-32602）、`message` は `道具 <名前> は無い`。`<名前>` は、Python の `repr` の形（引用符が付く。例：`道具 'nope' は無い`）。`isError` の返事ではなく、JSON-RPC のエラーになる。
2. `params.meta` が空でなければ、辞書に直して `meta` にする。空なら `None`。
3. `call` を、道具の名前、引数（`None` なら空の辞書）、`meta` の 3 つで、`to_thread.run_sync` を使って別のスレッド（OS のスレッド）で動かす。`call` は、呼び出しのたびに、モジュールの直下の名前として探す（試験が差し替える）。
4. 戻り値の辞書を、`CallToolResult` の `model_validate` で直して返す。

別のスレッドで動かすのは、`call` が、`thread.py` の終わりを待つ同期の処理だからです。そのまま呼ぶと、道具 `wait` が待つ間（既定で 240 秒）、ほかの道具の呼び出しに答えられません。同時に動かす数は、`anyio` の既定のままにし、1 件ずつにはしません。

## 11. `serve` と起動の入口：標準入出力で、終わるまで動かす

`serve` は、次の順です。

1. `build_server` で `Server` を作る。SDK もここで読むので、次の読み込みより先に行う。
2. `anyio` と、`mcp.server.stdio` の `stdio_server` を読む。
3. `anyio.run` で、非同期の処理を動かす。`stdio_server` を開いて、読みと書きの 2 つの口を受け取り、`Server` の `run` に、2 つの口と、`Server` の `create_initialization_options` の戻り値を渡して、終わるまで待つ。
4. 0 を返す。標準入力が閉じると、終わる。

標準入出力の JSON は、SDK が UTF-8 で読み書きします（Windows の既定の cp932 によらない）。

ファイルを直に動かしたときだけ、`hooks` の `utf8` を読み、`utf8.use()` で標準エラーなどを UTF-8 にしてから（[05_フック.md](05_フック.md)）、`serve` の戻り値を終了コードにして終わります。起動の引数は見ません。

## 12. Codex のコーディネーターの記録と、片づけの始め方

`role.remember` と `role.start_sweep` の作り（記録のファイル、印のファイル）は、[05_フック.md](05_フック.md) が持ちます。ここには、このサーバーから見たふるまいだけを書きます。

| 呼ぶ物 | このサーバーから見たふるまい |
|---|---|
| `role.remember(<会話の id>)` | その会話を、コーディネーターとして記録する。新しく記録したら真。もう記録した会話、スレッドとして記録した会話、空の id、書けなかったときは偽 |
| `role.start_sweep(<作業フォルダ>, <会話の id>)` | `thread.py sweep` を、そのフォルダで、待たずに始める。会話ごとに 1 回だけで、失敗しても、道具の実行を止めない |

- Codex には、役割を伝える `agent_type` が無いので、「スレッドを扱う会話が、コーディネーター」とみなします。Bash のフックが、`thread.py` を呼ぶコマンドを見て行うことと、同じです。
- 片づけを始めるのは、`remember` が真を返した呼び出しだけです。2 回目からの道具の呼び出しでは、始めません。
- 始めるのは、頼まれた `thread.py` のコマンドを実行する前です。
- Codex でない呼び出しでは、どちらも呼びません。Claude Code の片づけは、フック `sweep_on_start.py` が、会話の始まりに行います。
