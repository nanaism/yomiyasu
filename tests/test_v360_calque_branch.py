"""3.6.0: PR #105（issue #81）で足した型4の枝の形に、取り込むときに除外を足した。

前が片仮名の作業用・検証用・修正用・既定（ガーデニング作業用の枝）、「の枝」のあとのはさみ・バサミ・ハサミ・きり・もの、
「枝に」のあとのコミットメント、「プッシュ」のあとの片仮名（プッシュピン）、「積み」のあとのあげ・木・荷には印をつけない
（プッシュピンと積み荷は、3.6.0 の1回目の見直しで見つけた形）。レビュー中とコミット済みは、前が片仮名でも
印をつける（コードレビュー中の枝）。植物や木構造の文に当たる形と、当たらない git の言い方は、限界として今の動きを固める。
文はすべて合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import yomiyasu_lint  # noqa: E402

TYPE4 = "型4: 英語の短い術語に当てた漢字1字の名詞"


def branch_marks(text):
    """calque の型4の候補のうち、枝に当たったもの（内部の欄 _words も残す）。"""
    original = yomiyasu_lint._public_finding
    yomiyasu_lint._public_finding = lambda finding: dict(finding)
    try:
        result = yomiyasu_lint.lint_text(text)
    finally:
        yomiyasu_lint._public_finding = original
    return [f for f in result["findings"]
            if f["rule"] == "calque" and TYPE4 in f["message"] and "枝" in f["_words"]]


# 3.6.0 で外した形（PR #105 の形では印がついた）
NEW_KEEPS = (
    "ガーデニング作業用の枝を束ねました。",
    "メーカー既定の枝の長さに切りそろえます。",
    "ローカルの枝ものを集めて、店先に飾りました。",
    "作業用の枝はさみを研ぎました。",
    "作業用の枝バサミを買いました。",
    "作業用の枝ハサミを棚に戻しました。",
    "作業用の枝きりばさみを借りました。",
    "枝にコミットメントの札を下げる飾りを作りました。",
    "枝に積みあげた雪が、昼には落ちました。",
    "子どもが枝に積み木を載せて遊んでいます。",
    "桜の枝にプッシュピンで短冊を留めました。",
    "庭木の枝に積み荷のロープが引っかかりました。",
)

# 前が片仮名でも印をつける形と、除外の語の近くの git の言い方
STILL_MARKED = (
    "コードレビュー中の枝には、手を入れません。",
    "ローカルコミット済みの枝を消します。",
    "作業用の枝で、設定の読み方を直しています。",
    "既定の枝に入れる前に、レビューを受けます。",
    "直しを書き終えたら、枝にコミットします。",
    "小さな直しを、同じ枝に積みます。",
    "試験の直しを枝に積みました。",
    "手元の枝にプッシュ済みです。",
    "直しを枝にプッシュします。",
)

# 限界: 植物や木構造の文でも、branch と分かる形には印がつく（info）
PLANT_AND_TREE = (
    "剪定の作業用の枝を残しておきます。",
    "接ぎ木の検証用の枝を用意しました。",
    "決定木の既定の枝をたどります。",
    "switch のデフォルトの枝に入ります。",
    "枝に積んだ雪が、朝日で光っていました。",
)

# 限界: git の語がない文の git の言い方のうち、形に当たらないもの（印がつかない）
UNMARKED_GIT_PHRASES = (
    "新しい枝を作ってから、直しを始めます。",
    "手元の枝で試しました。",
    "開発用の枝を消しました。",
    "枝を checkout してから、試験を流します。",
)


class CalqueBranchExclusionsTest(unittest.TestCase):
    def test_new_keeps_are_not_marked(self):
        for text in NEW_KEEPS:
            with self.subTest(text=text):
                self.assertEqual(branch_marks(text), [])

    def test_still_marked(self):
        for text in STILL_MARKED:
            with self.subTest(text=text):
                found = branch_marks(text)
                self.assertEqual(len(found), 1, found)
                self.assertEqual(found[0]["severity"], "info")

    def test_each_exclusion_needs_its_own_words(self):
        """除外の語を外すと印がつく（除外が広すぎないこと）。"""
        for kept, marked in (
                ("ガーデニング作業用の枝を束ねました。", "作業用の枝を束ねました。"),
                ("メーカー既定の枝の長さに切りそろえます。", "既定の枝の長さに切りそろえます。"),
                ("ローカルの枝ものを集めました。", "ローカルの枝を集めました。"),
                ("作業用の枝はさみを研ぎました。", "作業用の枝を研ぎました。"),
                ("枝にコミットメントの札を下げます。", "枝にコミットします。"),
                ("枝に積みあげた雪です。", "枝に積みました。"),
                ("枝に積み木を載せます。", "枝に積みます。"),
                ("枝にプッシュピンで留めます。", "枝にプッシュします。"),
                ("枝に積み荷を載せます。", "枝に積みます。")):
            with self.subTest(kept=kept):
                self.assertEqual(branch_marks(kept), [])
                self.assertEqual(len(branch_marks(marked)), 1)

    def test_limit_plant_and_tree_sentences_are_marked(self):
        """限界（CHANGELOG と calques.md に書いた）。直したときは文書も直す。"""
        for text in PLANT_AND_TREE:
            with self.subTest(text=text):
                found = branch_marks(text)
                self.assertEqual(len(found), 1, found)
                self.assertEqual(found[0]["severity"], "info")

    def test_limit_other_git_phrases_are_not_marked(self):
        """限界: 形に当たらない git の言い方は、同じ文に git の語がなければ印がつかない。"""
        for text in UNMARKED_GIT_PHRASES:
            with self.subTest(text=text):
                self.assertEqual(branch_marks(text), [])

    def test_following_verb_marks_any_branch(self):
        """「手元の枝」「版の枝」も、あとに「にコミット」「に積む」が続けば印がつく。"""
        for text in ("手元の枝にコミットします。", "版の枝に積みます。"):
            with self.subTest(text=text):
                self.assertEqual(len(branch_marks(text)), 1)


if __name__ == "__main__":
    unittest.main()
