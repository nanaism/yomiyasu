"""3.6.0: Markdown の構造（リスト項目、引用、囲み、字下げのコード）を、行のタブを4列ごとのタブ位置まで広げて読む（issue #104）。

3.5.1 までは、リスト項目の中にとどまるかを行頭の字の数で決めていたので、空行のあとにタブ1つで字下げして開いた囲みを項目の外の
字下げのコードと読み、空白2つか3つで字下げしたコードの行から先を本文として検査していた。3.6.0 からは、タブのある行を、
同じ行を空白で書いた行と同じに読む（CommonMark と同じく、タブはタブ位置まで広げた空白として構造を決める）。
行の中身（content と content_start）は元の字のままで、項目の字下げの途中で終わるタブは字下げの側に入れる。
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


def finding_lines(text):
    return sorted({f["line"] for f in yomiyasu_lint.lint_text(text)["findings"]})


def fail_count(old, new):
    return yomiyasu_diff.diff(old, new)["fail_on_meaning_risk_count"]


class IssueExamplesTest(unittest.TestCase):
    """issue #104 の例と、回帰テスト案の表。"""

    def test_lint_example_and_its_variants(self):
        for indent in ("  ", "   ", "    "):
            text = "- 手順\n\n\t```\n\techo start\n{}{}\n\t```\n".format(indent, SENTENCE)
            with self.subTest(indent=indent):
                self.assertEqual(kinds(text)[2:6], ["code"] * 4)
                self.assertNotIn(5, finding_lines(text))

    def test_body_after_the_fence_is_checked(self):
        text = "- 手順\n\n\t```\n\techo start\n  {}\n\t```\n{}\n".format(SENTENCE, SENTENCE)
        self.assertEqual(finding_lines(text), [7])

    def test_diff_example(self):
        old = "- 手順\n\n\t```\n\tcount = 1\n  limit = 10\n\t```\n"
        self.assertEqual(fail_count(old, old.replace("limit = 10", "limit = 20")), 0)

    def test_opener_with_spaces_and_a_tab(self):
        """開きの行が空白2つとタブの形（3.5.1 も同じ形を項目の外と読んでいた）。"""
        text = "- 手順\n\n  \t```\n  \tcount = 1\n    {}\n  \t```\n".format(SENTENCE)
        self.assertEqual(kinds(text)[2:6], ["code"] * 4)
        self.assertEqual(finding_lines(text), [])


