#!/usr/bin/env python3
"""v3.6.1（issue #110）の公開の前の6回目のレビューで見つかった形の試験。

- 「だけ」「のみ」の形（_REQUEST_FOCUS）に、「いただける」の「だけ」（残していただければ幸いです、残していただけると助かります）、
  「できるだけ」、「だけど」を数えない。前の作りは、問いの「いただけますか」ともう片方の文の「いただければ」を同じ「〜だけ」と
  見て、頼む動作を打ち消した言い直しを出していなかった（終了コードが0のままの、issue #110 と同じ形）。「いた」に続く「だけ」の
  うち、「書いただけの」「開いただけで」のような「いただける」の形でないものは、前の作りと同じく数える。
- 打ち消した語のすぐ前の「を」で受けた語は、もう片方の文の同じ種類の字の並びの終わりにあれば、同じ語とみる（書類 と 申請書類、
  データ と テストデータ、資料 と 会議資料）。1字の語は前のまま（車 と 電車 は別の語）。
- 送り仮名のある動詞の打ち消し（申し込まずに）は、送り仮名を除いた字の並び（申込）がもう片方の文にあれば、同じ動詞とみる
  （お申込み、お取消し、お引継ぎ、お振込み）。
- 打ち消しと「だけ」をくり返す長い文でも、「だけ」の前の語をもう片方の文で探すのは同じ字の並びにつき一度だけ
  （_request_focus_test）。

3.6.0 と同じ答えのまま直らない形（CHANGELOG の 3.6.1 の「限界」）も、答えが変わったら気づけるように入れる。

文はすべてこのファイルで作った合成の文。
"""

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yomiyasu_diff  # noqa: E402
from portable import paced_limit, timing_clock  # noqa: E402

QUESTION = ("sentence_type", "question")


def run(before, after):
    return yomiyasu_diff.diff(before + "\n", after + "\n")


def kinds(result):
    return [(risk["kind"], risk["subkind"]) for risk in result["meaning_risks"]]


