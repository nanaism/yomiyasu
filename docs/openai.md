# ChatGPT と Codex で使う

## 既存のルールをそのまま配布する

このリポジトリはすでに Agent Skills 形式です。入口は
`skills/yomiyasu/SKILL.md`、参照資料と検査ツールは同じフォルダの
`references/` と `scripts/` にあります。ChatGPT 専用の文章ルールは作りません。

次のコマンドで、既存のファイルを変更せずに2種類の ZIP を作ります。
Python 3.9 以上で動き、追加ライブラリとネットワーク接続は不要です。
出力先は `skills/` の外に指定してください。

```bash
python3 scripts/package_openai.py --output /tmp/yomiyasu-packages
```

| ファイル | 内容と用途 |
| --- | --- |
| `yomiyasu-plugin.zip` | Agent Plugins 1.0 の `plugin.json` と `skills/yomiyasu/`。ChatGPT・Codex向けのスキルだけのプラグイン |
| `yomiyasu-skill.zip` | `yomiyasu/SKILL.md` と補助ファイル。単体スキルのアップロード、Codex の `.agents/skills/` への配置 |

プラグインの名前・版・説明・作者・URL・ライセンスは、既存の
`.claude-plugin/plugin.json` から生成します。配布用マニフェストを別に手で保守する必要はありません。
`SKILL.md` と補助ファイルはバイト単位でそのまま同梱します。
既存のルートの `references/`・配布対象スクリプト・ライセンスと配布フォルダが
食い違う場合は生成を止めます。資料の既存の同期方法と CI の比較はそのままです。
元ファイルを更新したら ZIP を作り直してください。インストール済みの写しは自動更新されません。

## ChatGPT

2026年12月7日に確認した公式資料では、プラグインにスキルだけを含める構成と、
ChatGPT の Chat・Work、および Codex で共通のプラグインを使う構成が案内されています。
[プラグインの公式ガイド](https://learn.chatgpt.com/docs/plugins)

完成した `yomiyasu-plugin.zip` を、プラグイン作成機能に渡して非公開プラグインとして保存します。
例えば、プラグイン作成機能のある Work のチャットで ZIP を添付して、
「この ZIP を非公開プラグインとして保存して」と依頼できます。
保存後は Plugins で詳細を開いてインストールし、新しいチャットで使います。
この ZIP は公開ディレクトリへの掲載申請を行うものではありません。
[パッケージの公式仕様](https://developers.openai.com/plugins/build/plugins)

単体スキルのアップロードが利用できるアカウントでは、Plugins → Skills → Add →
Upload from your computer で `yomiyasu-skill.zip` を指定できます。
公式ヘルプの単体スキルの対象は Business・Enterprise・Healthcare・Edu です。
プラグインディレクトリは各プランで提供されますが、個々のプラグインの利用は
プラン、ワークスペース、権限、地域、含まれる機能によって異なります。
個人向けアカウントでの ZIP 保存・インストールまでを、一律に利用可能とはしていません。
[Skills の対象とアップロード](https://help.openai.com/en/articles/20001066-skills-in-chatgpt)、
[Plugins の利用条件](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt)

インストール後、`@` の候補から実際に表示されたスキルを選ぶか、名前を含めて依頼します。

```text
yomiyasu で、この原稿を推敲してください。
yomiyasu で、添付した資料をもとにニュースリリースを書いてください。
```

既存の description は、名前を出した依頼か、スキルによる日本語の推敲をはっきり頼んだ場合に
用途を限定しています。名前なしの「記事を書いて」には自動適用しません。
毎回使うには、その範囲をカスタム指示などで指定してください。
プラグインに入れたことだけでは、すべての依頼への自動適用は保証されません。

Python を使えない画面では、既存の `SKILL.md` に従い読み比べて点検し、
実行できなかった検査を報告します。`yomiyasu-check: not_run reason=no_python` は
スクリプトの実行を完了したことにはなりません。`allowed-tools` はホストによって対応が異なり、
`${CLAUDE_SKILL_DIR}` が展開されなければ、既存の指示どおりスキルフォルダの絶対パスに置き換えます。
パッケージは実行環境や権限を追加しません。

## Codex

単体で使うには、`yomiyasu-skill.zip` を解凍して、作業リポジトリの
`.agents/skills/yomiyasu/SKILL.md` という配置にします。
`$yomiyasu` と名前を出して呼べます。プラグインから呼ぶ場合は、一覧に表示された名前を使います。
IDE 拡張ではプラグインが使えないため、単体スキルとして配置します。
[スキルの配置と呼び出し](https://learn.chatgpt.com/docs/build-skills)、
[プラグインの対応画面](https://learn.chatgpt.com/docs/plugins)

これまでの入れ方や更新手順は [README](../README.md#インストール) と
[利用方法](./usage.md#codex-で使うリポジトリに置いたとき) を参照してください。
単体スキルとプラグインの両方を重ねて入れる必要はありません。

## 検証する範囲

`tests/test_openai_package.py` は、両 ZIP と元ファイルの一致、キャッシュの除外、
同じ入力から同じ ZIP ができること、配布元との食い違いの拒否、
リポジトリの外に解凍したツールによる推敲の差分検査・新規作成の資料照合・最終稿の照合を確かめます。
CI でも ZIP を作り、Actions の `openai-packages` artifact に保存します。

```bash
python3 -m unittest discover -s tests -p test_openai_package.py -v
```

これらは配布ファイルと Python ツールの検証です。ChatGPT の各プランでの表示・自動選択、
日本語の推敲の品質、すべての画面での Python 実行を保証するものではありません。
形式の根拠は [Agent Skills](https://agentskills.io/specification) と
[Agent Plugins のマニフェストスキーマ](https://agent-plugins.org/schemas/1.0.0/plugin.schema.json) です。
