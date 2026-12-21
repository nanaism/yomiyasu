"""3.6.1: リスト項目の中身の列より先に置いた引用の記号とリストの記号を、行頭に置いた記号と同じく入れ物の記号と読む（issue #109）。

3.6.0 からタブを4列ごとのタブ位置まで広げて読むので（issue #104）、`- 手順` の項目の中の空行のあとの、タブ1つで字下げした行（4列）は
項目の中の行になった。項目にとどまる行は項目の字下げ（2列）だけを外して読んでいたので、その先の `> ` や `- ` を入れ物の記号と読まず、
`\t> ~~~` や `\t- ~~~` で開いた囲みの中の行を本文として検査していた。3.5.1 はタブ1つの行を項目の外の字下げのコードと読み、たまたま
検査から外していた。空白4つか5つで字下げした同じ行は、3.5.1 も 3.6.0 も本文と読んでいた（CommonMark はどれも項目の中の引用か
入れ子の項目で、その中の囲みはコード）。こうして読んだ入れ子の項目の中身の列は、その項目の続きの行（記号の次の行で開いた囲み、
閉じのあとの本文）にも使う。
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


def metaphor_lines(text):
    return [item["line"] for item in yomiyasu_lint.lint_text(text)["findings"] if item["rule"] == "metaphor_verb"]


def risks(old, new):
    result = yomiyasu_diff.diff(old, new)
    return [(risk["kind"], risk.get("subkind")) for risk in result["meaning_risks"]], result["fail_on_meaning_risk_count"]


def code_line(template):
    """{s} を置いた行の番号（1から）。"""
    return template.split("\n").index(next(row for row in template.split("\n") if "{s}" in row)) + 1


QUOTE = "- 手順\n\n\t> ~~~\n\t> {s}\n\t> ~~~\n"
NESTED = "- 手順\n\n\t- ~~~\n\t  {s}\n\t  ~~~\n"


def fenced_forms():
    """CommonMark では {s} の行が囲みの中（コード）になる形。"""
    forms = []
    for marker, inner in ((">", "> "), ("-", "  "), ("*", "  "), ("+", "  "), ("1.", "   "), ("1)", "   ")):
        for fence in ("~~~", "```"):
            forms.append("- 手順\n\n\t{m} {f}\n\t{i}{{s}}\n\t{i}{f}\n".format(m=marker, f=fence, i=inner))
    forms.extend((
        # 項目の中身の列が3列と4列の項目（タブの残りの1列と0列のあとに記号）
        "1. 手順\n\n\t> ~~~\n\t> {s}\n\t> ~~~\n",
        "10. 手順\n\n\t> ~~~\n\t> {s}\n\t> ~~~\n",
        "-   手順\n\n\t> ~~~\n\t> {s}\n\t> ~~~\n",
        "1. 手順\n\n\t- ~~~\n\t  {s}\n\t  ~~~\n",
        "10. 手順\n\n\t- ~~~\n\t  {s}\n\t  ~~~\n",
        # 空白2つとタブ（3.5.1 はコード、3.6.0 だけが本文と読んでいた形）
        "- 手順\n\n  \t> ~~~\n  \t> {s}\n  \t> ~~~\n",
        # 空白4つと5つ（3.5.1 も本文と読んでいた形）
        "- 手順\n\n    > ~~~\n    > {s}\n    > ~~~\n",
        "- 手順\n\n     > ~~~\n     > {s}\n     > ~~~\n",
        "- 手順\n\n    - ~~~\n      {s}\n      ~~~\n",
        # 空行のない形、引用の中の引用、引用の記号のあとのタブ、閉じのない囲み
        "- 手順\n\t> ~~~\n\t> {s}\n\t> ~~~\n",
        "- 手順\n\t- ~~~\n\t  {s}\n\t  ~~~\n",
        "- 手順\n\n\t> > ~~~\n\t> > {s}\n\t> > ~~~\n",
        "- 手順\n\n\t>\t~~~\n\t>\t{s}\n\t>\t~~~\n",
        "- 手順\n\n\t> ~~~\n\t> {s}\n",
        "- 手順\n\n\t> ```\n\t> {s}\n",
        "- 手順\n\n\t- ~~~\n\t  {s}\n",
        # 引用の中の字下げのコード
        "- 手順\n\n\t>     {s}\n",
        # 入れ子の項目の記号の次の行で開いた囲み（タブと空白）と、引用の段落のあとの囲み
        "- 手順\n\n\t- 次を実行します。\n\t  ~~~\n\t  {s}\n\t  ~~~\n",
        "- 手順\n\n    - 次を実行します。\n      ~~~\n      {s}\n      ~~~\n",
        "- 手順\n\n\t> 次を実行します。\n\t> ~~~\n\t> {s}\n\t> ~~~\n",
    ))
    return forms


class IssueExamplesTest(unittest.TestCase):
    """issue #109 の例と回帰テスト案の表。"""

    def test_lint_examples(self):
        for template in (QUOTE, NESTED):
            text = template.format(s=SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[2:5], ["code"] * 3)
                self.assertEqual(metaphor_lines(text), [])

    def test_diff_example(self):
        old = QUOTE.format(s="limit = 10")
        found, fail = risks(old, old.replace("limit = 10", "limit = 20"))
        self.assertIn(("protected", "code"), found)
        self.assertNotIn(("number", "replaced"), found)
        self.assertEqual(fail, 0)

    def test_issue104_examples_are_kept(self):
        for indent in ("  ", "   ", "    "):
            text = "- 手順\n\n\t```\n\techo start\n{}{}\n\t```\n".format(indent, SENTENCE)
            with self.subTest(indent=indent):
                self.assertEqual(kinds(text)[2:6], ["code"] * 4)
                self.assertEqual(metaphor_lines(text), [])
        old = "- 手順\n\n\t```\n\tcount = 1\n  limit = 10\n\t```\n"
        self.assertEqual(risks(old, old.replace("limit = 10", "limit = 20"))[1], 0)


