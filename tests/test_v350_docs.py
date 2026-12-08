"""3.5.0: 推敲の手順の文書の直し（issue #90、#95。報告は yutaro1985 さん）。

- calques.md 5章の専用の回線の例（#90）: 書き換え例だけを読むと、回線を使う時を「だけ」で限った後ろの文を
  まとめて消してよいように読めた。書き換え例の行に、後ろの文を残すことを書く。
- rephrase-test.md 3章の手順2（#90）: 2文の否定対比を1文にまとめる決まりに、SKILL.md「2文の否定対比と「もちろん、」」と
  同じ例外（小説の語りと会話、紹介記事・宣伝文で短い文を重ねた箇所、後ろの文が別の主張を足している箇所）を書く。
- persona.md 5章の補う主語の例（#95）: 補った「私が」と述語のあいだに「経理の方に」が挟まっていた。主語を述語のすぐ前に置く。

どれも2つの写し（references と skills/yomiyasu/references）に同じ字で入り、直した文に lint の候補が出ないことも確かめる。
"""
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
REFS = ROOT / "references"
SKILL_REFS = ROOT / "skills" / "yomiyasu" / "references"
SKILL = ROOT / "skills" / "yomiyasu" / "SKILL.md"
LINT = ROOT / "scripts" / "yomiyasu_lint.py"
FILES = ("calques.md", "rephrase-test.md", "persona.md")


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def chapter(body: str, number: int) -> str:
    match = re.search(r"^## {}\. .*?(?=^## |\Z)".format(number), body, re.M | re.S)
    return match.group(0) if match else ""


def lint_count(sentence: str) -> int:
    process = subprocess.run([sys.executable, "-I", "-B", str(LINT), "--json", "-"], input=sentence.encode("utf-8"),
                             capture_output=True, check=False)
    match = re.search(rb'"candidate_count":\s*(\d+)', process.stdout)
    assert match, process.stdout
    return int(match.group(1))


class CopiesTest(unittest.TestCase):
    def test_copies_are_identical(self):
        for name in FILES:
            with self.subTest(name=name):
                self.assertEqual((REFS / name).read_bytes(), (SKILL_REFS / name).read_bytes())


class LeasedLineExampleTest(unittest.TestCase):
    """#90 の1: 後ろの文の「だけ」の条件を、書き換え例を読んだだけでも落とさない。"""

    def row(self) -> str:
        rows = [line for line in chapter(text(REFS / "calques.md"), 5).split("\n") if "専用の回線" in line]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_rewrite_keeps_the_following_sentence(self):
        cells = [cell.strip() for cell in self.row().strip("|").split("|")]
        self.assertEqual(len(cells), 3)
        self.assertIn("ときだけ使う", cells[1])
        self.assertIn("（後ろの文は、回線を使う時を「だけ」で限っているので残す）", cells[2])
        # 後ろの文を消す扱いの注記を付けない
        self.assertNotIn("まとめる", cells[2])

    def test_rewrite_sentence_has_no_lint_candidate(self):
        self.assertEqual(lint_count("倉庫の端末が在庫サーバーに数を送る通信は、専用の回線に分けています。\n"
                                    "この回線は、倉庫の端末が在庫サーバーに数を送るときだけ使います。\n"), 0)


class TwoSentenceContrastStepTest(unittest.TestCase):
    """#90 の2: 手順だけを読んでも、2文のまま残す場合が分かる。"""

    def step2(self) -> str:
        part = chapter(text(REFS / "rephrase-test.md"), 3)
        steps = [line for line in part.split("\n") if line.startswith("2. ")]
        self.assertEqual(len(steps), 1)
        return steps[0]

    def test_step2_names_the_same_exceptions_as_skill(self):
        step = self.step2()
        self.assertIn("「AではなくBだ」の1文にまとめる。Aを消さないので、主張は変わらない。"
                      "小説の語りと会話、紹介記事・宣伝文で短い文を重ねた箇所と、後ろの文が別の主張を足している箇所"
                      "（残す例の「この遅れは回線のせいではない。」の行）は、2文のまま残す"
                      "（SKILL.md「2文の否定対比と「もちろん、」」）。", step)
        skill = text(SKILL)
        self.assertIn("### 2文の否定対比と「もちろん、」", skill)
        self.assertIn("小説の語りと会話、紹介記事・宣伝文で短い文を重ねた所、後ろの文が別の主張を足しているときは除きます。", skill)

    def test_step2_points_to_an_existing_example(self):
        part = chapter(text(REFS / "rephrase-test.md"), 3)
        keep = part.split("### 残す例（合成）")[1].split("### 直す例（合成）")[0]
        self.assertIn("| この遅れは回線のせいではない。ほかの部署でも同じ時間に遅れていた。 | 後ろの文は否定の根拠を足している", keep)

    def test_added_sentence_has_no_lint_candidate(self):
        self.assertEqual(lint_count("小説の語りと会話、紹介記事・宣伝文で短い文を重ねた箇所と、後ろの文が別の主張を足している箇所は、"
                                    "2文のまま残す。\n"), 0)


class SuppliedSubjectExampleTest(unittest.TestCase):
    """#95: 補った主語の例が、述語のすぐ前に置く決まりに合う。"""

    EXAMPLE = "そのうえで取引先に送った請求書が届いているかを経理の方に私が確かめました。"

    def test_example_puts_subject_right_before_predicate(self):
        body = text(REFS / "persona.md")
        self.assertIn("補う主語は述語のすぐ前に置く。文の中に別の主語のある節があればその節のあとに置き、文の初めには置かない（"
                      + self.EXAMPLE + "私を文の初めに置くと、送ったのも私と読める）。", body)
        self.assertNotIn("私が経理の方に確かめました", body)
        # 主語は節（「〜かを」）のあとで、述語の直前にある
        self.assertTrue(self.EXAMPLE.endswith("私が確かめました。"))
        self.assertLess(self.EXAMPLE.index("届いているかを"), self.EXAMPLE.index("私が"))

    def test_example_has_no_lint_candidate(self):
        self.assertEqual(lint_count(self.EXAMPLE + "\n"), 0)


if __name__ == "__main__":
    unittest.main()