class TabsReadLikeSpacesTest(unittest.TestCase):
    """タブのある行は、同じ行を空白で書いた行と同じに読む。"""

    FORMS = (
        "- 手順\n\n\t```\n\tcount = 1\n  {s}\n\t```\n{s}\n",
        "- 手順\n\t```go\n\tfmt.Println(1)\n\t```\n",
        "1. 設定\n\t```yaml\n\tkey: 1\n\t```\n",
        "-\t手順\n\n\t```\n\tcount = 1\n\t```\n",
        "- 外\n\t- 中\n\t\t- 内\n",
        "- 手順\n\n\t{s}\n",
        "- 手順\n\n\t# 見出し\n",
        "- 手順\n\n\t> {s}\n",
        ">\t```\n>\tcode\n>\t```\n",
        "> - 手順\n>\n>\t```\n>\tcount = 1\n>\t```\n",
        "- ```\n\t```\n  {s}\n",
        "\t```\n\tcode\n\t```\n",
        "- 手順\n\n\t\t{s}\n",
    )

    def test_forms_read_like_their_expanded_text(self):
        for form in self.FORMS:
            text = form.format(s=SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(readings(text), readings(expanded(text)))

    def test_text_without_tabs_takes_the_old_path(self):
        text = "- 手順\n\n  ```\n  count = 1\n  ```\n"
        rows = markdown_visibility.analyze_markdown(text)["lines"]
        self.assertEqual([row["content"] for row in rows], ["手順", "", "```", "count = 1", "```", ""])

    def test_lines_keep_their_own_characters(self):
        text = "- 手順\n\n\t{}\n".format(SENTENCE)
        analysis = markdown_visibility.analyze_markdown(text)
        row = analysis["lines"][2]
        self.assertEqual(row["raw"], "\t" + SENTENCE)
        self.assertEqual(row["content"], SENTENCE)
        self.assertEqual(row["content_start"] - row["start"], 1)
        self.assertEqual(row["content_column"], 2)
        self.assertEqual(markdown_visibility.line_visible_text(analysis, 3), " " + SENTENCE)

    def test_content_column_is_the_edge_of_the_containers(self):
        """content_column は、タブを広げた行での入れ物の端の列。端をまたぐタブは字では入れ物の側に入るので、字の位置からは
        求められない（>\t見出し の端は2列目で、中身の字は4列目から）。タブのない行では content_start - start と同じ。"""
        cases = (
            (">\t見出し\n", 0, 2, 2),
            ("> 見出し\n", 0, 2, 2),
            ("- 手順\n\n\t 見出し\n", 2, 2, 1),
            ("> - 見出し\n>\t---\n", 1, 2, 2),
            ("- 項目\n\n\t\t{}\n".format(SENTENCE), 2, 2, 1),
        )
        for text, index, column, cut in cases:
            with self.subTest(text=text):
                row = markdown_visibility.analyze_markdown(text)["lines"][index]
                self.assertEqual((row["content_column"], row["content_start"] - row["start"]), (column, cut))
        for text in ("# 題\n\n- 項目\n  - 下の項目\n\n    続き\n", "> > 引用\n>\n> 本文\n"):
            for row in markdown_visibility.analyze_markdown(text)["lines"]:
                self.assertEqual(row["content_column"], row["content_start"] - row["start"])

    def test_a_tab_crossing_the_item_edge_belongs_to_the_indent(self):
        """「- 」の項目（中身は2列目から）の次のタブ1つは4列目まで広がるので、タブ全体を字下げに入れる。"""
        self.assertEqual(markdown_visibility._char_at_column("\t```", 2), 1)
        self.assertEqual(markdown_visibility._char_at_column("  \t```", 2), 2)
        self.assertEqual(markdown_visibility._char_at_column("-\tx", 4), 2)
        self.assertEqual(markdown_visibility._char_at_column("\t", 8), 1)


class ReadingChangesTest(unittest.TestCase):
    """3.5.1 から変わる読み方（CHANGELOG の「更新の注意」）。"""

    def test_tab_indented_body_under_an_item_after_a_blank_line_is_checked(self):
        """空行のあとにタブ1つで字下げした項目の中の段落は、3.5.1 は字下げのコードと読んでいた。"""
        text = "- 手順\n\n\t{}\n".format(SENTENCE)
        self.assertEqual(kinds(text)[2], "list")
        self.assertEqual(finding_lines(text), [3])

    def test_tab_indented_closing_marker_closes_the_fence(self):
        """タブで字下げした閉じの行は、項目の字下げに字の数で足りなくても閉じと読む（3.5.0 と 3.5.1 はコードのまま）。"""
        self.assertEqual(kinds("- ```\n\t```\n  text\n")[1:3], ["code", "list"])

    def test_two_tabs_under_an_item_are_indented_code(self):
        """タブ2つ（8列）は「- 」の項目の中身より4列以上深いので、項目の中の字下げのコード（3.5.1 は本文と読んでいた）。"""
        self.assertEqual(kinds("- 手順\n\n\t\t{}\n".format(SENTENCE))[2], "code")

    def test_headings_are_checked_like_their_expanded_text(self):
        """3.6.0 の1回目の見直し: 見出しの数とレベルの注記（diff）と、スライドの見出しの読点（lint）も、タブを広げた行と同じに見る。
        中身がタブで始まる見出しは、空白で書いた見出しと同じに読む。下線の字下げは字の数でなく列で比べる。
        2回目の見直し: 入れ物の端をまたぐタブのある行（>\t見出し）も、入れ物の端の列で比べ、端の列から中身を読む。"""
        def heading_notes(old, new):
            return [note for note in yomiyasu_diff.diff(old, new)["structure"] if "見出し" in note]
        pairs = (
            ("> \t# 見出し\n\n本文です。\n", "> \t## 見出し\n\n本文です。\n"),
            ("- 見出し\n\t---\n\n本文です。\n", "- 見出し\n\n本文です。\n"),
            ("- 見出し\n\t ---\n\n本文です。\n", "- 見出し\n\n本文です。\n"),
            ("- 見出し\n\t ===\n\n本文です。\n", "- 見出し\n\t ---\n\n本文です。\n"),
            ("1. 見出し\n\t  ---\n\n本文です。\n", "1. 見出し\n\n本文です。\n"),
            ("-\t見出し\n  ---\n\n本文です。\n", "-\t見出し\n\n本文です。\n"),
            (">\t見出し\n> ---\n\n本文です。\n", ">\t見出し\n\n本文です。\n"),
            (">\t見出し\n> ===\n\n本文です。\n", ">\t見出し\n> ---\n\n本文です。\n"),
            ("- 手順\n\n\t 見出し\n  ---\n\n本文です。\n", "- 手順\n\n\t 見出し\n\n本文です。\n"),
            ("- 項目\n\n\t見出し\n  ---\n\n本文です。\n", "- 項目\n\n\t見出し\n\n本文です。\n"),
            ("> - 見出し\n>\t---\n\n本文です。\n", "> - 見出し\n\n本文です。\n"),
        )
        for old, new in pairs:
            with self.subTest(old=old):
                ours = [note.replace("\t", "") for note in heading_notes(old, new)]
                theirs = [note.replace(" ", "") for note in heading_notes(expanded(old), expanded(new))]
                self.assertEqual([note.replace(" ", "") for note in ours], theirs)
        self.assertEqual(len(heading_notes(*pairs[0])), 1)
        self.assertEqual(heading_notes(*pairs[5]), [])
        for index in (6, 7, 8, 9):
            self.assertEqual(len(heading_notes(*pairs[index])), 1, pairs[index])
        self.assertEqual(heading_notes(*pairs[10]), [])
        text = "# 題\n\n- 手順\n\n  \t## 準備、そして実行\n"
        for source in (text, expanded(text)):
            with self.subTest(source=source):
                found = [f["line"] for f in yomiyasu_lint.lint_text(source, doc_type="slides")["findings"] if f["rule"] == "slide_comma"]
                self.assertEqual(found, [5])
        text = "- 項目、です\n\t  # 見出し、です\n  ---\n"
        for source in (text, expanded(text)):
            with self.subTest(source=source):
                self.assertEqual([f for f in yomiyasu_lint.lint_text(source, doc_type="slides")["findings"]
                                  if f["rule"] == "slide_comma"], [])


if __name__ == "__main__":
    unittest.main()
