"""3.5.0: lint の Markdown の読み方（issue #89）と、スライドの見出しの単引用符（issue #93）。

issue #89: コードの囲み（バッククォート3つか波線3つ）の中の行から、囲みを開いた行の引用とリスト項目の分だけを外して閉じを探す。
コードの中の「- ```」「> ```」は閉じではない。リスト項目の中で開いた囲みは、閉じを省いても、項目を抜けた行（字下げが項目に
届かない、空行でない行）の前で終わり、その行は改めて読む。ただし、同じ項目の中にあとで閉じの行があるとき（字下げの足りない
コードの行）は、3.4.1 と同じく閉じまでをコードに読む。
issue #93: --doc-type slides の「#」の見出しで、対になった半角の単引用符（'甲、乙'）の中の読点を slide_comma に出さない。
語の中のアポストロフィー（It's）は引用の開きと読まない。

文はすべて合成の文（issue の表の形と、直すときに作った文）。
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


def lines_of(text, rule="metaphor_verb", doc_type=None):
    result = yomiyasu_lint.lint_text(text, doc_type=doc_type)
    return [item["line"] for item in result["findings"] if item["rule"] == rule]


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


class FenceInContainersTests(unittest.TestCase):
    """issue #89 の回帰の試験の案（5行）と、同じ形の引用と順序付きのリスト。"""

    def test_issue_table(self):
        cases = (
            ("```\n- ```\n" + SENTENCE + "\n```\n", []),
            ("```\n> ```\n" + SENTENCE + "\n```\n", []),
            ("- ```\n  code\n\n" + SENTENCE + "\n", [4]),
            ("- ```\n  code\n\n  " + SENTENCE + "\n", []),
            ("```\ncode\n```\n" + SENTENCE + "\n", [4]),
        )
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(lines_of(text), expected)

    def test_marker_lines_inside_code_stay_code(self):
        for text in ("```\n- ```\n" + SENTENCE + "\n```\n", "```\n> ```\n" + SENTENCE + "\n```\n",
                     "```\n1. ```\n" + SENTENCE + "\n```\n", "~~~\n- ~~~\n" + SENTENCE + "\n~~~\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[:4], ["code"] * 4)
        # 閉じのあとの本文は本文のまま（コードの中の印で囲みが閉じず、閉じの行で新しい囲みも開かない）
        self.assertEqual(lines_of("```\n- ```\nx\n```\n" + SENTENCE + "\n"), [5])

    def test_quote_fence_removes_only_its_own_quote(self):
        for text in ("> ```\n> - ```\n> " + SENTENCE + "\n> ```\n", "> ```\n> > ```\n> " + SENTENCE + "\n> ```\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[:4], ["code"] * 4)
        # 引用の印のない行は、3.4.1 と同じく囲みを終える
        self.assertEqual(kinds("> ```\n> code\n" + SENTENCE + "\n")[:3], ["code", "code", "paragraph"])

    def test_unclosed_fence_ends_with_its_list_item(self):
        self.assertEqual(kinds("1. ```\n   code\n\n" + SENTENCE + "\n")[:4], ["code", "code", "code", "paragraph"])
        self.assertEqual(kinds("- ```\n  code\n- " + SENTENCE + "\n")[:3], ["code", "code", "list"])
        self.assertEqual(kinds("> - ```\n>   code\n>\n> " + SENTENCE + "\n")[:4], ["code", "code", "code", "quote"])
        self.assertEqual(lines_of("- ```\n  code\n- " + SENTENCE + "\n"), [3])

    def test_tab_keeps_the_next_line_in_an_unclosed_list_fence(self):
        for marker, indent in (("- ", "\t"), ("1. ", " \t")):
            with self.subTest(marker=marker, indent=indent):
                inside = " " * len(marker) + SENTENCE
                text = f"{marker}```text\n{indent}設定値\n{inside}\n{SENTENCE}\n"
                self.assertEqual(kinds(text)[:4], ["code", "code", "code", "paragraph"])
                self.assertEqual(lines_of(text), [4])

    def test_tab_stops_in_a_quoted_list_include_the_quote_prefix(self):
        for prefix in (">\t", "> \t"):
            with self.subTest(prefix=prefix):
                self.assertEqual(kinds(f"> - ```\n{prefix}code\n>   text\n")[2], "code")
                self.assertEqual(kinds(f"> 1. ```\n{prefix}code\n>    text\n")[2], "quote")

    def test_tab_after_the_list_marker_sets_the_fence_indent(self):
        self.assertEqual(kinds("> 1.\t```\n> \t code\n>    text\n")[2], "quote")
        self.assertEqual(kinds("> 1.\t```\n> \t    code\n>       text\n")[2], "code")

    def test_tab_indented_closing_marker_reads_like_spaces(self):
        # 3.6.0 から、タブで字下げした閉じの行は、空白4つで字下げした閉じの行と同じく囲みを閉じる（3.5.0 と 3.5.1 はコードのまま）
        self.assertEqual(kinds("- ```\n\t```\n  text\n")[2], "list")
        self.assertEqual(lines_of("-\t```text\n \t```\n    " + SENTENCE + "\n"), [3])

    def test_closed_fence_in_list_item(self):
        text = "- 手順\n  ```\n  - " + SENTENCE + "\n  ```\n  " + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:5], ["list", "code", "code", "code", "list"])
        self.assertEqual(lines_of(text), [5])
        text = "> - ```\n>   code\n>   ```\n> " + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:4], ["code", "code", "code", "quote"])

    def test_code_that_lost_its_indent_keeps_older_reading(self):
        """同じ項目の中にあとで閉じの行があれば、字下げの足りない行も 3.4.1 と同じくコードに読む。"""
        text = "1. 例:\n   ```python\n# " + SENTENCE + "\n    x = 1\n\n# " + SENTENCE + "\n   ```\n" + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:8], ["list"] + ["code"] * 6 + ["paragraph"])
        self.assertEqual(lines_of(text), [8])

    def test_list_marker_inside_code_does_not_start_a_list(self):
        """コードの中の「- 」は、囲みを閉じたあとの行の箇条の字下げを変えない。"""
        text = "- 項目\n\n  ```diff\n  - old\n  + new\n  ```\n\n  続きの文です。\n"
        self.assertEqual(kinds(text)[7], "list")

    def test_mixed_containers_keep_older_reading(self):
        """リストの印のあとに引用の印がある囲み（- > ```）は、3.4.1 と同じ読み方。"""
        self.assertEqual(kinds("- > ```\n  > code\n  > ```\n" + SENTENCE + "\n")[:4], ["code", "code", "code", "paragraph"])


