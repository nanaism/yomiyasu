"""3.6.1: 項目の中身の列より先に置いた引用の中の囲みでは、引用の記号のあとの `- ~~~` や `> ~~~` などもコードの行と読む（issue #109 の続き）。
文はすべて合成の文。"""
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


FORMS = (
    # (template, line numbers that are code)
    ("- 手順\n\n\t> ~~~\n\t> - ~~~\n\t> limit = 10\n\t> ~~~\n\n  本文\n", [3, 4, 5, 6]),
    ("- 手順\n\n\t> ~~~\n\t> > ~~~\n\t> limit = 10\n\t> ~~~\n", [3, 4, 5, 6]),
    ("- 手順\n\n\t> ```\n\t> 1. ```\n\t> limit = 10\n\t> ```\n", [3, 4, 5, 6]),
    ("- 手順\n\n\t> ```\n\t> * ```\n\t> limit = 10\n\t> ```\n", [3, 4, 5, 6]),
    ("- 手順\n\n    > ~~~\n    > - ~~~\n    > limit = 10\n    > ~~~\n", [3, 4, 5, 6]),
    ("- 手順\n\n\t> - ~~~\n\t>   - ~~~\n\t>   limit = 10\n\t>   ~~~\n", [3, 4, 5, 6]),
    # 空白だけで書いた入れ子の項目の中の引用の囲み（3.5.1 も 3.6.0 もコードと読んでいた）
    ("- a\n    - b\n\n      > ~~~\n      > - ~~~\n      > limit = 10\n      > ~~~\n", [4, 5, 6, 7]),
)


class NestedQuoteCodeRowsTest(unittest.TestCase):
    def test_rows_with_markers_stay_code(self):
        for template, code in FORMS:
            with self.subTest(text=template):
                got = kinds(template)
                self.assertEqual([got[i - 1] for i in code], ["code"] * len(code))
                self.assertEqual(fail_count(template), 0)

    def test_text_after_the_fence_is_checked(self):
        self.assertEqual(kinds(FORMS[0][0])[7], "list")


if __name__ == "__main__":
    unittest.main()
