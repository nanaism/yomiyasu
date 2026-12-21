"""3.6.1: issue #109 の直しの、公開の前の見直しで見つかった形。

#109 の直しで、項目の中身の列より先に置いた記号を入れ物の記号と読むようになった行が、前からある別の決まりに入って、3.6.0 が
CommonMark（markdown-it-py）と同じに読んでいた形を違う読み方にしていた。

- 段落の途中に来た、1以外の番号の項目と空の項目は項目と読まない。記号のあとに空白が5つ以上ある項目の中身の列は、記号と空白1つ
  の先にする（どちらも CommonMark の決まり）。入れ子の項目を抜けた行の項目（1. 準備 の次の 2. 実行）は、そのリストの続きなので、
  1以外の番号でも項目と読む。
- 外の字下げのある引用の中の囲みは、その字下げと引用を保たない行で終える。
- 次の形は 3.6.0 と同じ読み方に戻す: 入れ子の行でリストの記号のすぐあとに引用の記号を置いた行（`- > ```。3.5.0 から限界に
  書いた形）、引用の中の項目のあとの引用のない行、入れ子の記号のあとの HTML、入れ子の引用の中の Setext の下線の形の行。
- 限界に書いた形（行頭で読んだ入れ子の項目の中の引用の囲みのあとの行、HTML のブロックのあとの空行と字下げのコード、項目の中の
  引用の、`>` のない続きの行）は、今の動きとして固める。

文はすべて合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import markdown_visibility  # noqa: E402
import yomiyasu_diff  # noqa: E402
import yomiyasu_lint  # noqa: E402

SENTENCE = "仕様が静かに壊れる。"


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


def readings(text):
    return [(row["kind"], row["quote_depth"], row["content_column"])
            for row in markdown_visibility.analyze_markdown(text)["lines"]]


def found_lines(text, rule):
    return [item["line"] for item in yomiyasu_lint.lint_text(text)["findings"] if item["rule"] == rule]


def fail_count(old):
    return yomiyasu_diff.diff(old, old.replace("limit = 10", "limit = 20"))["fail_on_meaning_risk_count"]


class NestedMarkerRuleTest(unittest.TestCase):
    """段落の途中の入れ子の記号と、記号のあとの空白が5つ以上の項目（CommonMark の決まり。3.6.0 と同じ読み方になる）。"""

    def test_ordered_item_not_starting_at_one_after_paragraph_text(self):
        """「3. 確認」は 2. 後半 の段落の続き（1以外の番号の項目は段落の途中に置けない）。番号の続く兄弟の「2. 実行」は項目。"""
        text = "1. 前半\n    1. 準備\n    2. 実行\n2. 後半\n    3. 確認\n\n        limit = 10\n"
        lines = readings(text)
        self.assertEqual([column for _kind, _depth, column in lines[1:3]], [7, 7])
        self.assertEqual(lines[4], ("list", 0, 3))
        self.assertEqual(lines[6][0], "code")
        self.assertEqual(fail_count(text), 0)

    def test_fence_after_an_ordered_marker_not_starting_at_one(self):
        """「2. ```」は 手順 の段落の続きなので、囲みを開かない（3.6.0 と同じく本文）。"""
        text = "- 手順\n    2. ```\n       limit = 10\n"
        self.assertEqual(kinds(text)[:3], ["list"] * 3)
        self.assertEqual(fail_count(text), 1)
        self.assertEqual(found_lines("- 手順\n    2. ```\n       {}\n".format(SENTENCE), "metaphor_verb"), [3])

    def test_empty_items_after_paragraph_text(self):
        """段落の途中の空の項目（1. や *）は項目と読まない。空行のあとの字下げした行はコード。"""
        for text in ("- a\n    1.\n\n         limit = 10\n", "- a\n    *\n\n        limit = 10\n",
                     "- 詳細は次のとおりです。\n\t2.  設定を見直します。\n\n\t\tlimit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[3], "code")
                self.assertEqual(fail_count(text), 0)

    def test_sibling_items_that_leave_a_nested_item(self):
        """入れ子の項目を抜けた行の項目は、その項目のリストの続き（段落の途中ではない）。記号の列がずれていても、区切りの字が違っても
        項目と読み、空行のあとの空白8つの行はその項目の本文。"""
        for text in ("1. 前半\n    1. 準備\n     2. 実行\n\n        limit = 10\n",
                     "1. 前半\n    1. 準備\n    2) 実行\n\n        limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[4], "list")
                self.assertEqual(fail_count(text), 1)

    def test_item_after_a_blank_row_is_not_bound(self):
        """空行のあとの「2. 実行します。」は入れ子の項目（段落の途中ではない）。"""
        text = "- 手順\n\n    2. 実行します。\n\n        limit = 10\n"
        self.assertEqual(readings(text)[2], ("list", 0, 7))
        self.assertEqual(kinds(text)[4], "list")

    def test_five_spaces_after_the_marker(self):
        """記号のあとに空白が5つ以上あれば、中身の列は記号と空白1つの先（2行目の中身の列は6）。4行目はコード。"""
        text = "- 外\n    -     limit = 10\n\n          limit = 30\n"
        lines = readings(text)
        self.assertEqual(lines[1], ("list", 0, 6))
        self.assertEqual(lines[3][0], "code")


class NestedFenceContainerTest(unittest.TestCase):
    """外の字下げのある引用の中の囲みは、その字下げと引用を保たない行で終える（CommonMark と同じ）。"""

    def test_rows_that_leave_the_fence_quote(self):
        for text in ("- 手順\n\n\t> ~~~\n> limit = 10\n", "- 外\n    - 中\n\n        > ~~~\n    > limit = 10\n"):
            with self.subTest(text=text):
                self.assertNotEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 1)


class PreviousReadingTest(unittest.TestCase):
    """3.6.0 と同じ読み方に戻した形。"""

    def test_list_marker_followed_by_a_quote_marker(self):
        """入れ子の行の `- > ```` は、3.6.0 と同じく項目の本文（3.5.0 から限界に書いた、リストの記号のあとに引用の記号を置いた
        囲みの形）。囲みが開かないので、最後の引用の行の数値の書き換えは候補に出る。"""
        for text in ("- 手順\n    - > ```\n      > code\n      > ```\n      > limit = 10\n",
                     "- 手順\n\t- > ```\n\t  > code\n\t  > ```\n\t  > limit = 10\n", "- > ~~~\n    - > limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[1:-1], ["list"] * (len(text.split("\n")) - 2))
                self.assertEqual(fail_count(text), 1)

    def test_unquoted_row_after_an_item_in_a_quote(self):
        """引用の中の項目のあとの、引用のない字下げした行は項目の本文（CommonMark は引用の段落の続きと読む）。"""
        for text in ("> - 手順\n    - ```\n      limit = 10\n", "> - 手順\n\t- ```\n\t  limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[1:3], ["list", "list"])
                self.assertEqual(fail_count(text), 1)

    def test_html_after_a_nested_marker(self):
        """入れ子の記号のあとの HTML はブロックと読まない（3.6.0 と同じく項目の本文）。項目を抜けた行と、空行のあとの字下げした行
        は、HTML のブロックの続きにしない。"""
        text = "- 外\n    - <div>詳細</div>\n  limit = 10\n"
        self.assertEqual(kinds(text)[:3], ["list"] * 3)
        self.assertEqual(fail_count(text), 1)
        self.assertEqual(kinds("- 外\n    > <div>\n  {}\n".format(SENTENCE))[2], "list")
        text = "- 外\n    - <details>\n\n          limit = 10\n"
        self.assertEqual(kinds(text)[3], "code")
        self.assertEqual(fail_count(text), 0)

    def test_underline_shape_in_a_nested_quote(self):
        """入れ子の引用の中の `---` と `===` は、項目の本文を見出しにしない。"""
        text = "- この節では、設定の手順について説明します。\n    > ---\n"
        self.assertEqual(kinds(text)[0], "list")
        self.assertEqual(found_lines(text, "pause_comma"), [1])
        self.assertEqual(kinds("- 外\n  - 中\n      > ===\n")[:3], ["list"] * 3)


class NestedReviewLimitTest(unittest.TestCase):
    """CHANGELOG の 3.6.1 の「限界」と docs/limitations.md に書いた形の今の動き。"""

    def test_row_after_a_quote_fence_in_an_item_read_at_the_start_of_its_row(self):
        """行頭で読んだ入れ子の項目（空白2つと 1) 詳細）の中の、タブで字下げした引用の囲みのあとの、その項目より浅く4列以上
        字下げした行は、字下げのコード（CommonMark は外の項目の段落。3.6.0 は囲みを読めず、この行を本文と読んでいた）。"""
        text = "- 手順\n  1) 詳細\n\t  > ~~~\n\t  > code\n\t  > ~~~\n    limit = 10\n"
        self.assertEqual(kinds(text)[2:6], ["code"] * 4)

    def test_indented_code_after_an_html_block_and_a_blank_row(self):
        """HTML のブロックと空行のあとの字下げした行は段落（CommonMark はコード。3.6.0 も同じ）。"""
        self.assertEqual(kinds("<div>\n\n    limit = 10\n")[2], "paragraph")

    def test_lazy_row_after_a_quote_in_an_item(self):
        """項目の中の引用のあとの、`>` のない続きの行は項目の本文（CommonMark は引用の段落の続き。3.6.0 も同じ）。"""
        self.assertEqual(found_lines("- 方針\n  - 期限\n    > 引用です。\n    この機能は、ログを集めます。\n", "pause_comma"),
                         [4])


if __name__ == "__main__":
    unittest.main()