class FenceDiffTests(unittest.TestCase):
    """diff も同じ読み方を使う（コードの中の変化と、本文の数値の変化）。"""

    def risks(self, old, new):
        result = yomiyasu_diff.diff(old, new)
        return [(risk["kind"], risk.get("subkind")) for risk in result["meaning_risks"]]

    def test_code_line_after_marker_is_code_in_diff(self):
        found = self.risks("```\n- ```\n締切は3日です。\n```\n", "```\n- ```\n締切は5日です。\n```\n")
        self.assertIn(("protected", "code"), found)
        self.assertNotIn(("number", "replaced"), found)

    def test_number_after_a_tab_in_a_list_fence_is_code(self):
        old = "- ```text\n\t設定値\n  締切は3日です。\n"
        found = self.risks(old, old.replace("3日", "5日"))
        self.assertIn(("protected", "code"), found)
        self.assertNotIn(("number", "replaced"), found)

    def test_prose_after_unclosed_list_fence_is_prose_in_diff(self):
        found = self.risks("- ```\n  code\n\n締切は3日です。\n", "- ```\n  code\n\n締切は5日です。\n")
        self.assertIn(("number", "replaced"), found)
        self.assertNotIn(("protected", "code"), found)


class SlideHeadingSingleQuoteTests(unittest.TestCase):
    """issue #93: スライドの見出しの、対になった半角の単引用符の中の読点。"""

    def slide_lines(self, heading):
        return lines_of("# 発表資料\n\n" + heading + "\n", rule="slide_comma", doc_type="slides")

    def test_comma_inside_single_quotes_is_not_a_candidate(self):
        self.assertEqual(self.slide_lines("## '甲、乙' の確認"), [])
        self.assertEqual(self.slide_lines("## '甲，乙'の確認"), [])

    def test_controls(self):
        self.assertEqual(self.slide_lines("## 甲、乙 の確認"), [3])
        self.assertEqual(self.slide_lines('## "甲、乙" の確認'), [])
        self.assertEqual(self.slide_lines("## It's 甲、乙 の確認"), [3])
        self.assertEqual(self.slide_lines("## '甲、乙 の確認"), [3])
        self.assertEqual(self.slide_lines("## users' 甲、乙 の確認"), [3])
        self.assertEqual(self.slide_lines("## It's 甲、乙 isn't"), [3])

    def test_comma_outside_the_quotes_is_still_a_candidate(self):
        result = yomiyasu_lint.lint_text("# 発表資料\n\n## '甲、乙' の確認、追加\n", doc_type="slides")
        found = [item for item in result["findings"] if item["rule"] == "slide_comma"]
        self.assertEqual([item["line"] for item in found], [3])
        self.assertIn("「…の確認、」", found[0]["message"])

    def test_one_line_bullets_are_unchanged(self):
        """1行の箇条は 3.4.1 と同じ結果（単引用符を伏せるのは「#」の見出しだけ）。"""
        self.assertEqual(self.slide_lines("- まず、'x' から始める"), [3])
        self.assertEqual(self.slide_lines("- 'それは、' と言う"), [])

    def test_other_doc_types_do_not_report(self):
        self.assertEqual(lines_of("# 発表資料\n\n## 甲、乙 の確認\n", rule="slide_comma"), [])


if __name__ == "__main__":
    unittest.main()
