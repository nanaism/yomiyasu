#!/usr/bin/env python3
"""v3.6.1（issue #110）の公開の前の文の確かめで見つかった形の試験。

- もう片方の文で、頼む形を打ち消した言い方の語（返信していただかなくても、ご署名いただく必要はありません、印刷して
  くださらなくても、返信してくれなくても、コピーしていただくことはありません、印刷していただくには及びません）は、頼む動作の
  語に数えない。その語を「〜せずに」で打ち消した推敲は、3.6.0 と同じく問いの形の依頼の言い直しと見る。
- 打ち消しを重ねて頼む言い方（ご確認いただかなければならない、ご確認いただかなきゃ、ご確認いただかないと）の語も、頼む動作の
  語に数えない（3.6.0 と同じ）。頼む形を打ち消した言い方と同じ文で別の語を頼むとき（内容をご確認いただけますか）、その語の
  打ち消しは数える。
- 「〜てはならない」「〜てはいけない」の禁止は、禁止の語と語のあいだに打ち消しや「させ」を挟むとき（削除しなくてはいけない）、
  禁止した動作の語を探さない。その語を打ち消した推敲を禁止の言い直しと見ず、3.6.0 と同じく問いの文の候補を出す（削除しなくては
  いけないファイルを確認していただけますか。→ ファイルは削除せずに確認してください。）。

文はすべてこのファイルで作った合成の文。
"""

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import yomiyasu_diff  # noqa: E402

QUESTION = ("sentence_type", "question")


def run(before, after):
    return yomiyasu_diff.diff(before + "\n", after + "\n")


def kinds(result):
    return [(risk["kind"], risk["subkind"]) for risk in result["meaning_risks"]]


def requested(text):
    """text で、打ち消しや禁止を伏せたあとに頼む形のまま残る動作の語（問いの形の依頼の言い直しで、頼む語に数える語）。"""
    unnegated = yomiyasu_diff._request_unnegated(text)
    return yomiyasu_diff._request_requested_words(unnegated, chains=yomiyasu_diff._request_chain_test(unnegated))


def prohibited_words(text):
    return [word for _start, _end, word in yomiyasu_diff._request_prohibit_spans(text)]


