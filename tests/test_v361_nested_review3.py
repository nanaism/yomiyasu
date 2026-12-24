"""3.6.1: issue #109 の直しの、3回目の見直しで見つかった形。

2回目の見直しの直しのあとに、作った文書を 3.6.0、CommonMark（markdown-it-py）、cmark の決まりを足した markdown-it-py で
読み比べ、3.6.1 だけが違う読み方をする形を探して、次のように直した。どの試験も、試験の形を読み分ける決まりを外すと落ちる。

- 入れ子の行で読んだ引用の段落（引用の記号のない続きの行を含む）と、入れ子の項目の字下げに届かない段落の続きの行のすぐあとの、
  1以外の番号の項目と記号だけの項目は、入れ子の項目と読む（CommonMark と同じ）。引用の段落のすぐあとの記号だけの `-` の行は、
  Setext の見出しの下線と読まない。行頭の行と、1列目から始まる続きの行のあとは、3.6.0 と同じに読む。
- 入れ子の項目の字下げに届かない段落の続きの行のあとで、入れ子の項目の中身の列に戻った行は、その項目の中で読む（CommonMark と
  同じ）。
- 入れ子の行で、リストの記号のすぐあとに引用の記号を置いた項目（`- >`）のすぐあとの、1以外の番号の項目は、項目と読む
  （CommonMark と同じ）。`- >` の項目の中の行は、3.6.0 と同じに読む。
- 記号の行が空の項目は、記号と空白1つの先の列に届かない行の前で終え、そのあとの行は 3.6.0 と同じに読む。
- 入れ子の項目の中の囲みのすぐあとで項目を抜ける行が、残る項目の中で囲みを開く形なら、囲みと読む（CommonMark と同じ）。
  同じ囲みの続きで開いた囲みと、3.6.0 が字下げのコードと読んだ囲みのあとの行は、3.6.0 と同じに読む。
- 入れ子の項目の中の HTML のブロックを、その項目を抜ける行の前で終えたときは、3.6.0 がブロックの続きと読んだ行と、3.6.0 で
  ブロックを終えた空行のあとの行を、3.6.0 と同じに読む。行頭で読んだ項目の中のブロックが、その中身の列より浅い行のあとも
  続いたときも、ブロックのあとの行を 3.6.0 と同じに読む。
- 3.6.0 が字下げのコードと読み、CommonMark が外の項目の段落と読む行のあとの行と、段落のすぐあとの記号だけの番号の行（CommonMark
  は段落の続きと読む）のあとの行は、3.6.0 と同じに読む。

文はすべて合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import markdown_visibility  # noqa: E402
import yomiyasu_diff  # noqa: E402


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


def fail_count(old):
    return yomiyasu_diff.diff(old, old.replace("limit = 10", "limit = 20"))["fail_on_meaning_risk_count"]


class QuoteParagraphTest(unittest.TestCase):
    """入れ子の行で読んだ引用の段落のすぐあとの記号。"""

    def test_ordered_item_right_after_a_quote_paragraph(self):
        """引用の段落のすぐあとの、1以外の番号の項目は入れ子の項目で、その中の囲みはコード（CommonMark と同じ。3.6.0 は
        項目の本文）。"""
        text = "- 手順\n    1. 設定を開きます。\n    > 注意です。\n    2. 保存します。\n       ~~~\n       limit = 10\n       ~~~\n"
        self.assertEqual(kinds(text)[4:7], ["code"] * 3)
        self.assertEqual(fail_count(text), 0)

    def test_ordered_item_after_a_row_that_goes_on_in_the_quote(self):
        """引用の記号のない続きの行（CommonMark の遅延の続き）のあとも同じ。"""
        text = "- 手順\n    > 注意です。\n    続きです。\n    10. 保存します。\n        ```\n        limit = 10\n"
        self.assertEqual(kinds(text)[4:6], ["code", "code"])
        self.assertEqual(fail_count(text), 0)

    def test_dash_row_right_after_a_quote_paragraph(self):
        """引用の段落のすぐあとの記号だけの `-` の行は空の項目で、上の行を見出しにしない。次の行はその項目の本文（CommonMark
        と同じ。3.6.0 は Setext の見出しの下線と読み、次の行を字下げのコードと読んでいた）。"""
        text = "- 手順\n    > 注意です。\n    -\n        limit = 10\n"
        self.assertEqual(kinds(text)[:2], ["list", "list"])
        self.assertEqual(kinds(text)[3], "list")
        self.assertEqual(fail_count(text), 1)

    def test_rows_at_the_start_of_a_row(self):
        """行頭の行は 3.6.0 と同じ読み方（CommonMark は空の項目と段落の続き）。"""
        self.assertEqual(kinds("> 注意です。\n-\n")[:2], ["heading", "heading_underline"])
        self.assertEqual(kinds("> 注意です。\n続きです。\n12) 期限です。\n")[:3], ["quote", "quote", "list"])


class LazyRowTest(unittest.TestCase):
    """入れ子の項目の字下げに届かない段落の続きの行のあと。"""

    def test_ordered_item_after_a_lazy_row(self):
        """1以外の番号の項目は入れ子の項目で、その中の囲みはコード（CommonMark と同じ。3.6.0 は項目の本文）。"""
        text = "- 手順\n    1. 設定を開きます。\n  続きです。\n    2. 保存します。\n       ~~~\n       limit = 10\n       ~~~\n"
        self.assertEqual(kinds(text)[4:7], ["code"] * 3)
        self.assertEqual(fail_count(text), 0)

    def test_lazy_row_at_the_first_column(self):
        """1列目から始まる続きの行のあとは 3.6.0 と同じく段落（CommonMark は入れ子の項目の中の囲み）。"""
        text = "- 手順\n    1. 設定を開きます。\n続きです。\n    2. 保存します。\n       ~~~\n       limit = 10\n"
        self.assertEqual(kinds(text)[4:6], ["paragraph", "paragraph"])
        self.assertEqual(fail_count(text), 1)

    def test_row_back_at_the_column_of_the_nested_item(self):
        """入れ子の項目の中身の列に戻った行は、その項目の中で読む（CommonMark と同じ）。HTML のブロックはその項目を抜ける行の
        前で終え（3.6.0 は終えない）、記号のあとに空白が5つ以上ある項目の1行目は字下げのコード（3.6.0 は項目の本文）。"""
        text = "- 手順です。\n    - 設定します。\n    続きの文です。\n      <div>\n後の文です。\n"
        self.assertEqual(kinds(text)[3:5], ["html_block", "paragraph"])
        text = "- 手順です。\n    - 設定します。\n    続きの文です。\n      -      limit = 10\n"
        self.assertEqual(kinds(text)[3], "code")
        self.assertEqual(fail_count(text), 0)


class EscapeItemTest(unittest.TestCase):
    """入れ子の行で、リストの記号のすぐあとに引用の記号を置いた項目（`- >`）。"""

    def test_ordered_item_right_after_the_item(self):
        """すぐあとの1以外の番号の項目は項目で、その中の囲みはコード（CommonMark と同じ。3.6.0 は項目の本文）。"""
        text = "- 手順です。\n    - > 注意です。\n    11. 保存します。\n        ~~~\n        limit = 10\n"
        self.assertEqual(kinds(text)[3:5], ["code", "code"])
        self.assertEqual(fail_count(text), 0)

    def test_item_after_an_empty_item(self):
        """記号だけの項目の次の `- >` の項目の行は、3.6.0 と同じく項目の本文（CommonMark は項目の中の引用）。"""
        text = "- 手順です。\n    - 設定します。\n        -\n        - > limit = 10\n"
        self.assertEqual(kinds(text)[3], "list")
        self.assertEqual(fail_count(text), 1)

    def test_indented_code_after_a_blank_row(self):
        """空行のあとの項目の中の `- >` の項目の、3.6.0 が字下げのコードと読んだ行は、字下げのコード（3.6.0 と同じ。
        CommonMark は引用の段落の続き）。"""
        text = "- 手順です。\n    - 設定します。\n\n        - 値です。\n          - > 注意です。\n                limit = 10\n"
        self.assertEqual(kinds(text)[3:6], ["list", "list", "code"])
        self.assertEqual(fail_count(text), 0)


class EmptyItemTest(unittest.TestCase):
    """記号の行が空の項目。"""

    def test_item_ends_before_a_row_short_of_its_content_column(self):
        """記号と空白1つの先の列に届かない行（空白3つと `> ~~~`）の前で項目を終え、その行の囲みの次の行は字下げのコード
        （3.6.0 と CommonMark も同じ）。"""
        text = "  - 手順です。\n    > ~~~\n  -\n   > ~~~\n      limit = 10\n"
        self.assertEqual(kinds(text)[4], "code")
        self.assertEqual(fail_count(text), 0)

    def test_rows_after_a_row_that_ends_the_item(self):
        """項目を終えた行（空行のあとの、空白4つと `> ~~~`）からあとは 3.6.0 と同じく項目の本文（CommonMark は字下げのコード）。"""
        text = "  3.\n      手順です。\n\n    > ~~~\n    > limit = 10\n"
        self.assertEqual(kinds(text)[3:5], ["list", "list"])
        self.assertEqual(fail_count(text), 1)

    def test_marker_row_that_3_6_0_read_as_an_underline(self):
        """入れ子の行の引用の囲みのすぐあとの記号だけの `-` の行（3.6.0 は Setext の見出しの下線）のあとは、リストの外として
        読み、空行のあとの4列字下げした行は字下げのコード（3.6.0 と CommonMark も同じ）。"""
        text = "- 手順です。\n    > ```\n-\n\n    limit = 10\n"
        self.assertEqual(kinds(text)[4], "code")
        self.assertEqual(fail_count(text), 0)


class FenceTest(unittest.TestCase):
    """入れ子の項目の中の囲みのあとの行。"""

    def test_leaving_row_that_opens_a_fence(self):
        """入れ子の項目の中の囲みのすぐあとで項目を抜け、残る項目の中で囲みを開く行は囲み（CommonMark と同じ。3.6.0 は本文）。"""
        text = "- 手順です。\n\n   3) 設定します。\n      + 値を変えます。\n          ```\n    > ~~~\n    > limit = 10\n"
        self.assertEqual(kinds(text)[5:7], ["code", "code"])
        self.assertEqual(fail_count(text), 0)

    def test_fence_that_opens_in_the_same_run_of_code(self):
        """引用の囲みの中の行で開いた別の囲みは、あとの囲みを閉じる行まで続く（3.6.0 と CommonMark も同じ）。"""
        text = "   - 手順です。\n      > ~~~\n      ```\n    ~~~\n"
        self.assertEqual(kinds(text)[1:4], ["code"] * 3)

    def test_fence_that_3_6_0_read_as_indented_code(self):
        """空行のあとの、3.6.0 が字下げのコードと読んだ入れ子の行の囲みのあとの行は、3.6.0 と同じく囲みの中（CommonMark も
        同じ）。"""
        text = "   - 手順です。\n        - 値です。\n\n           > ```\n    ```\n"
        self.assertEqual(kinds(text)[3:5], ["code", "code"])


class HtmlBlockTest(unittest.TestCase):
    """入れ子の項目を抜ける行の前で終えた HTML のブロックのあと。"""

    def test_row_after_a_blank_row_that_ended_the_block_for_3_6_0(self):
        """3.6.0 がブロックの続きと読んだ行と、3.6.0 でブロックを終えた空行のあとの行は、3.6.0 と同じく項目の本文
        （CommonMark は字下げのコード）。"""
        for text in ("1. 手順です。\n    1. 設定します。\n        </div>\n2. 保存します。\n\n        limit = 10\n",
                     "- 手順です。\n    1. 設定します。\n        </div>\n    3. 保存します。\n\n            limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[5], "list")
                self.assertEqual(fail_count(text), 1)

    def test_blank_marker_row_that_ended_the_block_for_3_6_0(self):
        """3.6.0 がブロックの中の記号だけの行（`2.`）でブロックを終えたときも、次の行は 3.6.0 と同じく項目の本文
        （CommonMark は字下げのコード）。"""
        text = "2) 手順です。\n    1. 設定します。\n \t<div>\n2.\n        > limit = 10\n"
        self.assertEqual(kinds(text)[4], "list")
        self.assertEqual(fail_count(text), 1)

    def test_code_after_the_blank_row_that_ended_the_block(self):
        """ブロックを終えた空行のあとの、3.6.0 が字下げのコードと読んだ行は字下げのコード（3.6.0 と同じ。CommonMark は項目の
        本文）。"""
        text = "1. 手順です。\n\t- 設定します。\n\n\t\t- 値です。\n\t\t\t</div>\n\n\t\t- > limit = 10\n"
        self.assertEqual(kinds(text)[6], "code")
        self.assertEqual(fail_count(text), 0)

    def test_block_in_an_empty_item(self):
        """記号だけの項目の中のブロックは、項目を抜ける行の前で終える（3.6.0 は字下げのコード、CommonMark は HTML）。"""
        self.assertEqual(kinds("  -\n       <div>\n後の文です。\n")[1:3], ["html_block", "paragraph"])

    def test_underline_shaped_row_after_the_block(self):
        """3.6.0 がブロックの続きと読んだ記号だけの `-` の行のあとの行は、3.6.0 と同じく項目の本文（CommonMark も本文）。"""
        text = "- 手順です。\n\n \t-\n    <div>\n- 確認します。\n-\n    limit = 10\n"
        self.assertEqual(kinds(text)[6], "list")
        self.assertEqual(fail_count(text), 1)

    def test_marker_row_in_a_block(self):
        """HTML のブロックの中の記号の行の項目の行は、3.6.0 と同じく項目の本文（CommonMark は字下げのコード）。"""
        self.assertEqual(kinds("  </div>\n  - 手順です。\n\n    > ~~~\n")[3], "list")

    def test_rows_after_a_block_in_a_quote_in_an_item_read_at_the_start_of_its_row(self):
        """行頭で読んだ項目の中の引用で開いたブロックに、引用の記号のない行が続いたとき（3.6.0 はその行もブロックの続き、
        CommonMark はその行の前でブロックを終える）、ブロックを終えた空行のあとの行は、3.6.0 と同じく項目の本文
        （CommonMark は引用の中の囲み）。"""
        text = "- 手順\n  > <div>\n  後の文です。\n\n    > ~~~\n    limit = 10\n"
        self.assertEqual(kinds(text)[4:6], ["list", "list"])
        self.assertEqual(fail_count(text), 1)


class RowsThat360ReadAsCodeTest(unittest.TestCase):
    """3.6.0 が字下げのコードと読んだ行と、段落のすぐあとの記号だけの番号の行のあと。"""

    def test_rows_after_a_row_that_3_6_0_read_as_code(self):
        """入れ子の項目の空行のあとの、外の項目の段落の行（3.6.0 は字下げのコード）のあとの項目の行は、3.6.0 と同じく項目の
        本文（CommonMark は引用の中の囲み）。"""
        text = "2. 手順です。\n   1. 設定します。\n\n    続きの文です。\n   2. 保存します。\n      > ~~~\n"
        self.assertEqual(kinds(text)[3], "code")
        self.assertEqual(kinds(text)[5], "list")

    def test_rows_after_an_empty_marker_row_read_as_text(self):
        """段落のすぐあとの記号だけの番号の行のあとの行は、3.6.0 と同じく項目の本文（CommonMark は段落の続き）。"""
        self.assertEqual(kinds("手順です。\n2) 設定します。\n3)\n    > ~~~\n")[3], "list")

    def test_dash_row_that_leaves_every_item(self):
        """空行のあとの入れ子の項目のあとの、1列目の記号だけの `-` の行のあとの行は、項目の本文（3.6.0 と CommonMark も本文）。"""
        text = "- 手順です。\n    1. 設定します。\n\n        - 値です。\n-\n    limit = 10\n"
        self.assertEqual(kinds(text)[5], "list")
        self.assertEqual(fail_count(text), 1)


if __name__ == "__main__":
    unittest.main()
