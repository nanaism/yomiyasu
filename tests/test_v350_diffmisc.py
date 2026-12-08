"""3.5.0: diff のそのほかの直し。

1. 漢字か仮名のすぐあとの半角の「*」1字に続く負の数（売上は前年比*-3%でした）を、伏せた番号の区切りと読まない（issue #78 の11）。
   1字の「*」でも、ハイフンか数字のすぐあと（090-*-1234、12*-5678）と、記号や英字のすぐあと（〒*-0001）は今までどおり伏せ字。
2. かっこの記号そのものを語るかぎかっこ（「「」で始まる、「」」の後ろ）を、かぎかっことして対応を取らない（issue #83）。
   語る形と読むと対応の取れないかっこが増える行（「「」と書いて」と言った）は、今までどおり入れ子のかぎかっこと読む。
3. 主題の句の宛名で、名前の頭に漢字を足した別の名前（受付は林さん、→ 受付は小林さんが）を同じ名前と読まない（issue #88）。
   足した漢字と合わせて4字以上の並び（受付担当田中さん、田中太郎さん）は、今までどおり同じ名前と読む。
4. --fail-on のヘルプに、kind が negation の候補は数え、kind が topic の候補は subkind が negation でも数えないことを書く
   （issue #96、PR #98）。

文はすべて合成の文（issue の表の文と、直すときに作った文）。
"""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import yomiyasu_diff  # noqa: E402


def run(old, new):
    return yomiyasu_diff.diff(old + "\n", new + "\n")


def numbers(old, new):
    return [(r["subkind"], r["detail"].get("removed"), r["detail"].get("added"))
            for r in run(old, new)["meaning_risks"] if r["kind"] == "number"]


def kinds(old, new):
    return [(r["kind"], r["subkind"]) for r in run(old, new)["meaning_risks"]]


def addressees(old, new):
    return [c["subkind"] for c in run(old, new)["immutable"]["candidates"] if c["subkind"] == "addressee"]


class SingleStarMinusTest(unittest.TestCase):
    """1. 漢字か仮名のすぐあとの「*」1字に続く「-」は符号に読む。"""

    def test_sign_after_single_star(self):
        for old, new, removed, added in (("売上は前年比*-3%でした。", "売上は前年比*3%でした。", ["-3"], ["3"]),
                                         ("気温は*-5度でした。", "気温は*5度でした。", ["-5"], ["5"]),
                                         ("差額は合計*-1,200円です。", "差額は合計*1,200円です。", ["-1"], ["1"]),
                                         ("変化はグラフ*-8%です。", "変化はグラフ*+8%です。", ["-8"], ["+8"])):
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), [("replaced", removed, added)])
                self.assertEqual(run(old, new)["fail_on_meaning_risk_count"], 1)

    def test_unchanged_sign_after_single_star_is_quiet(self):
        self.assertEqual(kinds("売上は前年比*-3%でした。", "売上は、前年比*-3%でした。"), [])

    def test_single_star_masks_stay_masks(self):
        # ハイフンか数字のすぐあとと、記号か英字のすぐあとの1字の「*」は、今までどおり伏せ字（消えた数値だけが出る）
        for old, new, lost in (("電話は090-1-1234です。", "電話は090-*-1234です。", ["1"]),
                               ("番号は12-3-5678です。", "番号は12*-5678です。", ["3"]),
                               ("旧住所は〒150-0001です。", "旧住所は〒*-0001です。", ["150"])):
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), [("lost", lost, [])])
        self.assertEqual(numbers("番号はID*-0012です。", "番号はID*0012です。"), [])

    def test_runs_of_stars_keep_their_reading(self):
        # 2字以上の「*」の並びと、強調の印の読み方は 3.4.1 と同じ
        self.assertEqual(numbers("電話番号は090-1234-5678です。", "電話番号は090-****-5678です。"), [("lost", ["1234"], [])])
        self.assertEqual(numbers("前年比は**-3%**でした。", "前年比は**3%**でした。"), [("replaced", ["-3"], ["3"])])
        self.assertEqual(numbers("売上は**前年比**-3%でした。", "売上は**前年比**3%でした。"), [("replaced", ["-3"], ["3"])])
        self.assertEqual(numbers("差額は*-1,200円*です。", "差額は*1,200円*です。"), [("replaced", ["-1"], ["1"])])
        # 限界に書いた形（強調の記号と一部を伏せた番号が同じ行）は 3.4.1 と同じ出力
        self.assertEqual(numbers("**電話 090-1234-5678**", "**電話 090-12**-5678"),
                         [("replaced", ["1234"], ["12"]), ("replaced", ["5678"], ["-5678"])])