class NegatedRequestFormTest(unittest.TestCase):
    # 頼む内容が逆になった組。問いの文の候補を出す
    FOUND = (
        # 頼む形を打ち消した言い方と同じ文で頼んだ別の語を打ち消す
        ("返信していただかなくても結構ですので、内容をご確認いただけますか。", "内容は確認せずに、そのまま保管してください。"),
        # 「〜なくてはならない」「〜なくてはいけない」は禁止の言い直しと見ない（3.6.0 と同じ）
        ("ご確認いただかなくてはならない書類を送っていただけますか。", "書類は確認せずに送ってください。"),
        ("削除しなくてはいけないファイルを確認していただけますか。", "ファイルは削除せずに確認してください。"),
        ("提出しなくてはなりませんので、書類を送っていただけますか。", "提出はせずに、書類を送ってください。"),
    )
    # 頼む内容は変わらない組と、3.6.0 と同じく候補を出さない組
    NOT_FOUND = (
        ("返信していただかなくても結構ですので、内容をご確認いただけますか。", "返信せずに、内容を確認してください。"),
        ("ご返信いただかなくても結構ですので、内容をご確認いただけますか。", "返信はせずに、内容を確認してください。"),
        ("変更していただかなくて結構ですので、そのまま送っていただけますか。", "変更せずに送ってください。"),
        ("署名していただく必要はありませんので、内容だけご確認いただけますか。", "署名はせずに、内容だけ確認してください。"),
        ("ご署名いただく必要もございませんので、内容だけご確認いただけますか。", "署名はせずに、内容だけ確認してください。"),
        ("資料は印刷してくださらなくても大丈夫ですので、画面で確認していただけますか。", "資料は印刷せずに、画面で確認してください。"),
        ("資料は印刷してもらわなくても大丈夫ですので、画面で確認していただけますか。", "資料は印刷せずに、画面で確認してください。"),
        ("ファイルをコピーしていただく必要はありませんので、そのまま開いていただけますか。",
         "ファイルはコピーせずに、そのまま開いてください。"),
        ("押印していただくことはありませんので、署名だけお願いできますか。", "押印はせずに、署名だけしてください。"),
        ("ご返信いただかずとも結構ですので、内容をご確認いただけますか。", "返信はせずに、内容を確認してください。"),
        ("返信してくれなくてもいいので、内容を確認してくれますか。", "返信せずに、内容を確認してください。"),
        ("資料は送ってくださる必要はありませんので、内容だけご確認いただけますか。", "資料は送らずに、内容だけ確認してください。"),
        ("印刷していただくには及びませんので、画面でご確認いただけますか。", "印刷はせずに、画面で確認してください。"),
        ("ご署名いただくまでもありませんので、内容だけご確認いただけますか。", "署名はせずに、内容だけ確認してください。"),
        # 打ち消しを重ねて頼む言い方の語は頼む動作の語に数えず、3.6.0 と同じく候補を出さない（3.6.1 の限界）
        ("ご確認いただかなければならない書類を送っていただけますか。", "書類は確認せずに送ってください。"),
        ("ご確認いただかないと進められないので、書類を送っていただけますか。", "確認はせずに、書類を送ってください。"),
        ("ご確認いただかなきゃいけない書類を送っていただけますか。", "書類は確認せずに送ってください。"),
        ("ご確認いただかなくちゃいけない書類を送っていただけますか。", "書類は確認せずに送ってください。"),
    )
    # 3.6.0 と同じく出す: 禁止した動作を同じ語で打ち消した言い直し（3.6.1 は 3.6.0 が出す候補を外さない）
    KEPT_FROM_V360 = (
        ("削除してはいけないので、残していただけますか。", "削除せずに残してください。"),
    )

    def test_found(self):
        for before, after in self.FOUND:
            with self.subTest(before=before, after=after):
                self.assertIn(QUESTION, kinds(run(before, after)))

    def test_not_found(self):
        for before, after in self.NOT_FOUND:
            with self.subTest(before=before, after=after):
                self.assertNotIn(QUESTION, kinds(run(before, after)))

    def test_kept_from_v360(self):
        """3.6.0 が出す組は、意味が同じでも 3.6.1 も出す。"""
        for before, after in self.KEPT_FROM_V360:
            with self.subTest(before=before, after=after):
                self.assertIn(QUESTION, kinds(run(before, after)))

    def test_only_words_in_request_forms_are_counted(self):
        """頼む動作の語に数えるのは、依頼の語が頼む形のまま続く語だけ。頼む形を打ち消した言い方と、打ち消しを重ねて頼む言い方の
        語は数えない。条件の形は「幸い」などが続くときだけ数え、次の節につなぐ形は、続く節が頼む形のときだけ数える。"""
        self.assertEqual(requested("返信していただかなくても結構ですので、内容をご確認いただけますか。"), {"確認"})
        for text in ("ご確認いただかなければならない書類です。", "ご確認いただかなきゃいけない書類です。",
                     "ご確認いただかなくてはならない書類です。", "ご署名いただく必要はありません。",
                     "印刷していただきたいわけではありません。", "資料をお送りいただければわかります。",
                     "ご確認くださるとわかります。", "確認をお願いしたいわけではありません。", "確認をお願いしたくない。"):
            with self.subTest(text=text):
                self.assertEqual(requested(text), set())
        for text in ("資料を送ってくださらないでしょうか。", "資料を送っていただけますか。", "資料をお送りいただければ幸いです。",
                     "資料を送っていただけます？", "資料を送っていただけない？", "資料をお送りくだされば助かります。"):
            with self.subTest(text=text):
                self.assertEqual(requested(text), {"送"})
        for text in ("確認をお願いできる？", "確認をお願いしたいのですが、よろしいですか？", "確認をお願いいたしたく存じます。",
                     "ご確認くださると幸いです。"):
            with self.subTest(text=text):
                self.assertEqual(requested(text), {"確認"})
        self.assertEqual(requested("印刷して、確認していただく必要はありませんので、保管していただけますか。"), {"保管"})
        self.assertEqual(requested("ご確認いただき、ご返送ください。"), {"確認", "返送"})
        self.assertEqual(requested("ご確認のほどよろしくお願いいたします。"), {"確認"})

    def test_obligation_has_no_prohibited_word(self):
        """「〜てはいけない」「〜てはならない」の前の語は、あいだが送り仮名だけのとき禁止した動作の語にし、打ち消しや「させ」を
        挟むときはしない。"""
        self.assertEqual(prohibited_words("削除してはいけないファイルです。"), ["削除"])
        self.assertEqual(prohibited_words("送ってはならない書類です。"), ["送"])
        self.assertEqual(prohibited_words("削除はしてはいけないファイルです。"), ["削除"])
        for text in ("削除しなくてはいけないファイルです。", "削除しなくってはいけないファイルです。", "削除しないままではいけません。",
                     "削除させてはいけません。", "報告しないようではいけません。"):
            with self.subTest(text=text):
                self.assertEqual(prohibited_words(text), [None])


if __name__ == "__main__":
    unittest.main()
