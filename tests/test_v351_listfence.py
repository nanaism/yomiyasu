"""3.5.1: リスト項目の中のコードの囲みを、4列ごとのタブ位置まで広げた列で読む（PR #101。作者は yutaro1985 さん）。

PR #101 は、囲みの続きの行がリスト項目を抜けたかどうかを、行頭の字の数ではなく、タブ位置まで広げた列で決める。
3.5.1 では、列で測るのを、囲みを開く行に自分のリストの記号があるときだけにした。前の行の項目を受け継いだ行
（「- 手順」の次の行をタブと空白で字下げして開いた囲みなど）は、3.5.0 と同じく字の数で測る。その行の字下げは
項目の中身の列ではないので、列で測ると、次の続きの行で項目を抜けたと読み、コードを早く終えていた。
リストの記号のすぐあとにタブを置いた項目では、中身は4列目から始まるので、続きの行の字下げが4列に届かない行は、
CommonMark と同じく項目を抜けた本文と読む。コードの行をタブで字下げし、閉じの行を4列以上字下げした項目
（「10. 」の項目など）では、閉じの行のあとの行を項目の本文と読む。3.5.0 は、どちらもコードと読んでいた。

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
    """記号のない行で開いた囲み（前の行の項目を受け継ぐ）は、3.5.0 と同じく字の数で測る。"""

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
        # 記号のすぐあとのタブで、中身は4列目から始まる。2列の行は項目を抜けた本文（3.5.0 はコードと読んでいた）
        text = "-\t```\n  " + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:2], ["code", "list"])
        self.assertEqual(metaphor_lines(text), [2])
        old = "-\t```\n  " + DEADLINE + "\n"
        found, fail = risks(old, old.replace("3日", "5日"))
        self.assertIn(("number", "replaced"), found)
        self.assertEqual(fail, 1)
        # 4列の字下げなら、今までどおりコード
        self.assertEqual(kinds("-\t```\n    " + SENTENCE + "\n")[:2], ["code", "code"])

    def test_text_after_a_closing_marker_is_item_text(self):
        # コードの行をタブで字下げした、閉じのある囲み。閉じのあとの行は項目の本文（3.5.0 はコードと読んでいた）
        text = "10. ```go\n\tx := 3\n    ```\n    " + SENTENCE + "\n"
        self.assertEqual(kinds(text)[:4], ["code", "code", "code", "list"])
        self.assertEqual(metaphor_lines(text), [4])


if __name__ == "__main__":
    unittest.main()