class NestedContainersTest(unittest.TestCase):
    def test_code_inside_nested_containers_is_code(self):
        for template in fenced_forms():
            text = template.format(s=SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[code_line(template) - 1], "code")
                self.assertEqual(metaphor_lines(text), [])

    def test_number_in_the_code_is_not_a_meaning_risk(self):
        for template in fenced_forms():
            old = template.format(s="limit = 10")
            with self.subTest(text=old):
                found, fail = risks(old, old.replace("limit = 10", "limit = 20"))
                self.assertNotIn(("number", "replaced"), found)
                self.assertEqual(fail, 0)

    def test_tabs_read_like_spaces(self):
        for template in fenced_forms() + ["- 手順\n\n\t> {s}\n", "- 手順\n\n\t- {s}\n"]:
            text = template.format(s=SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(readings(text), readings(expanded(text)))

    def test_text_outside_the_code_is_checked(self):
        """閉じのあとの本文、入れ子の項目の本文、次の項目の本文は今までどおり検査する。"""
        cases = (
            ("- 手順\n\n\t> ~~~\n\t> code\n\t> ~~~\n{s}\n", [6]),
            ("- 手順\n\n\t> ~~~\n\t> code\n\n{s}\n", [6]),
            ("- 手順\n\n\t- ~~~\n\t  code\n\t  ~~~\n\t  {s}\n", [6]),
            ("- 手順\n\n    - ~~~\n      code\n      ~~~\n      {s}\n", [6]),
            ("- 手順\n\n\t- ~~~\n\t  code\n\t  ~~~\n\n\t  {s}\n", [7]),
            ("- 手順\n\n\t- ~~~\n\t  code\n\t  ~~~\n\t- {s}\n", [6]),
            ("- 手順\n\n\t- 次\n\n  {s}\n", [5]),
            ("- 手順\n    - a\n    - {s}\n", [3]),
            ("- a\n    - b\n        - c\n    - {s}\n", [4]),
            ("- a\n\n    - b\n\n        - c\n\n    - {s}\n", [7]),
            ("- 手順\n\n\t- {s}\n", [3]),
        )
        for template, lines in cases:
            text = template.format(s=SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(metaphor_lines(text), lines)

    def test_quote_in_an_item_is_read_as_a_quote(self):
        """項目の中のタブで字下げした引用は、空白2つで字下げした引用と同じく引用（lint の比喩の指摘は引用の中には出さない）。"""
        for text in ("- 手順\n\n\t> {}\n".format(SENTENCE), "- 手順\n\n  > {}\n".format(SENTENCE)):
            with self.subTest(text=text):
                self.assertEqual(readings(text)[2], ("list", True, 1))
                self.assertEqual(metaphor_lines(text), [])

    def test_thematic_break_and_setext_underline_keep_precedence(self):
        """区切り線と Setext の下線は、項目の中身の列より先でもリストの記号より先に読む（3.6.0 と同じ）。"""
        self.assertEqual(kinds("- 手順\n    - - -\n")[1], "thematic_break")
        self.assertEqual(kinds("- 手順\n\n\t* * *\n")[2], "thematic_break")
        self.assertEqual(kinds("- 手順\n    -\n")[1], "heading_underline")
        self.assertEqual(kinds("- 手順\n\t-\n")[1], "heading_underline")

    def test_issue104_reading_changes_are_kept(self):
        """3.6.0 で変えた読み方（タブ1つの本文は項目の本文、タブ2つは項目の中の字下げのコード）は変えない。"""
        self.assertEqual(kinds("- 手順\n\n\t{}\n".format(SENTENCE))[2], "list")
        self.assertEqual(metaphor_lines("- 手順\n\n\t{}\n".format(SENTENCE)), [3])
        self.assertEqual(kinds("- 手順\n\n\t\t{}\n".format(SENTENCE))[2], "code")


if __name__ == "__main__":
    unittest.main()
