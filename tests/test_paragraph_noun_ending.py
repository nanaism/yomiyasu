"""ai_phrase の「段落の体言止め」（issue #106 の1）。

`--doc-type manual` の段落の文が「〜を（も）＋漢語の名詞。」で終わる形に info を出す。種類なしとほかの種類、見出し、
箇条書き、表、時刻やラベルで始まる文では出さない。文はすべて自作の合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import markdown_visibility  # noqa: E402
import yomiyasu_lint  # noqa: E402
from portable import paced_limit, timing_clock  # noqa: E402

NAME = "段落の体言止め"


def ai(text, doc_type="manual"):
    result = yomiyasu_lint.lint_text(text if text.endswith("\n") else text + "\n", doc_type=doc_type)
    return [f for f in result["findings"] if f["rule"] == "ai_phrase"]


def marks(text, doc_type="manual"):
    return [f for f in ai(text, doc_type) if NAME in f["message"]]


TARGETS = (
    "速度を改善。",
    "検索の索引を作り直しました。これで表示の速度を改善。",
    "画面の配色を見直しました。あわせて文字の大きさも変更。",
    "来月から、受付の時間を延長。",
    "担当者が内容を確認．",
    "3つの部署で、同じ手順書を使用。",
    "古い設定を**削除**したあと、新しい設定を追加。",
)
KEEPS = (
    # 述語のある文
    "速度を改善しました。", "文字の大きさも変更します。", "手順を確認してください。",
    # 「を」「も」のすぐあとの漢語で終わらない文
    "10:05 復旧。", "設定を見直して、改善。", "本日は休業。", "肝に銘じる。", "建物の柱。",
    # 時刻とラベルで始まる文
    "10:05 サービスを復旧。", "１０：０５　サービスを復旧。", "結果: 表示の速度を改善。", "対応：設定を変更。",
    # 決まった言い方と、項目の印で始まる行
    "詳しくは手引きを参照。", "設定の手順は、運用の手引きを参照。", "付録の表も参照。", "・期限を短縮。", "①設定を変更。", "【対応】設定を変更。",
    # 引用とコード、句点のない行
    "「速度を改善。」と書いてあった。", "> 速度を改善。", "    速度を改善。", "速度を改善", "速度を**改善**。",
    # 見出し、箇条書き、表
    "# 速度を改善。", "- 速度を改善。", "1. 速度を改善。", "| 速度を改善。 |\n|---|\n| 設定を変更。 |",
)


class ParagraphNounEndingTest(unittest.TestCase):
    def test_targets(self):
        for text in TARGETS:
            with self.subTest(text=text):
                found = marks(text)
                self.assertEqual(len(found), 1)
                self.assertEqual(found[0]["severity"], "info")

    def test_keeps(self):
        for text in KEEPS:
            with self.subTest(text=text):
                self.assertEqual(marks(text), [])

    def test_document_types(self):
        for doc_type in (None,) + tuple(row[0] for row in markdown_visibility.DOC_TYPES):
            with self.subTest(doc_type=doc_type):
                for text in ("表示の速度を改善。", "文字の大きさも変更。"):
                    self.assertEqual(len(marks(text, doc_type)), 1 if doc_type == "manual" else 0)

    def test_v250_keeps_are_marked_only_in_manual(self):
        """test_v250_ai_phrase.py の KEEPS の体言止めだけの文は、種類なしでは指摘せず、manual では段落の体言止めに当たる。"""
        message = yomiyasu_lint._AI_PHRASE_MESSAGE.format(NAME)
        for text in ("速度を改善。", "そして、計画を発表。", "品質について、議論を開始。", "すべて、手順を確認。",
                     "結果に応じて、方針を検討。", "年間を通じて、販売を継続。", "会場にて、新製品を発表。", "雨のせいで、試合を中止。"):
            with self.subTest(text=text):
                self.assertEqual(ai(text, None), [])
                self.assertEqual([f["message"] for f in ai(text)], [message])

    def test_te_form_is_not_doubled(self):
        message = yomiyasu_lint._AI_PHRASE_MESSAGE.format
        self.assertEqual([f["message"] for f in ai("設定を見直して、速度を改善。")], [message("て形の体言止め")])
        two = "設定を見直して、速度を改善。手順を見直して、時間を短縮。"
        self.assertEqual([f["message"] for f in ai(two)], [message("て形の体言止め")])
        mixed = "設定を見直して、速度を改善。あわせて文字の大きさも変更。"
        self.assertEqual([f["message"] for f in ai(mixed)], [message("て形の体言止め、" + NAME)])

    def test_not_in_score(self):
        self.assertEqual(yomiyasu_lint.lint_text("表示の速度を改善。\n")["rule_penalty_score"], 100)

    def test_corpus_has_no_new_marks(self):
        for path in sorted((ROOT / "tests" / "corpus").rglob("*.md")):
            with self.subTest(path=path.name):
                self.assertEqual(marks(path.read_text(encoding="utf-8")), [])

    def test_long_line_time(self):
        text = "速度も改善" * 20000 + "。\n"
        clock = timing_clock()
        started = clock()
        marks(text)
        elapsed = clock() - started
        limit, detail = paced_limit(2.0, elapsed)
        self.assertLess(elapsed, limit, detail)


if __name__ == "__main__":
    unittest.main()
