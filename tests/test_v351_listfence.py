"""3.5.1: リスト項目の中のコードの囲みを、4列ごとのタブ位置まで広げた列で読む（PR #101。作者は yutaro1985 さん）。

PR #101 は、囲みの続きの行がリスト項目を抜けたかどうかを、行頭の字の数ではなく、タブ位置まで広げた列で決める。
3.5.1 では、続きの行が項目にとどまるのに要る深さ（項目の中身の列）を列で決めるのを、囲みを開く行に自分の
リストの記号があるときだけにした。前の行の項目を受け継いだ行（「- 手順」の次の行をタブと空白で字下げして開いた
囲みなど）では、その深さを 3.5.0 と同じく字の数のままにする（「- 手順」の項目なら記号の行の「- 」の2字）。
PR #101 のままでは開いた行の行頭を列で測って深さにしていたので、タブを含む字下げでは項目の中身の列より深くなることが
あり、そうなると次の続きの行で項目を抜けたと読んで、コードを早く終えていた。続きの行の字下げは、どちらの囲みでも列で測る。
リストの記号（「-」や「1.」）のすぐあとにタブを置いた項目では、続きの行に4列の字下げが要るので、字下げが4列に届かない
行は、CommonMark と同じく項目を抜けた本文と読む（3.5.0 は字下げの字の数が記号とタブの字の数以上の行をコードと読んでいた）。
コードの行をタブで字下げした閉じのある囲みでは、閉じのあとの行も項目の中の行と読み、空白4つで字下げした行など
（「- 」や「1. 」の項目、「10. 」の項目や入れ子の項目の本文）を、CommonMark と同じく項目の本文と読む
（3.5.0 はタブで字下げしたコードの行で項目を抜けたと読み、閉じのあとの4列以上字下げした行をコードと読んでいた）。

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
DEADLINE = "締切は3日です。"


def kinds(text):
    return [row["kind"] for row in markdown_visibility.analyze_markdown(text)["lines"]]


def metaphor_lines(text):
    return [item["line"] for item in yomiyasu_lint.lint_text(text)["findings"] if item["rule"] == "metaphor_verb"]


def risks(old, new):
    result = yomiyasu_diff.diff(old, new)
    return [(risk["kind"], risk.get("subkind")) for risk in result["meaning_risks"]], result["fail_on_meaning_risk_count"]


class FenceOnContinuingRowTests(unittest.TestCase):
    """記号のない行で開いた囲み（前の行の項目を受け継ぐ）では、続きの行が項目にとどまるのに要る深さを、
    3.5.0 と同じく字の数のままにする（引用の外の行なら、項目の記号の行で決まる字の数）。続きの行の字下げは列で測る。"""

    # （文の形、囲みを開いた行の番号（0から））。どれも CommonMark では、開いた行の次の行もコード
    CASES = (
        ("- 手順\n>\t```\n> {}\n", 1),
        ("- 手順\n\t ```\n  {}\n", 1),
        ("- 手順\n \t```\n  {}\n", 1),
        ("1. 手順\n\t  ```\n    {}\n", 1),
        ("- 手順\n\n\t ```\n  {}\n", 2),
    )

    def test_next_row_stays_in_the_code(self):
        for template, opened in self.CASES:
            text = template.format(SENTENCE)
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[opened:opened + 2], ["code", "code"])
                self.assertEqual(metaphor_lines(text), [])

    def test_number_in_the_code_is_not_a_meaning_risk(self):
        for template, _ in self.CASES:
            old = template.format(DEADLINE)
            with self.subTest(text=old):
                found, fail = risks(old, old.replace("3日", "5日"))
                self.assertIn(("protected", "code"), found)
                self.assertNotIn(("number", "replaced"), found)
                self.assertEqual(fail, 0)

    def test_tab_indented_code_below_a_space_indented_fence(self):
        # 項目の次の行を空白3つで字下げして開き、コードの行をタブで字下げした囲み。続きの行は列で測るので、タブの行（4列）は
        # 項目にとどまるのに要る深さ（記号の行の「1. 」の3字）に届き、そのあとの項目の字下げの行までコード（3.5.0 は本文と読んでいた）
        old = "1. 設定を書きます。\n   ```yaml\n\ttimeout: 30\n   " + DEADLINE + "\n"
        self.assertEqual(kinds(old)[:4], ["list", "code", "code", "code"])
        found, fail = risks(old, old.replace("3日", "5日"))
        self.assertIn(("protected", "code"), found)
        self.assertNotIn(("number", "replaced"), found)
        self.assertEqual(fail, 0)


class FenceOnMarkerRowTests(unittest.TestCase):
    """記号のある行で開いた囲みは、タブ位置まで広げた列で測る（PR #101）。"""

    def test_tab_continuation_reaches_the_item(self):
        # PR #101 の例: 次の行をタブで字下げしても、項目の中身の列（2列）に届くのでコードのまま
        old = "- ```text\n\t設定値\n  " + DEADLINE + "\n"
        self.assertEqual(kinds(old)[:3], ["code", "code", "code"])
        found, fail = risks(old, old.replace("3日", "5日"))
        self.assertNotIn(("number", "replaced"), found)
        self.assertEqual(fail, 0)

    def test_tab_after_the_marker_needs_four_columns(self):
        # 記号のすぐあとのタブで、続きの行に4列の字下げが要る。2列の行は項目を抜けた段落（3.5.0 はコードと、3.5.1 は項目の本文と
        # 読んでいた。3.6.0 から、空白で書いた「-   ```」と同じく段落と読む）
        text = "-\t```\n  " + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:2], ["code", "paragraph"])
        self.assertEqual(metaphor_lines(text), [2])
        old = "-\t```\n  " + DEADLINE + "\n"
        found, fail = risks(old, old.replace("3日", "5日"))
        self.assertIn(("number", "replaced"), found)
        self.assertEqual(fail, 1)
        # 4列の字下げなら、今までどおりコード
        self.assertEqual(kinds("-\t```\n    " + SENTENCE + "\n")[:2], ["code", "code"])

    def test_text_after_a_closing_marker_is_item_text(self):
        # コードの行をタブで字下げした、閉じのある囲み。閉じのあとの空白4つで字下げした行は項目の本文（3.5.0 はコードと読んでいた）
        for text in ("10. ```go\n\tx := 3\n    ```\n    " + SENTENCE + "\n", "- ```go\n\tx := 3\n  ```\n    " + SENTENCE + "\n"):
            with self.subTest(text=text):
                self.assertEqual(kinds(text)[:4], ["code", "code", "code", "list"])
                self.assertEqual(metaphor_lines(text), [4])


if __name__ == "__main__":
    unittest.main()
