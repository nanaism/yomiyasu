"""3.5.0: diff の「原文にない保証」と「原文にない再発防止の誓い」（kind promise、subkind guarantee と prevention）の直し。

- issue #86: 保証の句の読点の後ろに足した語を、原文のほかの保証の句（言い方の違う句）から消えた語で打ち消していた。消えた語は、
  推敲後の句と言い方が同じ原文の句の中身だけで数える。
- issue #87: 同じ言い方の保証の句が原文に2つあるとき、原文の1つの句（Free プラン）を推敲後の2つの句（Free プラン、Free Plus プラン）に
  対応付けていた。相手と条件が同じ句を先に対応付け、残りを1対1で対応付ける。
- issue #78 の2つ目のコメントの5: 句のすぐ前の語（保証の相手）では、客を指す語（顧客、カスタマー、お客様）と使う人を指す語（ユーザー、
  利用者）を別の語にそろえる（3.4.0 と同じく候補に出す）。修飾と主題の語、読点の後ろの中身の語は 3.4.1 と同じく1つにそろえる。

文はすべて合成の文（issue の表の文と、直すときに作った文）。
"""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import yomiyasu_diff  # noqa: E402

G = "引き続きご利用いただけます。"
F = "追加の費用は発生いたしません。"


def promise_risks(old, new):
    result = yomiyasu_diff.diff(old + "\n", new + "\n")
    risks = [risk for risk in result["meaning_risks"] if risk["kind"] == "promise"]
    return [(risk["subkind"], risk["new"]) for risk in risks], result["fail_on_meaning_risk_count"]


def promises(old, new):
    risks, fail = promise_risks(old, new)
    return [subkind for subkind, _ in risks], fail


class Issue86Test(unittest.TestCase):
    def test_scope_added_after_other_guarantee_is_removed(self):
        old = "旧プランは" + G + "\n品質は担保されます、監査を実施します。"
        new = "旧プランは引き続きご利用いただけます、新プランも同じです。"
        self.assertEqual(promises(old, new), (["guarantee"], 1))

    def test_scope_added_without_other_guarantee_still_reported(self):
        self.assertEqual(promises("旧プランは" + G, "旧プランは引き続きご利用いただけます、新プランも同じです。"), (["guarantee"], 1))

    def test_words_dropped_from_another_kind_of_guarantee_do_not_cancel(self):
        cases = [
            ("追加の費用は発生いたしません、解約金もかかりません。\n旧プランは" + G,
             "追加の費用は発生いたしません。\n旧プランは引き続きご利用いただけます、新プランも同じです。"),
            ("追加の費用は発生いたしません。\n旧プランは引き続きご利用いただけます、新プランも同じです。",
             "追加の費用は発生いたしません、解約金もかかりません。\n旧プランは" + G),
            ("再発しないよう、監視を強化します。\n二度と起きないよう、手順書を見直します。",
             "再発しないよう、監視を強化し、全社に研修を行います。"),
        ]
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new)[1], 1)

    def test_words_dropped_from_same_wording_still_cancel(self):
        # 同じ言い方の句の中身の語を替えただけの推敲は、3.4.1 と同じく出さない
        cases = [
            ("旧プランは" + G + "\n品質は担保されます、監査を実施します。",
             "旧プランは" + G + "\n品質は担保されます、第三者の点検を受けます。"),
            ("再発しないよう、マニュアルを改訂します。", "再発しないよう、手順書を改めます。"),
            ("再発しないよう、アラートの閾値を見直します。", "再発しないよう、警告のしきい値を見直します。"),
            ("再発しないよう、監視を強化します。\n再発しないよう、手順書を見直します。",
             "再発しないよう、監視を強化します。\n再発しないよう、全社に研修を行います。"),
        ]
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new), ([], 0))


