"""3.6.1: issue #109 の直しの、2回目の見直しで見つかった形。

1回目の見直しの直しのあとにも、入れ子の行の読み方が 3.6.0 や CommonMark（markdown-it-py）と違う形が残っていた。次のように
直した。

- 入れ子の項目の中の HTML のブロックは、その項目を抜ける行（項目の中身の列より浅い行）の前で終える。HTML のブロックの中の
  空の記号の行はブロックを終えない。
- 入れ子の行で、リストの記号のすぐあとに引用の記号か HTML か別のリストの記号を置いた項目は、記号の種類（`-`、`1.`、`10.`
  など）によらず、その項目の行を 3.6.0 と同じに読む。
- 行頭で読んだ項目のうち、段落のすぐあとの空の項目と1以外の番号の項目（CommonMark は段落の続きと読む）と、記号の行が空で
  すぐあとが空行の項目は、その項目の行を 3.6.0 と同じに読む。
- 記号の行が空の入れ子の項目は、すぐあとの空行で終える。
- 記号のあとに空白が5つ以上ある入れ子の項目の1行目は、字下げのコード。
- 入れ子の項目の中の見出しと HTML のブロックのあとでも、4列以上字下げした行は字下げのコード。そのすぐあとで項目を抜ける行も、
  残る項目から4列以上字下げしていれば字下げのコード（公開の前の確かめで見つかった形）。行頭で読んだ項目を抜けて、それを含む外の
  項目（同じ行の前の記号の項目を含む）に残る行は、外の項目から数える（区切り線か Setext の下線のあとも同じ）。空行で終わった
  HTML のブロックのあとの行も同じに読む（ブロックの中かすぐ前の本文に、記号のまま本文と読んだリストの記号の行があるときは、
  その記号が開きうる項目から数え、そこで始まるコードはその項目から4列以上字下げした行だけに続く）。
  表のあとの行と、表の行の形で項目を抜けた行の次の行と、項目の中身の列から4列以上先で読んだ HTML の形の行のあとの行は、段落の
  あとの行と同じに読む。
- 3.6.0 が項目の本文と読み、3.6.1 が字下げのコードと読む行のすぐあとの HTML のブロックは、その項目を抜ける行の前で終える。
- 入れ子の項目の記号の行は、3.6.0 も同じ表を読むときだけ表の見出しにする（4回目の見直しで改めた。3.6.0 が項目の本文と
  読んだ記号の行と次の区切りの形の行は表にせず、すぐあとのタグだけの行も本文と読む）。
- 入れ子の項目の列に置いた Setext の下線は、その項目の段落の行だけを見出しにする。
- 番号が ASCII の数字でない記号（全角の数字など）は、入れ子の項目の記号と読まない。
- 1列目の引用、記号のあとに空白のない引用（`>注意`）、全角の空白だけの行は、入れ子の項目を抜ける。
- 行頭で読んだ入れ子の項目の中の引用の囲みのあとの、項目より浅い行は本文（CommonMark と同じ）。
- 入れ子の項目を抜けて、その項目の段落を終える形で始まる行のうち、HTML の形の行と、3.6.0 が字下げのコードと読んだ行は、
  残る項目から4列以上字下げしていれば字下げのコード。ほかの行（囲み、引用、見出し、区切り線の形の行を含む）は、3.6.0 と
  同じく段落の続き（遅延の続きの行）として本文と読む（4回目の見直しで改めた）。
- 項目の中身の列より浅い引用の記号（`- 手順` のあとの `> 注意` など。CommonMark はその前で項目を終える）のあとの行は、
  3.6.0 と同じに読む。
- 入れ子の項目の中の囲みのすぐあとで、行頭で読んだ項目を抜ける行は、その項目を含む外の項目に残るなら本文（CommonMark と
  同じ）。全部の項目を抜けるなら、3.6.0 と同じく字下げのコード。

文はすべて合成の文。
"""
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import markdown_visibility  # noqa: E402
import yomiyasu_diff  # noqa: E402
import yomiyasu_lint  # noqa: E402
from portable import paced_limit, timing_clock  # noqa: E402


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


def found_lines(text, rule):
    return [item["line"] for item in yomiyasu_lint.lint_text(text)["findings"] if item["rule"] == rule]


def fail_count(old):
    return yomiyasu_diff.diff(old, old.replace("limit = 10", "limit = 20"))["fail_on_meaning_risk_count"]


