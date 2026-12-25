"""references/slop-catalog.md に足した行（issue #106 の2〜7）。直す条件と、残すものが書いてあることを確かめる。"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
COPIES = (ROOT / "references", ROOT / "skills" / "yomiyasu" / "references")
# 行の見出し、見直す語、直す条件や残すものの文
ROWS = (
    ("| **役割・位置の比喩** |", ("`本丸`", "`肝`", "`目玉`", "`柱`"), ("「肝に銘じる」", "建物の柱", "目玉商品")),
    ("| **中身を言わない副詞** |", ("`適切に`", "`効果的に`", "`柔軟に`", "`しっかり`", "`様々な`"),
     ("書いていなければ値や手順を作らず", "語を消すだけで済ませない")),
    ("| **理由のない「重要」** |", ("`〜が重要です`", "`〜が大切です`"),
     ("書いていなければ理由を作らず、「重要」の強さも落とさずに", "安全性を保つことが重要です。")),
    ("| **依頼のなぞり** |", (), ("読み手が依頼を知らない文書", "返信で相手の用件を受ける1文")),
    ("| **ふだんの業務文書で使わない漢語** |", ("`導出`", "`表出`", "`退行`", "`帰結`", "`所与`", "`毀損`"),
     ("論文・研究レポート", "名誉毀損", "「退行テスト」", "ほかの漢語へ広げない",
      "2章の *regression* の行と domains/tech.md に従う", "「リグレッション」か「デグレ」にして")),
    ("| **名詞化の言い回し** |", ("`〜において`", "`〜ということ`", "`〜という形で`"), ("伝聞の「〜ということだ」",)),
)


class CatalogBusinessWordsTest(unittest.TestCase):
    def test_rows(self):
        for base in COPIES:
            lines = (base / "slop-catalog.md").read_text(encoding="utf-8").split("\n")
            for head, words, notes in ROWS:
                with self.subTest(copy=str(base.relative_to(ROOT)), row=head):
                    found = [line for line in lines if line.startswith(head)]
                    self.assertEqual(len(found), 1)
                    for part in words + notes:
                        self.assertIn(part, found[0])

    def test_important_example_is_kept_in_gemini_syntax(self):
        """「重要です」の行が残す例は、gemini-syntax.md が残す例と同じ文。"""
        for base in COPIES:
            text = (base / "gemini-syntax.md").read_text(encoding="utf-8")
            self.assertIn("| パスワードは定期的に更新します。安全性を保つことが重要です。 |", text)


if __name__ == "__main__":
    unittest.main()