class Issue87Test(unittest.TestCase):
    OLD = "Free プランは" + G + "\nBasic プランは" + G

    def test_new_target_is_reported_once(self):
        for new in ("Free プランは" + G + "\nFree Plus プランは" + G, "Free Plus プランは" + G + "\nFree プランは" + G):
            with self.subTest(new=new):
                self.assertEqual(promise_risks(self.OLD, new), ([("guarantee", "Free Plus プランは" + G)], 1))

    def test_reordered_or_unchanged_targets_stay_quiet(self):
        for new in ("Basic プランは" + G + "\nFree プランは" + G, "Free プランは、" + G + "\nBasic プランは、" + G):
            with self.subTest(new=new):
                self.assertEqual(promises(self.OLD, new), ([], 0))

    def test_other_shapes_of_the_same_mapping(self):
        cases = [
            ("Free プランは" + F + "\nBasic プランは" + F, "Free プランは" + F + "\nFree Plus プランは" + F),
            ("法人のお客様は" + G + "\n個人のお客様は" + G, "法人のお客様は" + G + "\n法人会員のお客様は" + G),
            ("Free プランは" + G + "\n\nBasic プランは" + G, "Free プランは" + G + "\n\nFree Plus プランは" + G),
            ("Free プランは" + G + "\nBasic プランは" + G + "\nPro プランは" + G,
             "Free プランは" + G + "\nBasic プランは" + G + "\nFree Plus プランは" + G),
        ]
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new), (["guarantee"], 1))

    def test_one_to_one_mapping_keeps_narrowed_targets_and_notation(self):
        # 相手を狭めた推敲（3.4.1 の限界）と表記だけの推敲は、原文の句が1対1で足りるので出さない
        cases = [
            ("旧プランの利用者は" + G + "\n新プランの利用者は" + G, "旧プランAの利用者は" + G + "\n新プランの利用者は" + G),
            ("法人のお客様は" + G + "\n個人のお客様は" + G, "法人のお客さまは" + G + "\n個人のお客さまは" + G),
            ("当社の製品は" + G + "\n当社のサービスは" + G, "弊社の製品は" + G + "\n弊社のサービスは" + G),
            ("Free プランは" + G + "\nBasic プランは" + G, "Free プランは" + G + "\nBasic Plus プランは" + G),
        ]
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new), ([], 0))

    def test_match_targets_uses_each_original_once(self):
        match = yomiyasu_diff._addition_match_targets

        def agree(after, orig):
            return after.startswith(orig) or orig.startswith(after)

        self.assertEqual(match({"Free": 1, "Free Plus": 1}, {"Free": 1, "Basic": 1}, agree), {"Free"})
        self.assertEqual(match({"Basic": 1, "Free": 1}, {"Free": 1, "Basic": 1}, agree), {"Basic", "Free"})
        self.assertEqual(match({"Free Plus": 2}, {"Free": 1, "Basic": 1}, agree), set())
        # 先に見た句が原文の句を取っても、ほかの句に付け替えられるなら両方対応する
        pairs = {("甲", "乙"), ("甲", "丙"), ("丁", "乙")}
        self.assertEqual(match({"甲": 1, "丁": 1}, {"乙": 1, "丙": 1}, lambda a, o: (a, o) in pairs), {"甲", "丁"})
        self.assertEqual(match({"甲": 1, "丁": 1}, {"乙": 1}, lambda a, o: (a, o) in pairs), {"甲"})