class NestedHtmlBlockTest(unittest.TestCase):
    """入れ子の項目の中の HTML のブロック。"""

    def test_block_ends_before_a_row_that_leaves_the_item(self):
        """空行のあとの HTML のブロックは、項目を抜ける行（同じ深さの次の項目、外の項目、見出し、浅い行）の前で終える。"""
        for text, row in (("- 手順です。\n    - 画面を開きます。\n\n      <img src=\"a.png\" width=\"300\">\n    - limit = 10\n", 4),
                          ("1. 手順です。\n    1. 画面を開きます。\n\n       <details>\n       <summary>ログ</summary>\n"
                           "       </details>\n    2. limit = 10\n", 6),
                          ("- 手順です。\n\t- 画面を開きます。\n\n\t  <img src=\"a.png\" width=\"300\">\n\t- limit = 10\n", 4),
                          ("- 外の項目です。\n    - 手順です。\n\n      <details>\n- limit = 10\n", 4),
                          ("- 外の項目です。\n    - 手順です。\n\n      <details>\n## limit = 10\n", 4),
                          ("- 外です。\n    - 手順です。\n\n        <div>\n    limit = 10\n", 4),
                          ("- 外\n    - 手順\n      <details>\n    - limit = 10\n", 3)):
            with self.subTest(text=text):
                self.assertNotEqual(kinds(text)[row], "html_block")
                self.assertEqual(fail_count(text), 1)

    def test_rows_that_stay_in_the_item(self):
        """項目の中身の列の行は、ブロックの続き。ブロックの中の空の記号の行（`2.`）は、ブロックを終えない。"""
        text = "- 外\n    - 手順\n\n      <div>\n      limit = 10\n"
        self.assertEqual(kinds(text)[4], "html_block")
        self.assertEqual(fail_count(text), 0)
        text = "- a\n  \t<details>\n     2.\n \t  - limit = 10\n"
        self.assertEqual(kinds(text)[1:4], ["html_block"] * 3)
        self.assertEqual(fail_count(text), 0)