class ReviewSixTest(unittest.TestCase):
    # 出す: (元, 後)。「いただける」の「だけ」を「〜だけ」と見て外していた組（両方の向き）
    POLITE_ENDINGS = (
        ("データを削除していただけますか。", "データは削除せずに残していただければ幸いです。"),
        ("データを削除していただけますか。", "データは削除せずに残していただけると助かります。"),
        ("データを削除していただけますか。", "データは削除せずに残していただけますと幸いです。"),
        ("データを削除していただけますか。", "データは削除せずに残していただけますよう、お願いいたします。"),
        ("資料を送っていただけますか。", "資料は送らずに保管していただければ幸いです。"),
        ("会議に参加していただけますか。", "会議には参加せずに待機していただけると助かります。"),
        ("このブランチはマージせずに待っていただけますか。", "このブランチをマージしていただければ幸いです。"),
        ("このブランチはマージせずに待っていただけますか。", "このブランチをマージしていただけると助かります。"),
        ("データを削除せずに残していただけますか。", "データを削除していただけますと幸いです。"),
        ("内容を確認せずに送っていただけますか。", "内容をご確認いただければ幸いです。"),
    )
    # 出す: (元, 後)。「だけ」の前の語が両方の文にあっても、何かに限る「だけ」でない組
    NOT_FOCUS = (
        ("資料をできるだけ早く送っていただけますか。", "資料は送らずに、できるだけ早く持参してください。"),
        ("データをできるだけ削除していただけますか。", "データは削除せずに、できるだけ残してください。"),
        ("急ぎなんだけど、資料を送ってもらえますか。", "資料は送らずに、急ぎなんだけど、持参してください。"),
    )
    # 出す: (元, 後)。打ち消した語の前の「を」の語が、もう片方の文の語の並びの終わりにある組
    COMPOUND_OBJECTS = (
        ("申請書類を提出していただけますか。", "書類を提出せずに、保管してください。"),
        ("テストデータを削除していただけますか。", "データを削除せずに残してください。"),
        ("顧客情報を更新していただけますか。", "情報を更新せずに、現状のままにしてください。"),
        ("会議資料を送っていただけますか。", "会議の資料を送らずに、手元に置いてください。"),
        ("ログファイルを削除していただけますか。", "ファイルを削除せずに残してください。"),
    )
    # 出す: (元, 後)。送り仮名の違う同じ動詞を打ち消した組
    OKURIGANA = (
        ("セミナーにお申込みいただけますか。", "セミナーには申し込まずに、資料だけ請求してください。"),
        ("予約をお取消しいただけますか。", "予約は取り消さずに、日時だけ変えてください。"),
        ("業務をお引継ぎいただけますか。", "業務は引き継がずに、今の担当のままにしてください。"),
        ("代金をお振込みいただけますか。", "代金は振り込まずに、窓口で支払ってください。"),
        ("荷物をお受取りいただけますか。", "荷物は受け取らずに、送り主に戻してください。"),
        ("申請を取下げていただけますか。", "申請は取り下げずに、そのまま進めてください。"),
    )
    # 出さない: (元, 後)。前の作りと同じく、別の相手や別のやり方の打ち消しと読む組（3.6.0 と同じ）
    NOT_FOUND = (
        ("古いファイルだけを削除していただけますか。", "新しいファイルは削除せずに、古いファイルだけを消してください。"),
        ("田中さんにだけ送信していただけますか。", "全員には送信せずに、田中さんにだけ送ってください。"),
        ("このカードをそっと挿入していただけますか。", "このカードを、力を入れずにそっと差し込んでください。"),
        ("電車で行っていただけますか。", "車を使わずに、電車を使ってください。"),
        ("力を合わせて、取り組んでいただけますか。", "互いに張り合わずに、協力して取り組んでください。"),
        ("資料を送っていただけますか。", "資料は早く送らずに、確認してから持参してください。"),
        ("下書きを書いただけのファイルを削除していただけますか。",
         "清書したファイルは削除せずに、下書きを書いただけのファイルを消してください。"),
        ("一度開いただけのファイルを削除していただけますか。",
         "よく使うファイルは削除せずに、一度開いただけのファイルを消してください。"),
    )
    # 限界: 頼む内容が変わっても出ない組（3.6.0 と同じ）。「を」で受けた語を別の語に言い換えた組、語を足して長くした組、
    # 「全く」「決して」のような語のすぐあとの打ち消し
    MISSED = (
        ("資料を送っていただけますか。", "書類を送らずに、手元に保管してください。"),
        ("こちらの資料をご確認いただけますか。", "内容を確認せずに、そのまま進めてください。"),
        ("請求書を送っていただけますか。", "請求書類を送らずに、手元に保管してください。"),
        ("資料を送っていただけますか。", "資料は全く送らずに保管してください。"),
    )

    def assert_found(self, before, after):
        with self.subTest(before=before, after=after):
            result = run(before, after)
            self.assertIn(QUESTION, kinds(result))
            self.assertGreaterEqual(result["fail_on_meaning_risk_count"], 1)

    def assert_not_found(self, before, after):
        with self.subTest(before=before, after=after):
            self.assertNotIn(QUESTION, kinds(run(before, after)))

    def test_polite_endings(self):
        for before, after in self.POLITE_ENDINGS:
            self.assert_found(before, after)

    def test_not_focus(self):
        for before, after in self.NOT_FOCUS:
            self.assert_found(before, after)

    def test_compound_objects(self):
        for before, after in self.COMPOUND_OBJECTS:
            self.assert_found(before, after)

    def test_okurigana(self):
        for before, after in self.OKURIGANA:
            self.assert_found(before, after)

    def test_not_found(self):
        for before, after in self.NOT_FOUND:
            self.assert_not_found(before, after)

    def test_limits(self):
        for before, after in self.MISSED:
            self.assert_not_found(before, after)

    def test_focus_words(self):
        """「いただける」「できるだけ」「出来るだけ」「だけど」「だけれど」の「だけ」は数えず、ほかの「だけ」「のみ」は数える。
        「いた」に続く「だけ」は、いただける の形（な、ま、る、れ、た、て、ず、よ が続く）のときだけ数えない。"""
        for text in ("残していただければ", "残していただけると", "送っていただけますか", "送っていただけないでしょうか",
                     "送っていただけたら", "送っていただけて", "送っていただけず", "送っていただけよう",
                     "できるだけ早く", "出来るだけ早く", "急ぎなんだけど", "急ぎなんだけれど", "確認だけでなく",
                     "確認のみならず", "書いただけでなく"):
            with self.subTest(text=text):
                self.assertIsNone(yomiyasu_diff._REQUEST_FOCUS.search(text))
        for text in ("古いファイルだけを", "表紙だけ", "社員のみに", "確認しただけで", "書いただけで", "一度開いただけの",
                     "聞いただけです", "頂いただけを"):
            with self.subTest(text=text):
                self.assertIsNotNone(yomiyasu_diff._REQUEST_FOCUS.search(text))

    def test_word_in(self):
        """2字以上の語は、同じ種類の字の並びの終わりにあれば含まれるとみる。1字の語と、並びの途中の語は含まれるとみない。"""
        for word, text, expected in (("書類", "申請書類を提出", True), ("データ", "テストデータを削除", True),
                                     ("資料", "会議資料を送って", True), ("車", "電車を使って", False),
                                     ("資料", "会議資料室を使って", False), ("資料", "資料を送って", True)):
            with self.subTest(word=word, text=text):
                self.assertIs(yomiyasu_diff._request_word_in(word, text), expected)


class ReviewSixTimingTest(unittest.TestCase):
    # 打ち消しと「だけ」をくり返す1,000字以内の組（6回目のレビューの遅い形）。もう片方の文の「だけで」は「だけでなく」の形で
    # 「〜だけ」に数えないので、前の作りは打ち消しの数×「だけ」の数×もう片方の文の「だけで」の数だけ探していた
    SHAPES = {
        "repeat": ("なだけで" * 246 + "な" + "送付していただけますか。",
                   "急がずに、" * 99 + "なだけ、" * 124 + "保管してください。"),
        "denser": ("なだけで" * 246 + "な" + "送付していただけますか。",
                   "急ずに、" * 124 + "なだけ、" * 123 + "保管してください。"),
    }

    def test_repeated_focus_finishes_quickly(self):
        """打ち消しと「だけ」をくり返す1,000字以内の文の組でも、問いの形の依頼の言い直しの判定は1形0.5秒以内。"""
        limit = yomiyasu_diff._REQUEST_NEGATION_MAX
        clock = timing_clock()
        for name, (old, new) in self.SHAPES.items():
            self.assertLessEqual(max(len(old), len(new)), limit)
            with self.subTest(shape=name):
                started = clock()
                yomiyasu_diff._request_restated(old, new)
                limit_seconds, detail = paced_limit(0.5, clock() - started)
                self.assertLess(clock() - started, limit_seconds, detail)


if __name__ == "__main__":
    unittest.main()