class Issue78CustomerUserTest(unittest.TestCase):
    def test_customer_to_user_head_is_a_different_target(self):
        # 客の側から使う人の側へは相手が替わることがあるので出す（3.4.0 と同じ）
        for old, new in (("お客様", "ユーザー"), ("顧客", "ユーザー"), ("お客様", "利用者"), ("カスタマー", "ユーザー")):
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old + "は" + G, new + "は" + G), (["guarantee"], 1))
                self.assertEqual(promises(old + "は" + F, new + "は" + F), (["guarantee"], 1))

    def test_user_to_customer_head_is_an_honorific_rewrite(self):
        # 使う人をお客様に上げる推敲は、3.4.1 と同じく出さない
        for old, new in (("ユーザー", "お客様"), ("ユーザー", "顧客"), ("利用者", "お客様"), ("ユーザー", "カスタマー")):
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old + "は" + G, new + "は" + G)[0], [])
                self.assertEqual(promises(old + "は" + F, new + "は" + F)[0], [])

    def test_honorific_rewrite_with_a_reworded_tail_stays_quiet(self):
        # 敬語を上げ、読点の後ろの語も言い換えた推敲には出さない（足した語は、原文の使う人の句の消えた語と数え合わせる）
        for old, new in (("ユーザーは引き続きご利用いただけます、追加の手続きは不要です。", "お客様は引き続きご利用いただけます、特別な手続きは不要です。"),
                         ("メンテナンス後も、ユーザーは引き続きご利用いただけます、追加の設定は不要です。",
                          "メンテナンス後も、お客様は引き続きご利用いただけます、特別な設定は不要です。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new)[0], [])

    def test_honorific_rewrite_that_doubles_a_target_is_reported(self):
        # 敬語を上げると同時に、Basic プランの保証を Free プランに重ねた推敲は出す（3.4.1 と同じく2つの行の候補）
        old = "Free プランのユーザーは" + G + "\nBasic プランのユーザーは" + G
        new = "Free プランのお客様は" + G + "\nFree プランのお客様は" + G
        self.assertEqual(promises(old, new), (["guarantee", "guarantee"], 2))

    def test_mixed_heads_unified_to_customer_stay_quiet(self):
        # ユーザーとお客様が混じった文書を、お客様にそろえた推敲は出さない（3.4.1 と同じ。2回目の見直しの F1。原文の側のお客様の句も、
        # 上げた言い方の表に数える）
        for old, new in (
            ("ユーザーは" + G + "\nお客様は" + G, "お客様は" + G + "\nお客様は" + G),
            ("お客様は" + G + "\nユーザーは" + G, "お客様は" + G + "\nお客様は" + G),
            ("メンテナンス中も、ユーザーは" + G + "\n\n移行のあとも、お客様は" + G,
             "メンテナンス中も、お客様は" + G + "\n\n移行のあとも、お客様は" + G),
        ):
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new), ([], 0))

    def test_compound_words_keep_the_341_normalization(self):
        # 複合語の中の客と使う人の語（カスタマーサポート → ユーザーサポート）は、3.4.1 と同じく1つにそろえて出さない
        for old, new in (("カスタマーサポートは" + G, "ユーザーサポートは" + G), ("ユーザーサポートは" + G, "カスタマーサポートは" + G)):
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new)[0], [])

    def test_added_customer_clause_beside_kept_user_clause(self):
        # 使う人の句を残したまま、客の句を足した推敲は、足した保証として出す
        old = "ユーザーは" + G
        new = "ユーザーは" + G + "\nお客様は" + G
        self.assertEqual(promises(old, new), (["guarantee"], 1))

    def test_same_group_heads_and_qualifiers_stay_quiet(self):
        cases = [
            ("ユーザーは" + G, "利用者は" + G),
            ("顧客は" + G, "お客様は" + G),
            ("お客様は" + G, "お客さまは" + G),
            ("お客さんは" + G, "お客様は" + G),
            ("ユーザは" + G, "ユーザーは" + G),
            # 修飾と主題、読点の後ろの中身の語は 3.4.1 と同じく1つにそろえる
            ("既存のユーザーは、移行後も" + G, "既存のお客様は、移行後も" + G),
            ("既存ユーザーは、移行後も" + G, "既存のお客様は、移行後も" + G),
            ("ユーザーの皆様は" + G, "お客様の皆様は" + G),
            ("旧プランは引き続きご利用いただけます、お客様も同じです。", "旧プランは引き続きご利用いただけます、ユーザーも同じです。"),
        ]
        for old, new in cases:
            with self.subTest(old=old, new=new):
                self.assertEqual(promises(old, new)[0], [])
                self.assertEqual(promises(new, old)[0], [])

    def test_head_norm(self):
        norm = yomiyasu_diff._addition_target_norm
        for word in ("顧客", "カスタマー", "客", "客様", "客さま"):
            with self.subTest(word=word):
                self.assertEqual(norm(word, True), "顧客")
                self.assertEqual(norm(word), "利用者")
        for word in ("ユーザー", "ユーザ", "利用者"):
            with self.subTest(word=word):
                self.assertEqual(norm(word, True), "利用者")
                self.assertEqual(norm(word), "利用者")


if __name__ == "__main__":
    unittest.main()