class NestedQuoteOrHtmlHeadTest(unittest.TestCase):
    """入れ子の行で、リストの記号のすぐあとに引用の記号か HTML を置いた項目（3.6.0 と同じ読み方）。"""

    def test_every_kind_of_marker(self):
        for text in ("1. 手順\n    - > ```\n      > code\n      > ```\n      > limit = 10\n",
                     "10. 手順\n    - > ```\n      > code\n      > ```\n      > limit = 10\n",
                     "- 外の項目です。\n  - 手順です。\n    - > ```\n      > code\n      > ```\n      > limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(set(kinds(text)[:-1]), {"list"})
                self.assertEqual(fail_count(text), 1)
        self.assertEqual(fail_count("1. 手順です。\n    - > ```\n      > limit = 10\n      > ```\n"), 0)

    def test_item_read_after_a_blank_row_at_the_third_level(self):
        """空行のあとの3段目の項目は、3.6.0 と同じく字下げのコード。"""
        for text in ("- 外です。\n    - 手順です。\n\n        - > ~~~\n          > limit = 10\n          > ~~~\n",
                     "- 外です。\n    - 手順です。\n\n        - <div>\n          limit = 10\n          </div>\n",
                     "- 外の項目です。\n    - 手順です。\n\n      - > この機能は、ログを集めます。limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(set(kinds(text)[3:-1]), {"code"})
                self.assertEqual(fail_count(text), 0)


class DoubtfulItemTest(unittest.TestCase):
    """CommonMark が項目と読まない行頭の項目と、すぐあとが空行の空の項目（3.6.0 と同じ読み方）。"""

    def test_ordered_item_not_starting_at_one_after_paragraph_text(self):
        """段落のすぐあとの「2.」の項目の中の引用の記号は、3.6.0 と同じく項目の本文。読点の指摘も 3.6.0 と同じく出る。"""
        text = "手順は次のとおりです。\n2. 設定を変えます。\n    > この機能は、ログを集めます。limit = 10\n"
        self.assertEqual(kinds(text)[2], "list")
        self.assertEqual(found_lines(text, "pause_comma"), [3])
        self.assertEqual(fail_count(text), 1)
        text = "手順は次のとおりです。\n2. 設定を変えます。\n    > ```\n    > limit = 10\n    > ```\n"
        self.assertEqual(kinds(text)[2:5], ["list"] * 3)

    def test_empty_item_followed_by_a_blank_row(self):
        """空の項目と空行のあとの行は、3.6.0 と同じく項目の本文か、空行のあとの字下げのコード（入れ子の項目と読まない）。"""
        text = "-\n\n    - 手順です。\n\n        limit = 10\n"
        self.assertEqual(kinds(text)[2], "list")
        self.assertEqual(kinds(text)[4], "code")
        self.assertEqual(fail_count(text), 0)
        text = "+\n\n\t- > 詳細は次のとおりです。\n\t- 値を変えます。\n\n\t\t1) limit = 10\n"
        self.assertEqual(kinds(text)[5], "code")
        self.assertEqual(fail_count(text), 0)


class NestedEmptyAndWideItemTest(unittest.TestCase):
    """記号の行が空の入れ子の項目と、記号のあとに空白が5つ以上ある入れ子の項目。"""

    def test_empty_item_ends_at_the_blank_row_after_it(self):
        for text in ("- 手順です。\n\n    -\n\n        limit = 10\n", "- 手順\n    1. 設定を開く。\n    2.\n\n        limit = 10\n",
                     "- 手順です。\n\n    -\n\n      - limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[4], "code")
                self.assertEqual(fail_count(text), 0)
        text = "- 手順\n\n    -\n      limit = 10\n"
        self.assertEqual(kinds(text)[3], "list")
        self.assertEqual(fail_count(text), 1)

    def test_first_row_of_a_wide_item_is_code(self):
        text = "- 外の項目です。\n    - 手順です。\n\n      - 期限です。\n      -      limit = 10\n"
        self.assertEqual(kinds(text)[4], "code")
        self.assertEqual(fail_count(text), 0)
        text = "- a\n   1.\n        -     limit = 10\n"
        self.assertEqual(fail_count(text), 1)


class NestedHeadingTest(unittest.TestCase):
    """入れ子の項目の中の見出し。"""

    def test_indented_code_after_a_heading_or_an_html_block(self):
        for text in ("- 外の項目です。\n    - 手順です。\n\n      # 見出しです。\n          limit = 10\n",
                     "- 外\n    - 手順\n\n      <div>\n\n          limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 0)

    def test_setext_underline_at_a_nested_column(self):
        """入れ子の項目の列の下線は、その項目の段落だけを見出しにする。外の行は本文のままで、読点の指摘も出る。"""
        for text in ("- この節では、設定の手順について説明します。\n    - 概要\n      ---\n",
                     "- この節では、設定の手順について説明します。\n    - 概要\n      ===\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[:3], ["list", "heading", "heading_underline"])
                self.assertEqual(found_lines(text, "pause_comma"), [1])
        text = "- 外の項目です。\n  - 中の項目です。\n    - 手順です。\n      本文です。\n      ===\n"
        self.assertEqual(kinds(text)[:5], ["list", "list", "heading", "heading", "heading_underline"])


class LeaveNestedItemTest(unittest.TestCase):
    """入れ子の項目を抜ける行。"""

    def test_rows_that_leave_every_nested_item(self):
        """1列目の引用、記号のあとに空白のない引用、全角の空白だけの行のあとは、入れ子の項目の続きにしない。"""
        for text, row, kind, count in (("1. 外の項目です。\n    1. 手順です。\n> 引用です。\n\n       - limit = 10\n", 4, "code", 0),
                                       ("1. 手順\n    - 詳細\n> 引用\n\n        limit = 10\n", 4, "code", 0),
                                       ("- 外です。\n    - 手順です。\n>注意です。\n      ```\n      limit = 10\n", 4, "list", 1),
                                       ("- 外です。\n    - 手順です。\n\n\u3000\n      ```\n      limit = 10\n", 5, "list", 1)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[row], kind)
                self.assertEqual(fail_count(text), count)

    def test_row_after_a_quote_fence_in_an_item_read_at_the_start_of_its_row(self):
        """行頭で読んだ入れ子の項目（空白2つと 1. や 1)）の中の引用の囲みのあとの、項目より浅く4列以上字下げした行は本文。"""
        for text in ("- 手順\n  1. 設定を開く。\n     > ```\n     > limit = 1\n     > ```\n    limit = 10\n",
                     "- 手順\n  1) 詳細\n\t  > ~~~\n\t  > code\n\t  > ~~~\n    limit = 10\n",
                     "- 手順\n  1. 設定を開く。\n     > ```\n     > limit = 1\n     > ```\n    - limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[2:6], ["code", "code", "code", "paragraph"])
                self.assertEqual(fail_count(text), 1)

    def test_row_after_a_fence_in_a_nested_item_that_stays_in_the_outer_item(self):
        """`- 手順` の中の、行頭で読んだ項目（空白2つと 1.）の中の入れ子の項目の囲みのあとの、`1.` の項目より浅く `- 手順` の
        項目に残る行は本文（3.6.0 は囲みを読めず、この行を本文と読んでいた。CommonMark も本文）。"""
        for text in ("- 手順\n  1. 設定を開く。\n       - 詳細\n         ```\n         limit = 1\n         ```\n    limit = 10\n",
                     "- 手順\n  1. 設定を開く。\n       - ```\n         limit = 1\n         ```\n    limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "paragraph")
                self.assertEqual(fail_count(text), 1)

    def test_row_after_a_fence_in_a_nested_item_that_leaves_every_item(self):
        """`10.` と兄弟の `  1.` の中の入れ子の項目の囲みのあとの、全部の項目より浅く4列字下げした行は字下げのコード（3.6.0 も
        CommonMark も字下げのコード）。"""
        text = ("10.  手順です。\n  1. 期限です。\n     * 詳細です。\n\n       この機能は、ログを集めます。\n       ~~~\n"
                "       limit = 1\n       ~~~\n    limit = 10\n")
        self.assertEqual(kinds(text)[-2], "code")
        self.assertEqual(fail_count(text), 0)

    def test_rows_after_a_quote_short_of_the_item_indent(self):
        """項目の中身の列より浅い引用（1列目の `> 注意`）のあとの行は、3.6.0 と同じく項目の本文（入れ子の項目の囲みを開かない）。"""
        for text in ("- 手順\n> 注意\n    - ~~~\n\nlimit = 10\n", "1. 手順です。\n  > 引用です。\n    - ~~~\n\nlimit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[2:4], ["list", "blank"])
                self.assertEqual(fail_count(text), 1)

    def test_row_that_ends_the_paragraph_of_the_item_it_leaves(self):
        """入れ子の項目（中身の列は7）を抜けて、外の項目（中身の列は2）から4列字下げした HTML の行は字下げのコード（3.6.0 は
        HTML のブロック）。囲み、引用、見出しの行と、リストの記号と、段落を終えない行は、3.6.0 と同じく段落の続き（本文。4回目の
        見直しで、囲み、引用、見出しの行を字下げのコードから戻した）。"""
        for text in ("- 外\n    1. 詳細です。\n      <div>limit = 10\n",
                     "- 外の項目です。\n    - 手順です。\n\n        1. 期限です。\n          <div>limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 0)
        for text in ("- 手順\n    1. 設定を開きます。\n      ```\n      limit = 10\n      ```\n",
                     "- 外\n    1. 詳細\n      続きの行です。\n      ```\n      limit = 10\n      ```\n"):
            with self.subTest(text=text):
                rows = text.split("\n")
                self.assertEqual(kinds(text)[rows.index(next(row for row in rows if "limit" in row))], "list")
        for text in ("- 外\n    1. 詳細です。\n      > limit = 10\n", "- 外\n    1. 詳細です。\n      # limit = 10\n",
                     "- 外\n    1. 詳細です。\n      - limit = 10\n", "- 外\n    1. 詳細です。\n      2. limit = 10\n",
                     "- 外\n    1. 詳細です。\n      <span>limit = 10</span>\n",
                     "- 外\n    1. 詳細\n      続きの行です。\n      limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "list")
                self.assertEqual(fail_count(text), 1)


class LeaveAfterLeafBlockTest(unittest.TestCase):
    """入れ子の項目の中の見出しと HTML のブロックのすぐあとで、その項目を抜ける行。"""

    def test_row_four_columns_past_the_item_it_stays_in(self):
        """残る項目から4列以上字下げした行は、空行の有無によらず字下げのコード（CommonMark と同じ。見出しや HTML のブロックの
        前に空行がある形は、3.6.0 もコードと読んでいた）。"""
        for text in ("- 設定\n    1. 画面を開きます。\n       # 見出し\n      limit = 10 にします。\n",
                     "- 設定\n    1. 画面を開きます。\n\n       # 見出し\n      limit = 10 にします。\n",
                     "- 設定\n    1. 画面を開きます。\n       <div>a</div>\n\n      limit = 10 にします。\n",
                     "- 設定\n    1. 画面を開きます。\n\n       <!-- メモ -->\n      limit = 10 にします。\n",
                     "- 設定\n\t1. 画面を開きます。\n\t   <!-- メモ -->\n      limit = 10 にします。\n",
                     "10.  手順\n       - 詳細です。\n\n         # 見出し\n    limit = 10 にします。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 0)

    def test_rows_read_as_before(self):
        """残る項目から4列に届かない行、行頭で読んだ項目の中の見出しのあとの行、項目の中身の列から4列以上先で読んだ HTML の
        形の行のあとの行は、3.6.0 と同じく本文。"""
        for text in ("- 設定\n    1. 画面を開きます。\n       # 見出し\n     limit = 10 にします。\n",
                     "- 設定\n\n  # 見出し\n      limit = 10 にします。\n",
                     "- 外\n    1. 手順\n       100. 詳細です。\n            <!-- メモ -->\n           limit = 10 にします。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "list")
                self.assertEqual(fail_count(text), 1)

    def test_row_after_a_table(self):
        """表のあとで項目を抜ける行は、段落のあとの行と同じに読む（CommonMark は表を段落と読む）。表の行の形で項目を抜けた行の
        次の行も、段落の続きの行の次の行と同じに読む。"""
        head = "- 設定\n    1. 画面を開きます。\n\n       | a | b |\n       |---|---|\n       | 1 | 2 |\n"
        for row, kind, count in (("      limit = 10 にします。\n", "list", 1), ("      # limit = 10\n", "code", 0),
                                 ("      | limit | 1 |\n      > 次 limit = 10\n", "code", 0)):
            with self.subTest(row=row):
                self.assertEqual(kinds(head + row)[-2], kind)
                self.assertEqual(fail_count(head + row), count)

    def test_row_that_stays_in_the_item_holding_the_item_at_the_start_of_its_row(self):
        """行頭で読んだ項目（空白2つと `1) 手順`、または同じ行の2つ目の記号 `- 1. 手順` の `1.`）とその中の入れ子の項目を抜けて、
        それを含む外の項目に残る行は、外の項目から4列以上字下げしたときだけ字下げのコード（CommonMark と同じ。4列に届かない
        行は 3.6.0 と同じく本文）。"""
        for text, kind, count in (("- 外\n  1) 手順\n     - 詳細\n       # 見出し\n    limit = 10 にします。\n", "paragraph", 1),
                                  ("- 外\n  1.   手順\n         - 詳細です。\n           <div>a</div>\n\n"
                                   "     limit = 10 にします。\n", "paragraph", 1),
                                  ("- 1. 手順\n       - 詳細\n         <!-- メモ -->\n"
                                   "    limit = 10 にします。\n", "paragraph", 1),
                                  ("- 1. - 手順\n         - 詳細\n           # 見出し\n"
                                   "      limit = 10 にします。\n", "paragraph", 1),
                                  ("- 1. 手順\n       - ```\n         code\n         ```\n"
                                   "    limit = 10 にします。\n", "paragraph", 1),
                                  ("- 外\n  1.   手順\n         - 詳細です。\n           # 見出し\n"
                                   "      limit = 10 にします。\n", "code", 0)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], kind)
                self.assertEqual(fail_count(text), count)

    def test_rows_after_an_html_block_that_ends_at_a_blank_row(self):
        """入れ子の項目の中身の列から4列以上先で読んだ HTML の形の行（CommonMark は段落の続き）のブロックが空行で終わったあとの、
        その項目か残る項目から4列以上字下げした行は、字下げのコード（3.6.0 と CommonMark と同じ）。"""
        for text in ("- 外\n    - 手順\n\n      本文の段落です。\n          <div>a</div>\n\n          limit = 10 にします。\n",
                     "- 設定\n    1. 画面を開きます。\n\n       - 詳細です。\n             <div>a</div>\n\n"
                     "             limit = 10 にします。\n",
                     "- 設定\n    1. 画面を開きます。\n       本文です。\n           <div>a</div>\n\n           <p>メモ</p>\n"
                     "      外の文 limit = 10 です。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 0)
        text = ("- 設定\n    1. 画面を開きます。\n           <div>\n\n            <img src=\"a.png\">\n"
                "       ~~~\n       設定ファイル\n\n"
                "       上限\n       ~~~\n       limit = 10 にします。\n")
        self.assertEqual(kinds(text)[4:11], ["code"] * 6 + ["list"])
        self.assertEqual(fail_count(text), 1)

    def test_rows_after_an_html_block_with_marker_rows_read_as_text(self):
        """空行で終わった HTML のブロックの中か、そのすぐ前の本文に、記号のまま本文と読んだリストの記号の行（項目から4列に
        届かないもの）があるときは、空行のあとの行は、その記号が開きうる項目のうち届く一番内側の項目から4列以上字下げしたときだけ
        字下げのコード（CommonMark はその記号で項目を開き、空行のあとの行をその中で読む）。"""
        for text, kind, count in (("- 外\n    * 手順です。\n          <div>\n          本文です。\n          </div>\n"
                                   "        - 詳細です。\n            * 孫の項目です。\n\n                limit = 10 にします。\n",
                                   "list", 1),
                                  ("1) 確認\n    - 期限\n        > 手順です。\n        3) 設定\n                </div>\n\n"
                                   "            3.  limit = 10\n", "list", 1),
                                  ("- 手順です。\n    + 確認してください。\n\n        - 手順です。\n        -\n            </div>\n\n"
                                   "              - > limit = 10\n", "code", 0)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], kind)
                self.assertEqual(fail_count(text), count)

    def test_code_after_an_html_block_in_an_item_that_a_marker_read_as_text_opens(self):
        """空行で終わった HTML のブロックのあとで、記号のまま本文と読んだリストの記号が開きうる項目から4列以上字下げした行は
        字下げのコード（CommonMark と同じ）。そのコードはその項目から4列以上字下げした行だけに続き、届かない行は 3.6.0 と同じく
        本文（CommonMark はその項目の中の段落か次の項目）。"""
        head = ("1) 確認\n    - 期限\n        > 手順です。\n        3) 設定\n            1. 詳細\n                <div>\n"
                "                本文です。\n                </div>\n\n                    # コメント\n")
        for row, kind, count in (("            2. limit = 10 にします。\n", "list", 1),
                                 ("                limit = 10 にします。\n", "list", 1),
                                 ("                    limit = 10\n", "code", 0)):
            with self.subTest(row=row):
                self.assertEqual(kinds(head + row)[9:11], ["code", kind])
                self.assertEqual(fail_count(head + row), count)

    def test_row_after_a_thematic_break_or_an_underline_that_stays_in_the_outer_item(self):
        """入れ子の項目の中の区切り線か Setext の下線のすぐあとで、行頭で読んだ項目を抜けて外の項目に残る行は、外の項目から
        4列に届かなければ本文（3.6.0 と CommonMark と同じ）。区切り線が行頭で読んだ項目の中にある形は、3.6.0 と同じく字下げの
        コード。"""
        for text, kind, count in (("- 1. 手順\n       - ***\n    > limit = 10\n", "paragraph", 1),
                                  ("- 1. 手順\n       - 見出し\n         ---\n    - limit = 10\n", "paragraph", 1),
                                  ("- 外\n  1. 手順\n     - ***\n    > limit = 10\n", "paragraph", 1),
                                  ("- 1. 手順\n     ***\n    > limit = 10\n", "code", 0)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], kind)
                self.assertEqual(fail_count(text), count)

    def test_lone_tag_after_a_table_that_begins_on_the_marker_row_of_a_nested_item(self):
        """入れ子の項目の記号の行（3.6.0 は項目の本文と読み、次の区切りの形の行と列の数が違う）は表の見出しにせず、すぐあとの
        タグだけの行も、段落のあとと同じく HTML のブロックを開かない（3.6.0 と同じく本文）。項目の続きの行で始まる表（3.6.0 も
        表と読んだ）のあとは、3.6.0 と同じく HTML。"""
        for text, rows, count in (("1. 外\n    - | a | b |\n      |---|---|\n      <span>\n      limit = 10 にします。\n",
                                   ["list", "list"], 1),
                                  ("1. 外\n    - | a | b |\n      |---|---|\n      | 1 | 2 |\n    <span>\n"
                                   "      limit = 10 にします。\n", ["list", "list"], 1),
                                  ("- 設定\n    1. 画面を開きます。\n       | a | b |\n       |---|---|\n      <span>\n"
                                   "      limit = 10 にします。\n", ["html_block", "html_block"], 0)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-3:-1], rows)
                self.assertEqual(fail_count(text), count)

    def test_row_after_an_html_block_opened_four_or_more_columns_past_a_nested_item(self):
        """入れ子の項目の中身の列から4列以上先で読んだ HTML の形の行（CommonMark は段落の続き）のすぐあとで項目を抜ける行は、
        段落のあとの行と同じに読む（CommonMark と同じ。3.6.0 は HTML のブロックをその行で終えず、HTML と読んでいた）。"""
        for row, kind, count in (("      # limit = 10\n", "code", 0), ("      > limit = 10\n", "code", 0),
                                 ("      limit = 10 にします。\n", "list", 1)):
            text = "- 設定\n    1. 画面を開きます。\n           <div>a</div>\n" + row
            with self.subTest(row=row):
                self.assertEqual(kinds(text)[-2], kind)
                self.assertEqual(fail_count(text), count)

    def test_html_block_right_after_a_row_read_as_code_by_3_6_1(self):
        """3.6.0 が項目の本文と読み、3.6.1 が字下げのコードと読む行のすぐあとの HTML のブロックは、その項目を抜ける行の前で
        終える（CommonMark と同じ。そのあとの行は 3.6.0 と同じく本文）。"""
        for text in ("- 手順\n    1. 画面を開きます。\n       <!-- メモ -->\n      画面の右上の「設定」を押します。\n"
                     "  <img src=\"setting.png\" width=\"400\">\nlimit = 10 にします。\n",
                     "- 外\n    -     code\n  <img src=\"a.png\">\nlimit = 10 にします。\n",
                     "- 外\n    - 手順\n      # 見出し\n          code\n  <img src=\"a.png\">\nlimit = 10 にします。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-3:-1], ["html_block", "paragraph"])
                self.assertEqual(fail_count(text), 1)


class NestedDoubleMarkerTest(unittest.TestCase):
    """入れ子の行で、リストの記号のすぐあとに別のリストの記号を置いた項目（`1. - 詳細`）。"""

    def test_rows_of_the_item_are_read_as_before(self):
        """その項目の行は、引用の記号か HTML を置いた項目と同じく、3.6.0 と同じに読む（本文）。"""
        for text in ("- 外\n    1. - 詳細\n         <!-- メモ -->\n       limit = 10 にします。\n",
                     "- 外\n    1. - 孫の項目です。\n       # limit = 10\n",
                     "- 外\n    1. - 孫の項目です。\n       続きです。\n       > limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[1], "list")
                self.assertEqual(kinds(text)[-2], "list")
                self.assertEqual(fail_count(text), 1)

    def test_held_column(self):
        self.assertEqual(markdown_visibility._held_column("- 1. 手順"), 2)
        self.assertEqual(markdown_visibility._held_column("- 1. - 手順"), 5)
        self.assertEqual(markdown_visibility._held_column("1. - 手順"), 3)
        self.assertIsNone(markdown_visibility._held_column("- 手順"))
        self.assertIsNone(markdown_visibility._held_column("手順"))


class QuoteShortOfTheItemTest(unittest.TestCase):
    """項目の中身の列に届かない引用の記号の行（`1. 手順` のあとの1列目の `>`）。"""

    def test_rows_below_are_read_as_before(self):
        """そのあとの、項目の中身の列から字下げした行は、3.6.0 と同じく項目の本文（入れ子の項目と読まない）。"""
        text = "1. 手順\n>\n   ===\n    - 詳細 limit = 10\n"
        self.assertEqual(kinds(text)[3], "list")
        self.assertEqual(markdown_visibility.analyze_markdown(text)["lines"][3]["content"], " - 詳細 limit = 10")
        self.assertEqual(fail_count(text), 1)


class NestedMarkerNumberTest(unittest.TestCase):
    """番号が ASCII の数字でない記号。"""

    def test_full_width_digits(self):
        text = "- 手順です。\n    １. 準備します。\n       ```\n       limit = 10\n"
        self.assertEqual(kinds(text)[1:4], ["list"] * 3)
        self.assertEqual(fail_count(text), 1)
        self.assertIsNone(markdown_visibility._nested_marker("１. 準備します。"))

    def test_marker_pattern_that_takes_letters(self):
        """記号の正規表現を差し替えて英字の番号を取らせても、番号を数に直せない記号は入れ子の項目と読まない（例外を出さない）。"""
        pattern = re.compile(r"(?:[-+*]|[0-9a-z]{1,9}[.)])(?:[ \t]+|$)")
        with patch.object(markdown_visibility, "_CONTAINER_MARKER", pattern):
            self.assertIsNone(markdown_visibility._nested_marker("a. 準備します。"))
            markdown_visibility.analyze_markdown("- 手順です。\n    a. 準備します。\n")


class NestedReviewSecondLimitTest(unittest.TestCase):
    """CHANGELOG の 3.6.1 の「限界」と docs/limitations.md に書いた形の今の動き。"""

    def test_row_after_a_fence_in_an_item_read_at_the_start_of_its_row(self):
        """行頭で読んだ項目（空白2つと 1.）の中の囲みのあとの、項目より浅く4列以上字下げした行は、囲みの続きの字下げの
        コード（CommonMark は外の項目の段落。3.5.1 と 3.6.0 も同じ読み方）。"""
        text = "- 手順\n  1. 設定を開く。\n     ```\n     limit = 1\n     ```\n    limit = 10\n"
        self.assertEqual(kinds(text)[5], "code")
        self.assertEqual(fail_count(text), 0)

    def test_fence_in_a_nested_item_goes_on_past_rows_short_of_its_indent(self):
        """入れ子の項目の中の囲みは、項目の中身の列より浅い行でも閉じる行までコード（一番上の項目の中の囲みと同じ読み方。
        CommonMark は浅い行で囲みを終える）。"""
        text = "- 手順です。\n    - ```\n    limit = 10\n    ```\n"
        self.assertEqual(kinds(text)[1:4], ["code"] * 3)
        self.assertEqual(kinds("- ```\nlimit = 10\n```\n")[:3], ["code"] * 3)

    def test_lazy_row_then_a_row_back_at_the_item_column(self):
        """遅延の続きの行のあとで入れ子の項目の中身の列に戻った囲みの形の行は本文（3.6.0 も同じ。CommonMark は入れ子の項目の
        中の囲み）。"""
        text = "1. 手順です。\n    - 期限です。\n  続きの行です。\n      ```\n      limit = 10\n"
        self.assertEqual(kinds(text)[3:5], ["paragraph", "paragraph"])

    def test_fence_row_that_leaves_the_item_at_the_start_of_its_row_after_an_html_block(self):
        """行頭で読んだ2段目の項目の中の入れ子の項目の HTML のブロックのあとで、2段目の項目を抜けて1段目の項目に残る行は、
        3.6.0 と同じく項目の外の行と読むので、囲みの形の行も本文（CommonMark は1段目の項目の中の囲み。3.6.0 は HTML の
        ブロックを終えず、HTML と読んでいた）。"""
        text = "- 詳細\n   - 設定\n       - 確認\n         <div>\n    ~~~\n    limit = 10\n    ~~~\n    後の文です。\n"
        self.assertEqual(kinds(text)[4:8], ["paragraph"] * 4)
        self.assertEqual(fail_count(text), 1)

    def test_html_block_in_an_item_read_at_the_start_of_its_row(self):
        """行頭で読んだ項目の中の HTML のブロックは、項目より浅い行でも終えない（3.6.0 も同じ。CommonMark はその行で項目と
        ブロックを終える）。入れ子の項目の中の HTML のブロックは、その項目を抜ける行の前で終える。"""
        self.assertEqual(kinds("1. 手順です。\n   <div>\n後の文です。\n")[2], "html_block")
        self.assertEqual(kinds("- 手順\n    - 期限\n      <div>\n  後の文です。\n")[3], "list")

    def test_wide_marker_at_the_start_of_a_row(self):
        """行頭で読んだ項目の記号のあとに空白が5つ以上あると、1行目は項目の本文（3.6.0 も同じ。CommonMark は字下げのコード）。
        入れ子の行の同じ形の項目の1行目は字下げのコード。"""
        for text in ("   -      コードです。\n", "- 手順\n  -      コードです。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[text.count("\n") - 1], "list")
        self.assertEqual(kinds("- 手順\n    -      コードです。\n")[1], "code")

    def test_lazy_row_after_a_blank_row_in_a_nested_item(self):
        """入れ子の項目の中の空行のあとの段落、リンクの参照の定義、孫の項目のすぐあとで、全部の項目を抜ける行、2段を一度に
        抜けるリストの記号の行、項目を抜ける行は、段落の続き（3.6.0 と CommonMark は字下げのコード）。"""
        for text, kind in (("10.  手順\n       - 詳細です。\n\n         本文の段落です。\n    # limit = 10\n", "paragraph"),
                           ("- 設定\n    1. 画面を開きます。\n\n       - 孫の項目です。\n      - limit = 10 にします。\n", "list"),
                           ("- 設定\n    1. 画面を開きます。\n\n       [a]: https://example.com\n"
                            "      limit = 10 にします。\n", "list")):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], kind)
                self.assertEqual(fail_count(text), 1)

    def test_row_after_an_html_block_with_an_ordered_marker_that_does_not_open_an_item(self):
        """空行で終わった HTML のブロックのすぐ前の本文に、段落を割り込めない番号（1以外）の記号の行があると、空行のあとの行を
        その記号の項目から数えるので、本文と読む（3.6.0 と CommonMark は字下げのコード）。"""
        text = ("- 確認してください。\n    1. 手順です。\n\n        値を変えます。\n        10)  期限は10日です。\n            </div>\n\n"
                "                - limit = 10\n")
        self.assertEqual(kinds(text)[-2], "list")
        self.assertEqual(fail_count(text), 1)

    def test_setext_underline_short_of_the_nested_item(self):
        """入れ子の項目の中身の列に届かない Setext の下線の形の行は、上の行を見出しにする（3.6.0 も同じ。CommonMark は項目の
        段落の続き）。"""
        self.assertEqual(kinds("- 外\n\t- 手順\n\t本文です。\n\t===\n")[1:4], ["heading", "heading", "heading_underline"])


class QuoteRowsTimingTest(unittest.TestCase):
    """引用の記号の多い行を読む時間（項目の記号のない行では、引用の記号を読み直さない）。"""

    def test_quote_rows(self):
        text = "> > > > > > この機能は、ログを集めます。\n" * 20000
        clock = timing_clock()
        start = clock()
        markdown_visibility.analyze_markdown(text)
        limit, detail = paced_limit(2.0, clock() - start)
        self.assertLess(clock() - start, limit, detail)


if __name__ == "__main__":
    unittest.main()
