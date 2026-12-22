"""3.6.1: issue #109 の直しの、4回目の見直しで見つかった形。

3回目の見直しの直しのあとに、作った文書と、読み方の状態を組み合わせた文書を 3.6.0、CommonMark（markdown-it-py）、cmark の
決まりを足した markdown-it-py で読み比べ、3.6.1 だけが違う読み方をする形を探して、次のように直した。どの試験も、試験の形を
読み分ける決まりを外すと落ちる。

- 入れ子の項目の中の HTML のブロックのあとで、行頭で読んだ項目を抜けて外の項目の中で囲みを開く行は、3.6.0 も HTML と読んだ
  ブロックなら、そのブロックの続きと読む（3.6.0 と同じ。囲みを開くと、項目を抜ける行でも終えず、文書の終わりまでをコードと
  読んでいた）。
- 段落のすぐあとの1以外の番号の行は、引用の記号や HTML が続いても項目を開かない（CommonMark は段落の続き）。段落のすぐあとの、
  4列以上字下げした HTML の行（3.6.0 と同じく HTML のブロックの始まり）や表のあとも同じ。
- 入れ子の項目を開く行の中身の `===` と `|---|` は、Setext の下線と表の区切りと読まない。入れ子の項目の記号の行は、3.6.0 も
  同じ表を読むとき（外の項目の本文と読んだその行と、次の区切りの行の列の数が同じとき）だけ、表の見出しにする。記号の行が空の
  項目の中で、区切りの行が項目の中身の列に届かない表のすぐあとの HTML のブロックは、3.6.0 と同じく空行まで続く。
- 記号の行が空の項目の中の段落のあとの、項目より浅い下線の形の行は下線と読まない（CommonMark と同じ）。区切り線のすぐあとの
  HTML のブロックは浅い行の前で終える。3.6.0 が字下げのコードと読んだ囲み、見出しのあとの行と、すぐ下の `- <div>` の行は、
  3.6.0 と同じに読む。
- 入れ子の項目の字下げに届かない段落の続きの行のあとは、その段落を下線の形の行で分けない。記号を2つ置いた行のあとも、外の
  項目の列を使う。
- 入れ子の項目の段落のあとでその項目を抜けて外の項目に残る行は、残る項目から4列以上字下げしていても、3.6.0 と同じく段落の
  続きと読む（入れ子の深さによらない。CommonMark の仕様の文と同じで、markdown-it-py は字下げのコードと読む）。HTML の形の行と、3.6.0 が字下げのコードと読んだ行、HTML のブロックの
  あとの行は、字下げのコード。
- 3.6.0 が字下げのコードと読んだかを確かめるときに、同じ行を何度もさかのぼらない（20,000行の文書で36秒から70秒かかっていた）。

文はすべて合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import markdown_visibility  # noqa: E402
import yomiyasu_diff  # noqa: E402
from portable import paced_limit, timing_clock  # noqa: E402


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


def fail_count(old):
    return yomiyasu_diff.diff(old, old.replace("limit = 10", "limit = 20"))["fail_on_meaning_risk_count"]


class FenceAfterHtmlBlockTest(unittest.TestCase):
    """入れ子の項目の中の HTML のブロックのあとで、行頭で読んだ項目を抜けて囲みを開く行。"""

    def test_block_that_3_6_0_read_as_html(self):
        """3.6.0 も HTML と読んだブロックは、囲みの形の行でも続け、空行で終える。そのあとの行は本文と見出し（3.6.0 と同じ。
        CommonMark は囲みを開き、項目を抜ける行で終える）。"""
        text = "- 手順\n  - 設定\n    - 画面を開く\n    <div>\n  ```\n\nlimit = 10 です。\n\n## 次の節\n\n本文です。\n"
        self.assertEqual(kinds(text)[3:11], ["html_block", "html_block", "html_block", "paragraph", "blank", "heading",
                                             "blank", "paragraph"])
        self.assertEqual(fail_count(text), 1)

    def test_block_that_3_6_0_read_as_indented_code(self):
        """3.6.0 が字下げのコードと読んだブロックのあとは、囲みを開く（3.6.0 と CommonMark も囲み）。"""
        text = "+ 確認します。\n  - 手順です。\n      - 設定です。\n\n        </div>\n  ~~~\n\n    limit = 10\n"
        self.assertEqual(kinds(text)[4:8], ["html_block", "code", "code", "code"])
        self.assertEqual(fail_count(text), 0)


class OrderedRowAfterParagraphTest(unittest.TestCase):
    """段落のすぐあとの1以外の番号の行（CommonMark は段落の続き）。"""

    def test_row_with_a_quote_marker(self):
        """`2. >` の行のあとの1以外の番号の行も項目を開かず、その中の囲みは段落の続き（3.6.0 と CommonMark と同じ）。"""
        text = "- 手順\n    2. > 注意です。\n    2. ~~~\n       limit = 10\n       ~~~\n\n設定は以上です。\n"
        self.assertEqual(kinds(text)[2:5], ["list", "list", "list"])
        self.assertEqual(fail_count(text), 1)

    def test_row_with_html(self):
        """`3. <div>` の行のあとの1以外の番号の項目の、空行のあとの行は字下げのコード（3.6.0 と CommonMark と同じ）。"""
        text = "1. 手順\n    3. <div>\n    4. 設定\n\n       limit = 10\n"
        self.assertEqual(kinds(text)[4], "code")
        self.assertEqual(fail_count(text), 0)

    def test_row_after_html_read_four_or_more_columns_past_the_item(self):
        """4列以上字下げした HTML の行（3.6.0 と同じく HTML のブロックの始まり）のあとも、段落のあとと同じに読む。"""
        text = "- 手順\n      <!-- メモ -->\n    2. ~~~\n       limit = 10\n       ~~~\n"
        self.assertEqual(kinds(text)[2:5], ["list", "list", "list"])
        self.assertEqual(fail_count(text), 1)

    def test_row_after_a_table(self):
        """項目の中の表のすぐあとの1以外の番号の行も項目を開かない（3.6.0 と同じ。CommonMark は表を段落と読み、その続き）。"""
        text = ("- 設定の一覧です。\n    | 項目 | 値 |\n    |---|---|\n    | limit | 10 |\n    2. 次に保存します。\n"
                "        ~~~\n        limit = 10\n        ~~~\n")
        self.assertEqual(kinds(text)[4:8], ["list", "list", "list", "list"])
        self.assertEqual(fail_count(text), 1)


class MarkerRowTest(unittest.TestCase):
    """入れ子の項目を開く行と、表。"""

    def test_underline_shaped_content(self):
        """`2. ===` の行は Setext の下線と読まず、上の行を見出しにしない（3.6.0 と同じ。CommonMark は段落の続き）。"""
        for text in ("- 手順です。\n    > 注意です。\n    2. ===\n    [a]: /u \"limit = 10\"\n",
                     "- 手順です。\n    > 注意です。\n    2. ===\n           limit = 10 にします。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[:4], ["list"] * 4)
                self.assertEqual(fail_count(text), 1)

    def test_delimiter_shaped_content(self):
        """`1. |---|---|` の行は表の区切りと読まない（3.6.0 と同じ。CommonMark は段落の続き）。"""
        text = "> 注意です。\n10) | 項目 | 値 |\n    1. |---|---|\n    [a]: /u \"limit = 10\"\n"
        self.assertEqual(kinds(text)[1:4], ["list"] * 3)
        self.assertEqual(fail_count(text), 1)

    def test_marker_row_that_3_6_0_read_as_text(self):
        """入れ子の項目の記号の行（3.6.0 は記号を含めて外の項目の本文と読み、列の数が区切りの行と違う）は、表の見出しにしない
        （3.6.0 と同じ。CommonMark は段落）。"""
        for text in ("- 手順です。\n    - | 項目 | 値 |\n    |---|---|\n    [a]: /u \"limit = 10\"\n",
                     "- 手順です。\n    - | 項目 | 値 |\n      |---|---|\n      [a]: /u \"limit = 10\"\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[1:4], ["list"] * 3)
                self.assertEqual(fail_count(text), 1)

    def test_marker_row_that_3_6_0_read_as_a_table(self):
        """3.6.0 も同じ表を読む記号の行は表の見出しで、そのあとの行も 3.6.0 と同じに読む。"""
        text = "- 設定\n    - 項目|値\n-|-\n<span>\n\n    limit = 10 にします。\n"
        self.assertEqual(kinds(text)[1:6], ["table", "table", "html_block", "html_block", "paragraph"])
        self.assertEqual(fail_count(text), 1)
        self.assertEqual(kinds("- 手順です。\n    - 項目 | 値\n      --- | ---\n      limit | 10\n")[1:4], ["table"] * 3)

    def test_html_block_right_after_a_table_that_3_6_0_read_in_the_outer_item(self):
        """記号の行が空の項目の中の、入れ子の項目の記号の行から始まる表で、区切りの行が項目の中身の列に届かないもの（3.6.0 は
        外の項目の本文の表。CommonMark は入れ子の項目の段落）のすぐあとの HTML のブロックは、浅い行でも終えず、3.6.0 と同じく
        空行まで続く。区切りの行が外の項目の中身の列にある表のあとは、浅い行の前で終える。"""
        text = "-\n    - 項目|値\n -|-\n      <span>\n  limit = 10\n"
        self.assertEqual(kinds(text)[3:5], ["html_block", "html_block"])
        self.assertEqual(fail_count(text), 0)
        text = "- 設定です。\n    - 項目|値\n  -|-\n      <span>\n  limit = 10\n"
        self.assertEqual(kinds(text)[3:5], ["html_block", "list"])
        self.assertEqual(fail_count(text), 1)


class EmptyItemTest(unittest.TestCase):
    """記号の行が空の項目。"""

    def test_underline_shaped_row_short_of_the_item(self):
        """項目の中の段落のあとの、項目より浅い下線の形の行は下線と読まない（CommonMark と同じ）。"""
        for text, rows in (("-\n     手順です。\n-\n    limit = 10\n", [1, 3]),
                           ("1.\n      手順です。\n===\n    limit = 10\n", [1])):
            with self.subTest(text=text):
                self.assertEqual([kinds(text)[row] for row in rows], ["list"] * len(rows))
                self.assertNotIn("heading", kinds(text))
                self.assertEqual(fail_count(text), 1)

    def test_html_block_right_after_a_thematic_break(self):
        """区切り線のすぐあとの、4列以上字下げした HTML のブロック（3.6.0 は字下げのコード）は、浅い行の前で終える。"""
        text = "-\n  ***\n     <div>\nlimit = 10 です。\n"
        self.assertEqual(kinds(text)[2:4], ["html_block", "paragraph"])
        self.assertEqual(fail_count(text), 1)

    def test_fence_that_3_6_0_read_as_indented_code(self):
        """3.6.0 が字下げのコードと読んだ囲みは、項目を抜ける行で終える（3.6.0 と同じ）。閉じの形の行は先読みしない。"""
        text = "-\n     ```\nlimit = 10\n```\n"
        self.assertEqual(kinds(text)[2], "paragraph")
        self.assertEqual(fail_count(text), 1)
        text = "-\n     ```\n```\nlimit = 10\n"
        self.assertEqual(kinds(text)[3], "code")
        self.assertEqual(fail_count(text), 0)

    def test_rows_that_3_6_0_read_as_indented_code(self):
        """すぐ下の `- <div>` の行と、3.6.0 が字下げのコードと読んだ見出しのあとの行は、字下げのコード（3.6.0 と同じ）。"""
        for text, row in (("-\n     - <div>\n      limit = 10\n", 2), ("-\n     # 見出し\n      limit = 10 にします。\n", 2)):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[row], "code")
                self.assertEqual(fail_count(text), 0)


class LazyRowTest(unittest.TestCase):
    """入れ子の項目の字下げに届かない段落の続きの行のあとと、記号を2つ置いた行のあと。"""

    def test_no_split_after_a_lazy_row(self):
        """続きの行のあとの、入れ子の項目の中身の列の行と区切り線の形の行は、リンクの参照の定義と下線にしない（3.6.0 と同じ）。"""
        text = "- 手順\n    - 設定を開きます。\n  続きです。\n      [注意]: /u \"limit = 10\"\n      ---\n"
        self.assertEqual(kinds(text)[3], "list")
        self.assertEqual(fail_count(text), 1)

    def test_column_of_the_outer_item_after_two_markers(self):
        """`1. - 設定` の行のあとの、外の項目から4列字下げした行は本文（3.6.0 と CommonMark と同じ）。"""
        text = "- 手順\n  1. - 設定\n       - ```\n    limit = 10\n"
        self.assertEqual(kinds(text)[3], "paragraph")
        self.assertEqual(fail_count(text), 1)


class LeaveToOuterItemTest(unittest.TestCase):
    """入れ子の項目の段落のあとで、その項目を抜けて外の項目に残り、残る項目から4列以上字下げした行（入れ子の深さによらない）。"""

    def test_rows_read_as_paragraph_text(self):
        """囲み、引用、見出し、区切り線の形の行は、3.6.0 と同じく段落の続き（CommonMark の仕様の文と同じ。markdown-it-py は
        字下げのコード）。"""
        for text in ("- 外\n    1. 詳細です。\n      > limit = 10\n", "- 外\n    1. 詳細です。\n      # limit = 10\n",
                     "- 外\n    1. 詳細です。\n      ***\n      limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[2:-1], ["list"] * (len(text.split("\n")) - 3))
                self.assertEqual(fail_count(text), 1)
        for text in ("- 手順\n    1. 設定を開きます。\n      ```\n      limit = 10\n      ```\n",
                     "- 外\n    1. 詳細\n      続きの行です。\n      ```\n      limit = 10\n      ```\n",
                     "- 外\n    1. 手順です。\n      > q\n  <img src=\"a.png\">\nlimit = 10 にします。\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[2:-2], ["list"] * (len(text.split("\n")) - 4))

    def test_rows_leaving_two_levels(self):
        """2段を一度に抜けて外の項目に残る行も同じ。引用と見出しの形は段落の続きで、HTML の形は字下げのコード（markdown-it-py は
        どれも字下げのコード）。"""
        head = "- 外\n    1. 手順です。\n        - 詳細です。\n"
        for row in ("      > limit = 10\n", "      # limit = 10\n"):
            with self.subTest(row=row):
                self.assertEqual(kinds(head + row)[3], "list")
                self.assertEqual(fail_count(head + row), 1)
        self.assertEqual(kinds(head + "      <div>limit = 10\n")[3], "code")
        self.assertEqual(fail_count(head + "      <div>limit = 10\n"), 0)

    def test_rows_read_as_indented_code(self):
        """HTML の形の行（3.6.0 は HTML のブロック）と、3.6.0 が字下げのコードと読んだ行、HTML のブロックのあとの行は、字下げ
        のコード。"""
        for text in ("- 外\n    1. 詳細です。\n      <div>limit = 10\n",
                     "- 外の項目です。\n    - 手順です。\n\n        1. 期限です。\n          <div>limit = 10\n",
                     "- 外\n    1. 手順です。\n\n      > limit = 10\n",
                     "- 外\n    1. 手順です。\n       <!-- メモ -->\n      > limit = 10\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[-2], "code")
                self.assertEqual(fail_count(text), 0)


class LongRunTest(unittest.TestCase):
    """3.6.0 が字下げのコードと読んだかを確かめる行が長く続く文書。"""

    def test_long_runs_finish_quickly(self):
        texts = ["段落です。\n2. 項目です。\n" + "       limit = 10\n" * 20000,
                 "- 手順です。\n> 注意です。\n" + "      limit = 10\n" * 20000,
                 "- 手順です。\n    - 設定です。\n" + "        <!-- メモ -->\n" * 20000,
                 "段落です。\n2. 項目です。\n" + "       ```\n       limit = 10\n       ```\n" * 6666]
        for text in texts:
            with self.subTest(head=text[:24]):
                clock = timing_clock()
                started = clock()
                markdown_visibility.analyze_markdown(text)
                elapsed = clock() - started
                limit, detail = paced_limit(2.0, elapsed)
                self.assertLess(elapsed, limit, detail)


if __name__ == "__main__":
    unittest.main()