class QuoteMentionTest(unittest.TestCase):
    """2. かっこの記号を語るかぎかっこ。"""

    ISSUE_OLD = "# 題\n\n「「」で始まる行は下がって見える。左は詰めていない。「」」の後ろは空ける。"
    ISSUE_NEW = "# 題\n\n「「」で始まる行は下がって見える。上は詰めていない。「」」の後ろは空ける。"

    def test_issue_example_has_no_quote_candidate(self):
        self.assertNotIn("quote", [k for k, _ in kinds(self.ISSUE_OLD, self.ISSUE_NEW)])

    def test_real_quotes_in_the_same_line_still_show(self):
        for old, new in (("「「」で始まる行は「必要」と書く。", "「「」で始まる行は「不必要」と書く。"),
                         ("『「』と書く行は「行く」と言う。", "『「』と書く行は「行かない」と言う。"),
                         ("「「」と「」」の間は「詰める」と書く。", "「「」と「」」の間は「空ける」と書く。"),
                         ("彼は「行く」と言った。", "彼は「行かない」と言った。")):
            with self.subTest(old=old, new=new):
                self.assertIn("quote", [k for k, _ in kinds(old, new)])

    def test_words_between_mentions_are_outside_quotes(self):
        for old, new in (("「「」と「」」の間は詰める。", "「「」と「」」の間は空ける。"),
                         ("「（」で始まる行と、『』』で終わる行は下げる。", "「（」で始まる行と、『』』で終わる行は上げる。")):
            with self.subTest(old=old, new=new):
                self.assertNotIn("quote", [k for k, _ in kinds(old, new)])

    def test_line_quotes(self):
        found, tops = yomiyasu_diff._line_quotes("「「」で始まる行は「必要」と書く。「」」の後ろ。")
        self.assertEqual([(bracket, content) for _, bracket, content in found], [("「」", "必要")])
        self.assertEqual(tops, [(9, 13)])
        # 語る形と読むと対応の取れないかっこが増える行は、今までどおり入れ子のかぎかっこ
        found, tops = yomiyasu_diff._line_quotes("「「」と書いてください」と言った。")
        self.assertEqual([content for _, _, content in found], ["「」と書いてください", ""])
        self.assertEqual(tops, [(0, 12)])
        found, _ = yomiyasu_diff._line_quotes("「「」」")
        self.assertEqual([content for _, _, content in found], ["「」", ""])
        # かぎかっこのない行と、語る形のない行は今までどおり
        self.assertEqual(yomiyasu_diff._line_quotes("彼は「うん。そう。」と言った。")[0], [(2, "「」", "うん。そう。")])
        self.assertEqual(yomiyasu_diff._line_quotes("地の文だけの行。"), ([], []))


class AddresseeNameHeadTest(unittest.TestCase):
    """3. 名前の頭に漢字を足した別の名前。"""

    def test_names_with_added_head_are_candidates(self):
        for old, new in (("受付は林さん、確認をお願いします。", "受付は小林さんが担当します。"),
                         ("受付は森さん、確認をお願いします。", "受付は大森さんが担当します。"),
                         ("受付は木さん、確認をお願いします。", "受付は佐々木さんが担当します。"),
                         ("受付は小林さん、確認をお願いします。", "受付は林さんが担当します。"),
                         ("初日の受付は林さん、二日目は森さん、確認をお願いします。", "初日の受付は小林さん、二日目は森さんが担当します。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(addressees(old, new), ["addressee"])

    def test_same_names_are_quiet(self):
        for old, new in (("受付は林さん、確認をお願いします。", "受付は林さんが担当します。"),
                         ("初日の受付は田中さん、確認をお願いします。", "初日の受付は田中さんが担当します。"),
                         # 足した漢字と合わせて4字以上の並びは、名前の前の語か氏名の全体として今までどおり同じ名前と読む
                         ("受付は田中さん、確認をお願いします。", "受付担当田中さんが担当します。"),
                         ("受付は太郎さん、確認をお願いします。", "受付は田中太郎さんが担当します。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(addressees(old, new), [])

    def test_other_names_still_show(self):
        self.assertEqual(addressees("受付は林さん、確認をお願いします。", "受付は森さんが担当します。"), ["addressee"])
        self.assertEqual(addressees("受付は林さん、確認をお願いします。", "受付はハヤシさんが担当します。"), ["addressee"])


class FailOnTopicHelpTest(unittest.TestCase):
    """4. --fail-on のヘルプの topic の書き方と、issue #96 の2つの組の終了コード。"""

    def test_help_names_counted_negation_and_topic(self):
        process = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "yomiyasu_diff.py"), "--help"],
                                 stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=60)
        self.assertEqual(process.returncode, 0)
        text = "".join(process.stdout.split())
        self.assertIn("否定の変化はJSONのkindがnegationのときに数えます。", text)
        self.assertIn("話題（〜は、〜ではなど）ごとの候補（kindがtopic）は、人の組み合わせが入れ替わった場合も、"
                      "否定が別の話題へ移った場合（subkindがnegation）も数えません。", text)

    def test_issue_pairs(self):
        one = run("旧版は使えませんが、新版は使えます。", "旧版は使えますが、新版は使えません。")
        self.assertIn(("negation", None), [(r["kind"], r["subkind"]) for r in one["meaning_risks"]])
        self.assertEqual(one["fail_on_meaning_risk_count"], 1)
        two = run("旧版は使えません。新版は使えます。", "旧版は使えます。新版は使えません。")
        self.assertEqual([(r["kind"], r["subkind"]) for r in two["meaning_risks"]], [("topic", "negation")])
        self.assertEqual(two["fail_on_meaning_risk_count"], 0)


if __name__ == "__main__":
    unittest.main()


class SingleStarIdTest(unittest.TestCase):
    """漢字か仮名のすぐあとの「*」1字は、値が量と分かるときだけ符号に読む（伏せた番号の値は今までどおり伏せ字と読む）。"""

    def _fail(self, old, new):
        return yomiyasu_diff.diff(old + "\n", new + "\n")["fail_on_meaning_risk_count"]

    def test_masked_ids_stay_quiet(self):
        for old, new in (("社員番号12-0012です。", "社員番号*-0012です。"), ("番号は12-0012です。", "番号は*-0012です。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(self._fail(old, new), 0)

    def test_quantities_after_a_single_star_are_signed(self):
        for old, new in (("売上は前年比*-3%でした。", "売上は前年比*3%でした。"), ("気温は前日比*-2℃でした。", "気温は前日比*2℃でした。"),
                         ("差は前年比*-1.5でした。", "差は前年比*1.5でした。")):
            with self.subTest(old=old, new=new):
                self.assertGreaterEqual(self._fail(old, new), 1)
