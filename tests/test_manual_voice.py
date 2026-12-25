"""references/doc-types/manual.md の態の決まり（issue #106 の8）。

利用者の操作は能動態、システムの処理は受動態で書く。推敲で態を変えるのと、主体を書き足すのは、誰がするかが原文や資料から
決まるときだけ（domains/business.md「主語の明確化」と同じ条件）。2つのコピーの両方を見る。
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
COPIES = (ROOT / "references", ROOT / "skills" / "yomiyasu" / "references")


class ManualVoiceTest(unittest.TestCase):
    def test_rule_and_its_condition(self):
        for base in COPIES:
            with self.subTest(copy=str(base.relative_to(ROOT))):
                text = (base / "doc-types" / "manual.md").read_text(encoding="utf-8")
                rule = [line for line in text.split("\n") if line.startswith("- 利用者の操作とシステムの処理の書き分け")]
                self.assertEqual(len(rule), 1)
                for part in ("新規作成では", "推敲では、誰がするのかが原文や資料から決まるときだけ態を変える",
                             "domains/business.md「主語の明確化」", "主体を作らず、尋ねる",
                             "利用者か担当者かが決まらなければ、利用者の操作にしない"):
                    self.assertIn(part, rule[0])
                self.assertIn("| 6. 申請の内容が確認されたら、メールが届きます。 |", text)
                opened = [line for line in text.split("\n") if line.startswith("| 1. 「申請」画面が開かれたら、")]
                self.assertEqual(len(opened), 1)
                self.assertIn("と利用者の操作にしない", opened[0])

    def test_business_md_keeps_the_same_condition(self):
        """manual.md が合わせる business.md の決まりが、同じ条件のまま残っている。"""
        for base in COPIES:
            with self.subTest(copy=str(base.relative_to(ROOT))):
                text = (base / "domains" / "business.md").read_text(encoding="utf-8")
                self.assertIn("### 主語の明確化", text)
                self.assertIn("元の文や前後の資料から主体が特定できる場合に限り", text)


if __name__ == "__main__":
    unittest.main()
