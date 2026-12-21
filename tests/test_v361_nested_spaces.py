"""3.6.1: issue #109 の直しで読み方が変わる、空白で字下げした入れ子の形と、限界に書いた形の今の動き。

#109 の直しは、項目の中身の列より先に置いた引用の記号とリストの記号を入れ物の記号と読む。タブを4列ごとのタブ位置まで広げた行と
同じに読むので（3.6.0）、空白4つか5つで字下げした同じ形と、空白2つか3つずつで入れ子にした3段目以降の項目の読み方も変わる。
CommonMark（markdown-it-py）と同じ読み方になる形と、項目を抜けた行のあとに閉じの形の行があれば、その閉じまでをコードと読む
決まり（前のバージョンから。docs/limitations.md の「3.5.0 で直した候補と検査」）のために CommonMark と違う読み方になる形の両方を、
今の動きとして固める。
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
    return [(row["kind"], row["list_item"], row["quote_depth"])
            for row in markdown_visibility.analyze_markdown(text)["lines"]]


def expanded(text):
    return "\n".join(line.expandtabs(4) for line in text.split("\n"))


def found_lines(text, rule):
    return [item["line"] for item in yomiyasu_lint.lint_text(text)["findings"] if item["rule"] == rule]


def risks(old):
    result = yomiyasu_diff.diff(old, old.replace("limit = 10", "limit = 20"))
    return [(risk["kind"], risk.get("subkind")) for risk in result["meaning_risks"]], result["fail_on_meaning_risk_count"]


class CommonMarkReadingTest(unittest.TestCase):
    """CommonMark と同じ読み方になる形（3.6.0 と読み方が変わる）。"""

    def test_fence_in_a_nested_item_after_spaces_and_a_tab(self):
        """空白4つの入れ子の項目のあとの、タブと空白2つの囲み。3.6.0 は本文と読み、3.5.1 と CommonMark はコードと読む。"""
        text = "- 外\n    - 手順\n\t  ```\n\t  {}\n\t  ```\n".format(SENTENCE)
        self.assertEqual(kinds(text)[2:5], ["code"] * 3)
        self.assertEqual(found_lines(text, "metaphor_verb"), [])
        self.assertEqual(readings(text), readings(expanded(text)))

    def test_quote_after_four_spaces_in_an_item(self):
        """項目の中の空白4つのあとの `>` は引用（3.6.0 までは項目の本文）。lint は引用の中の語を見ない。"""
        text = "- 手順\n    > この施策は売上を大きく押し上げる起爆剤になる。\n"
        self.assertEqual(readings(text)[1], ("list", True, 1))
        self.assertEqual(found_lines(text, "slop_vocabulary"), [])

    def test_paragraph_after_eight_spaces_in_a_nested_item(self):
        """MkDocs のように空白4つで入れ子にした項目の、空白8つの段落は本文（3.6.0 までは字下げのコード）。lint の対象になる。"""
        text = "1. 手順\n\n    詳細です。\n\n    - 子項目\n\n        {}\n".format(SENTENCE)
        self.assertEqual(kinds(text)[6], "list")
        self.assertEqual(found_lines(text, "metaphor_verb"), [7])


class DeeperLevelsTest(unittest.TestCase):
    """空白2つか3つずつで入れ子にした3段目以降の項目と、2段目の項目の下の引用（3.6.0 までは記号ごと本文と読んでいた）。"""

    def test_markers_of_deeper_items_are_not_part_of_the_text(self):
        cases = (
            "- 方針\n  - 期限\n    - 締切\n      - 担当\n",
            "1. 方針\n   1. 期限\n      1. 締切\n         1. 担当\n",
            "* 方針\n  * 期限\n    * 締切\n",
            "1. 方針\n   - 期限\n     - 締切\n",
            "- 方針\n    - 期限\n        - 締切\n",
        )
        for text in cases:
            with self.subTest(text=text):
                rows = [row for row in markdown_visibility.analyze_markdown(text)["lines"] if row["kind"] != "blank"]
                self.assertEqual([row["content"] for row in rows], ["方針", "期限", "締切", "担当"][:len(rows)])
                self.assertEqual({row["kind"] for row in rows}, {"list"})

    def test_findings_at_the_start_of_a_third_level_item(self):
        """文の初めを見る指摘は、1段目の項目と同じく3段目の項目にも出る。"""
        self.assertEqual(found_lines("- 重要なのは、速度です。\n", "meta_filler"), [1])
        self.assertEqual(found_lines("- 方針\n  - 期限\n    - 重要なのは、速度です。\n", "meta_filler"), [3])

    def test_quote_under_a_second_level_item(self):
        """2段目の項目の下の `>` は引用。引用の中の文には、行頭の引用と同じく、引用の外の文にだけ出す指摘（pause_comma）が出ない。"""
        sentence = "この機能は、ログを集めます。"
        quoted = "- 方針\n  - 期限\n    > {}\n".format(sentence)
        self.assertEqual(readings(quoted)[2], ("list", True, 1))
        self.assertEqual(found_lines(quoted, "pause_comma"), [])
        self.assertEqual(found_lines("> {}\n".format(sentence), "pause_comma"), [])
        self.assertEqual(found_lines("- 方針\n  - 期限\n    - {}\n".format(sentence), "pause_comma"), [3])


class ClosingShapedRowLimitTest(unittest.TestCase):
    """閉じの形の行を閉じと読む決まりのために、CommonMark と違う読み方になる形（docs/limitations.md の 3.6.1 の節）。

    CommonMark では、入れ子の項目の中身の列に届かない行で項目が終わり、囲みも終わる。yomiyasu は、閉じの形の行が続くときは
    その行までを囲みの中と読む。
    """

    def test_rows_before_a_closing_shaped_row_are_code(self):
        cases = (
            # 空白4つで入れ子にした項目の囲み（K5）
            ("- 手順\n\n    - ~~~\n    limit = 10\n    ~~~\n", [3, 4, 5]),
            # 空白4つの入れ子の項目の中の、空白8つで開いた囲み
            ("- 外\n    - 手順\n\n        ```\n    count = 1\n    limit = 10\n        ```\n", [4, 5, 6, 7]),
        )
        for text, code in cases:
            with self.subTest(text=text):
                got = kinds(text)
                self.assertEqual([got[i - 1] for i in code], ["code"] * len(code))
                found, fail = risks(text)
                self.assertIn(("protected", "code"), found)
                self.assertNotIn(("number", "replaced"), found)
                self.assertEqual(fail, 0)
        text = "- 外\n    - 手順\n\n        ```\n    count = 1\n    {}\n        ```\n".format(SENTENCE)
        self.assertEqual(found_lines(text, "metaphor_verb"), [])

    def test_closing_shaped_row_at_column_zero(self):
        """タブで入れ子にした項目の中の囲みのあとの、行頭の閉じの形の行は閉じと読む。CommonMark はここで項目が終わり、
        新しい囲みを開く。そのため、あとの本文とコードの読み方が CommonMark と入れ替わる。"""
        text = "- 外\n\t- 手順\n\t\t```\n\t\tcode\n```\n本文\n```\n{}\n".format(SENTENCE)
        self.assertEqual(kinds(text)[2:8], ["code", "code", "code", "paragraph", "code", "code"])
        self.assertEqual(found_lines(text, "metaphor_verb"), [])
        text = "- 外\n\t- 手順\n\t\t```\n```\n{s}\n```\n{s}\n".format(s=SENTENCE)
        self.assertEqual(found_lines(text, "metaphor_verb"), [5])


if __name__ == "__main__":
    unittest.main()
