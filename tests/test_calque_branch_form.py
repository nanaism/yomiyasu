"""calque の型4の枝に足した形。git の語が同じ文になくても、git の branch と分かる言い方なら印をつける。

枝は人の文でも木の枝として使う（枝豆、枝分かれ、小枝、枝に積もった雪）ので、足すのは「作業用の枝」「ローカルの枝」
「枝にコミット」のように、木の枝には使わない言い方だけにする。人の文のつもりで書いた文に印がつかないこと、
言い方を崩すと印が消えることも確かめる。文はすべて自作の合成の文。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import markdown_visibility  # noqa: E402
import yomiyasu_lint  # noqa: E402
from portable import paced_limit, timing_clock  # noqa: E402

TYPE4 = "型4: 英語の短い術語に当てた漢字1字の名詞"


def type4(text, doc_type=None):
    """lint_text の結果のうち calque の型4の候補（内部の欄 _words も残す）。"""
    original = yomiyasu_lint._public_finding
    yomiyasu_lint._public_finding = lambda finding: dict(finding)
    try:
        result = yomiyasu_lint.lint_text(text, doc_type=doc_type)
    finally:
        yomiyasu_lint._public_finding = original
    return [f for f in result["findings"] if f["rule"] == "calque" and TYPE4 in f["message"]]


def branch_marks(text, doc_type=None):
    """型4の枝に当たった候補。"""
    return [f for f in type4(text, doc_type=doc_type) if "枝" in f["_words"]]


# git の語（git、main、rebase、マージ など）を含まない文。足した形だけで印がつく
TARGETS = (
    "作業用の枝は feature/x で、まだコミットしていません。",
    "1.5L の直しを入れた検証用の枝に積みました。",
    "修正用の枝を、レビューに出します。",
    "SKILL.md を書き直し、ローカルの枝にコミットしました。",
    "リモートの枝は、まだ古いままです。",
    "既定の枝から、新しく切り出します。",
    "デフォルトの枝は develop です。",
    "コミット済みの枝を、あとで片付けます。",
    "レビュー中の枝には、手を入れません。",
    "共有のチェックアウトで、別のセッションが枝を切り替えていました。",
    "直しを、手元の枝にプッシュしました。",
    "直しを、手元の枝に push しました。",
    "直しを、手元の枝にpushしました。",
    "テストの直しを枝に積んでから、報告します。",
)
# 人の文のつもりで書いた文（どれにも印がつかない）
KEEPS = (
    "枝豆をゆでて、ビールと一緒に出した。",
    "道が枝分かれしたところで、地図を確かめた。",
    "小枝を拾って、たき火にくべた。",
    "庭の枝に積もった雪が、朝日で解けた。",
    "枝に積雪が残っていた。",
    "庭の枝に積まれた雪が落ちた。",
    "枝に積った雪を払う。",
    "庭の枝に積み重なった雪を、棒で落とした。",
    "庭の枝に積みあがった雪を落とした。",
    "枝に積み上げた雪で、小さな山を作った。",
    "作業用の枝ばさみを買った。",
    "盆栽の既定の枝ぶりを整える。",
    "柿の枝にとまった鳥が、実をつついていた。",
    "作業場の枝を払い、薪にした。",
    "検証の枝葉の部分は、後回しにする。",
    "グローカルの枝という言い方は、聞いたことがない。",
    # 「リモートで…枝を切って」は「リモートの枝」の形ではないので当たらない
    "リモートで作業する日に、庭の枝を切ってもらった。",
    "庭木の枝を、一本だけ切りました。",
)


class CalqueBranchFormTest(unittest.TestCase):
    def test_targets_are_marked(self):
        for text in TARGETS:
            with self.subTest(text=text):
                self.assertIsNone(yomiyasu_lint._CALQUE_BRANCH_CONTEXT.search(text))
                found = branch_marks(text)
                self.assertEqual(len(found), 1, found)
                self.assertEqual(found[0]["severity"], "info")
                self.assertIn("当たった言い方: 枝", found[0]["message"])

    def test_keeps_are_not_marked(self):
        for text in KEEPS:
            with self.subTest(text=text):
                self.assertEqual(branch_marks(text), [])

    def test_form_is_required(self):
        """足した言い方を崩すと、git の語の無い文の印が消える。"""
        for marked, plain in (
                ("ローカルの枝にコミットしました。", "ローカルで、枝の写真を撮りました。"),
                ("作業用の枝は feature/x です。", "作業の枝は feature/x です。"),
                ("別のセッションが枝を切り替えていました。", "別のセッションが枝を切っていました。"),
                ("直しを枝に積んでから、報告します。", "雪が枝に積もってから、報告します。")):
            with self.subTest(marked=marked):
                self.assertEqual(len(branch_marks(marked)), 1)
                self.assertEqual(branch_marks(plain), [])

    def test_git_context_still_marks(self):
        """git の語のある文の枝は、足した形でなくても今までどおり印をつける。"""
        self.assertEqual(len(branch_marks("main から切った枝で、作業を進めます。")), 1)
        # マージ済み・未マージの枝は、マージが git の語なので、足した形に入れなくても当たる
        self.assertEqual(len(branch_marks("マージ済みの枝は、消してかまいません。")), 1)
        self.assertEqual(len(branch_marks("未マージの枝が、三つ残っています。")), 1)
        self.assertEqual(branch_marks("庭の枝で、作業を進めます。"), [])

    def test_quotes_and_code_not_scanned(self):
        """引用とコードの中の言い方には印がつかない。同じ言い方を外に出すと印がつく。"""
        for masked, plain in (("「作業用の枝」という言い方は、引用では見ない。",
                               "作業用の枝という言い方は、引用では見ない。"),
                              ("`ローカルの枝` はコードの中です。", "ローカルの枝 はコードの外です。"),
                              ("> 未マージの枝が残っています。", "未マージの枝が残っています。")):
            with self.subTest(masked=masked):
                self.assertEqual(branch_marks(masked), [])
                self.assertEqual(len(branch_marks(plain)), 1)

    def test_corpus_has_no_new_marks(self):
        paths = sorted((ROOT / "tests" / "corpus").rglob("*.md"))
        self.assertTrue(paths)
        for path in paths:
            text = path.read_text(encoding="utf-8")
            for doc_type in (None,) + tuple(row[0] for row in markdown_visibility.DOC_TYPES):
                with self.subTest(path=path.name, doc_type=doc_type):
                    self.assertEqual(branch_marks(text, doc_type=doc_type), [])

    def test_own_documents_have_no_new_marks(self):
        paths = [ROOT / "skills" / "yomiyasu" / "SKILL.md", ROOT / "README.md", ROOT / "README.en.md"]
        paths += sorted((ROOT / "references").rglob("*.md")) + sorted((ROOT / "docs").glob("*.md"))
        for path in paths:
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertEqual([f["line"] for f in branch_marks(path.read_text(encoding="utf-8"))], [])

    def test_long_lines_finish_quickly(self):
        texts = ["枝" * 100000 + "\n", "作業用の枝と" * 20000 + "\n", "枝に" * 50000 + "\n",
                 "ローカル" * 50000 + "の枝\n", "枝に " * 50000 + "pushx\n"]
        for text in texts:
            with self.subTest(head=text[:6]):
                clock = timing_clock()
                started = clock()
                yomiyasu_lint.lint_text(text)
                elapsed = clock() - started
                limit, detail = paced_limit(2.0, elapsed)
                self.assertLess(elapsed, limit, detail)


if __name__ == "__main__":
    unittest.main()
