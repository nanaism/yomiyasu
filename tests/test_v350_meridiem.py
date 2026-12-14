"""3.5.0: 午前・午後と24時制の時刻の直し（issue #78、#85、#94）。

issue #78: 3.3.0 では「意味が変わる恐れ」の数値の候補が出ていて、3.4.0・3.4.1 で出なくなった形を、3.3.0 と同じ候補に戻す。
1. 項目の名前の取り方を広げる（ひらがなを含む名前「保護者のみなさんは」、「：」で書いた時間割、空白でつないだ英数字の名前
   「Team A は」、太字の名前「**小学生**は」、ひらがなで始まる名前「こども会は」、数と「時」のあいだに空白のある「18 時」）。
2. 文をまとめた推敲・分けた推敲で項目どうしの時刻を入れ替えた形は、組の文と前後の組にならなかった文の項目の名前で見分ける。
3. 時刻が1つずつの文で、始まりの時刻を終わりの時刻に書き換えた形（会議は午後2時に始まります。→ 会議の資料の締切は14時です。）
   は、24時制で同じ値でも打ち消さない。
4. 1つの値で2つの値を打ち消さない（閉店は午後8時です。→ 閉店は20時、開店は8時です。）。
issue #85: 同じ時刻の片方を消し、片方を24時制に直した推敲で、組の文の中で打ち消した値を、ほかの組の文で消えた時刻の打ち消しに
使わない。
issue #94: 組の文より前に組の文があるかを、側ごとの最初の組の文の位置で見る（_leading_unpaired。出力は変えない）。

24時制に直しただけの推敲、項目ごと並べ替えた推敲、同じ書き方の時刻をまとめた推敲は、3.4.1 と同じく候補を出さない。
文はすべて合成の文（issue の表の文と、直すときに作った文）。
"""
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import yomiyasu_diff  # noqa: E402


def numbers(old, new):
    """数値の候補の (subkind, 消えた値, 足した値) の並びと、--fail-on=meaning-risk に数える数。"""
    result = yomiyasu_diff.diff(old + "\n", new + "\n")
    found = [(risk["subkind"], risk["detail"]["removed"], risk["detail"]["added"])
             for risk in result["meaning_risks"] if risk["kind"] == "number"]
    return found, result["fail_on_meaning_risk_count"]


# 1. 項目の名前の取り方を広げた入れ替え（issue #78 の 2、3、7、8、9 と、限界に書いていたひらがなで始まる名前）
ITEM_SWAPS = [
    ("小学生は午後3時、中学生は午後6時", "小学生は18 時、中学生は15 時", ["3時", "6時"], ["18", "15"]),
    ("保護者のみなさんは午後3時から、生徒のみなさんは午後6時からです。", "保護者のみなさんは18時から、生徒のみなさんは15時からです。",
     ["3時", "6時"], ["18時", "15時"]),
    ("小学生：午後3時、中学生：午後6時", "小学生：18時、中学生：15時", ["3時", "6時"], ["18時", "15時"]),
    ("Team A は午後3時から、Team B は午後6時からです。", "Team A は18時から、Team B は15時からです。", ["3時", "6時"], ["18時", "15時"]),
    ("**小学生**は午後3時から、**中学生**は午後6時からです。", "**小学生**は18時から、**中学生**は15時からです。",
     ["3時", "6時"], ["18時", "15時"]),
    ("小学生は午後3時から、中学生は午後6時からです。", "小学生は 18 時から、中学生は 15 時からです。", ["3時", "6時"], ["18", "15"]),
    ("こども会は午後3時から、おとな会は午後6時からです。", "こども会は18時から、おとな会は15時からです。", ["3時", "6時"], ["18時", "15時"]),
    ("ひよこ組は午後1時に集合し、うさぎ組は午後2時に集合します。", "ひよこ組は14時に集合し、うさぎ組は13時に集合します。",
     ["1時", "2時"], ["14時", "13時"]),
    ("生徒たちは午後3時から、先生たちは午後6時からです。", "生徒たちは18時から、先生たちは15時からです。", ["3時", "6時"], ["18時", "15時"]),
]

# 1. 出さない組（24時制に直しただけ、項目ごと並べ替えた、太字を外した）
ITEM_QUIET = [
    ("小学生は午後3時、中学生は午後6時", "小学生は15 時、中学生は18 時"),
    ("保護者のみなさんは午後3時から、生徒のみなさんは午後6時からです。", "保護者のみなさんは15時から、生徒のみなさんは18時からです。"),
    ("保護者のみなさんは午後3時から、生徒のみなさんは午後6時からです。", "生徒のみなさんは18時から、保護者のみなさんは15時からです。"),
    ("小学生：午後3時、中学生：午後6時", "小学生：15時、中学生：18時"),
    ("小学生：午後3時、中学生：午後6時", "中学生：18時、小学生：15時"),
    ("Team A は午後3時から、Team B は午後6時からです。", "Team A は15時から、Team B は18時からです。"),
    ("Team A は午後3時から、Team B は午後6時からです。", "Team B は18時から、Team A は15時からです。"),
    ("**小学生**は午後3時から、**中学生**は午後6時からです。", "**小学生**は15時から、**中学生**は18時からです。"),
    ("**小学生**は午後3時から、**中学生**は午後6時からです。", "小学生は15時から、中学生は18時からです。"),
    ("小学生は午後3時から、中学生は午後6時からです。", "小学生は 15 時から、中学生は 18 時からです。"),
    ("こども会は午後3時から、おとな会は午後6時からです。", "こども会は15時から、おとな会は18時からです。"),
    ("こども会は午後3時から、おとな会は午後6時からです。", "おとな会は18時から、こども会は15時からです。"),
]

# 2. 文をまとめた推敲・分けた推敲での入れ替え: (元, 後, 3.3.0 と同じ候補)
MERGED_SWAPS = [
    ("受付は午後3時です。説明会は午後4時からです。", "受付は16時に始め、説明会は15時から行います。",
     [("replaced", ["4時"], ["16時", "15時"]), ("lost", ["3時"], [])]),
    ("会議は午後3時です。懇親会は午後6時です。", "会議は18時、懇親会は15時です。",
     [("replaced", ["3時"], ["18時", "15時"]), ("lost", ["6時"], [])]),
    ("会議は午後3時、懇親会は午後6時です。", "会議は18時です。懇親会は15時です。",
     [("replaced", ["3時", "6時"], ["15時"]), ("added", [], ["18時"])]),
    ("小学生は午後3時から、中学生は午後6時からです。", "小学生は18時から。中学生は15時からです。",
     [("replaced", ["3時", "6時"], ["15時"]), ("added", [], ["18時"])]),
]

# 2. 出さない組（まとめた・分けただけ）
MERGED_QUIET = [
    ("受付は午後3時です。説明会は午後4時からです。", "受付は15時に始め、説明会は16時から行います。"),
    ("受付は午後3時、説明会は午後4時からです。", "受付は15時です。説明会は16時から行います。"),
    ("受付は午後1時に始めます。説明会は午後2時からです。", "受付は13時に始め、説明会は14時から行います。"),
    ("会議は午後3時です。懇親会は午後6時です。", "会議は15時、懇親会は18時です。"),
    ("会議は午後3時、懇親会は午後6時です。", "会議は15時です。懇親会は18時です。"),
    ("開場は午後5時半、開演は午後6時です。", "開場は17時30分です。開演は18時です。"),
]

# 3. 始まりの時刻を終わりの時刻に書き換えた推敲（issue #78 の 1）: (元, 後, 3.3.0 と同じ候補)
ROLE_CHANGES = [
    ("会議は午後2時に始まります。", "会議の資料の締切は14時です。", [("replaced", ["2時"], ["14時"])]),
    ("会議は午後2時に始まります。\n\n参加者は名札を付けてください。", "参加者は名札を付けてください。\n\n会議の資料の締切は14時です。",
     [("lost", ["2時"], []), ("added", [], ["14時"])]),
    ("受付は午後5時までです。", "受付は17時から始まります。", [("replaced", ["5時"], ["17時"])]),
]

# 3. 出さない組（始まりは始まり、終わりは終わりのまま言い換えた。手がかりの語がないか両方ある）
ROLE_QUIET = [
    ("会議は午後2時に始まります。", "会議の開始は14時です。"),
    ("会議は午後2時に始まります。", "会議は14時開始です。"),
    ("会議は午後2時に始まります。", "会議は14時です。"),
    ("受付は午後5時までです。", "受付の締切は17時です。"),
    ("午後6時に閉店します。", "閉店時刻は18時です。"),
    ("午後1時から受付を開始します。", "受付開始は13時です。"),
    ("イベントは午後8時に終わります。", "イベントは20時終了です。"),
    ("申込みの締め切りは午後5時です。", "申込みは17時に締め切ります。"),
    ("店は午後6時に閉まります。", "18時から閉店作業を始めます。"),
    ("会議は午後2時に始まります。\n\n参加者は名札を付けてください。", "参加者は名札を付けてください。\n\n会議の開始は14時です。"),
]

# 4. と issue #85: 1つの値で2つの値を打ち消さない: (元, 後, 候補)
SHARED_VALUES = [
    ("受付は午後2時、説明会も午後2時、閉会は午後5時です。\n懇親会は午後5時です。",
     "受付と説明会は14時、閉会は17時です。\n懇親会です。", [("lost", ["5時"], [])]),
    ("閉店は午後8時です。", "閉店は20時、開店は8時です。", [("added", [], ["20時"])]),
    ("定例会議は午後2時に始まります。\n製品説明会は午後2時に始まります。", "定例会議は始まります。\n製品説明会は14時に始まります。",
     [("lost", ["2時"], [])]),
    ("製品説明会は午後2時に始まります。\n定例会議は午後2時に始まります。", "製品説明会は14時に始まります。\n定例会議は始まります。",
     [("lost", ["2時"], [])]),
    ("受付は午後2時です。会議は午後2時に始まります。資料は14時までに配ります。", "受付は14時です。会議は始まります。資料は14時までに配ります。",
     [("lost", ["2時"], [])]),
]

# 4. と issue #85: 出さない組（24時制に直しただけ、同じ書き方の時刻をまとめた、片方だけを直した）
SHARED_QUIET = [
    ("受付は午後2時、説明会も午後2時、閉会は午後5時です。\n懇親会は午後5時です。",
     "受付と説明会は14時、閉会は17時です。\n懇親会は17時です。"),
    ("定例会議は午後2時に始まります。\n製品説明会は午後2時に始まります。", "定例会議は午後2時に始まります。\n製品説明会は14時に始まります。"),
    ("定例会議は午後2時に始まります。\n製品説明会は午後2時に始まります。", "定例会議は14時に始まります。\n製品説明会は14時に始まります。"),
    ("閉店は午後8時です。", "閉店は20時です。"),
    ("開店は午前8時、閉店は午後8時です。", "開店は8時、閉店は20時です。"),
    ("集合は午前8時、解散は午後8時です。", "解散は20時、集合は8時です。"),
    ("受付は午後2時、開始も午後2時です。", "受付と開始は14時です。"),
    ("説明会は午後2時に始まります。受付も14時に始まります。", "説明会と受付は午後2時に始まります。"),
    ("会議は午後3時に始まります。資料は15時までに配ります。", "会議は15時に始まります。資料は15時までに配ります。"),
]


class ItemNameTest(unittest.TestCase):
    def test_swaps_between_items_with_wider_names_are_reported_as_in_330(self):
        for old, new, removed, added in ITEM_SWAPS:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([("replaced", removed, added)], 1))

    def test_converted_or_reordered_items_stay_quiet(self):
        for old, new in ITEM_QUIET:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([], 0))

    def test_names_of_the_wider_forms(self):
        """名前に取る形（太字の記号と「：」は名前に入れない。ひらがなの頭は節の頭からだけ）。"""
        for text, names in (("保護者のみなさんは午後3時から、生徒のみなさんは午後6時からです。", ["保護者のみなさん", "生徒のみなさん"]),
                            ("小学生：午後3時、中学生：午後6時", ["小学生", "中学生"]),
                            ("Team A は午後3時から、Team B は午後6時からです。", ["Team A", "Team B"]),
                            ("**小学生**は午後3時から、**中学生**は午後6時からです。", ["小学生", "中学生"]),
                            ("こども会は午後3時から、おとな会は午後6時からです。", ["こども会", "おとな会"]),
                            ("開場は午後5時で開演は午後6時です。", ["開場", "開演"]),
                            ("小学生は 15 時から、中学生は 18 時からです。", ["小学生", "中学生"])):
            with self.subTest(text=text):
                sentence = yomiyasu_diff._Sentence(text, 1, 0)
                found = yomiyasu_diff._find_numbers(text, yomiyasu_diff._analyze(text))
                items = yomiyasu_diff._meridiem_items(text, sentence, found, list(range(len(found))))
                self.assertEqual([name for name, _ in items], names)


class ConnectiveNameTest(unittest.TestCase):
    """文頭のつなぎの語（ただし、また、さらに）を推敲で外すか足しても、3.4.1 と同じく項目どうしの入れ替えを出す。"""

    def test_swaps_with_a_dropped_or_added_connective(self):
        for old, new in (("ただし小学生は午後3時から、中学生は午後6時からです。", "小学生は18時から、中学生は15時からです。"),
                         ("また東京会場は午後3時から、大阪会場は午後6時からです。", "東京会場は18時から、大阪会場は15時からです。"),
                         ("ただしA組は午後3時から、B組は午後6時からです。", "A組は18時から、B組は15時からです。"),
                         ("さらに本館は午後1時から、別館は午後4時からです。", "本館は16時から、別館は13時からです。"),
                         ("小学生は午後3時から、中学生は午後6時からです。", "ただし小学生は18時から、中学生は15時からです。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new)[1], 1)

    def test_converting_with_a_dropped_connective_stays_quiet(self):
        self.assertEqual(numbers("ただし小学生は午後3時から、中学生は午後6時からです。", "小学生は15時から、中学生は18時からです。"), ([], 0))


class MergedSplitSwapTest(unittest.TestCase):
    def test_swaps_while_merging_or_splitting_are_reported_as_in_330(self):
        for old, new, found in MERGED_SWAPS:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), (found, len(found)))

    def test_merging_or_splitting_without_a_swap_stays_quiet(self):
        for old, new in MERGED_QUIET:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([], 0))


class StartAndEndTest(unittest.TestCase):
    def test_a_start_time_rewritten_as_an_end_time_is_reported(self):
        for old, new, found in ROLE_CHANGES:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), (found, len(found)))

    def test_rewording_that_keeps_the_role_stays_quiet(self):
        for old, new in ROLE_QUIET:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([], 0))

    def test_roles(self):
        # (役目, 強い語で決まったか)。弱い語（から、まで、集合、出発、解散）は、停止や否定の語のある文では数えない
        for text, role in (("会議は午後2時に始まります。", ("start", True)), ("会議の資料の締切は14時です。", ("end", True)),
                           ("会議は14時です。", None), ("受付は午後3時から5時までです。", None), ("午後5時までに集合してください。", None),
                           ("受付は17時までです。", ("end", False)), ("午後2時に集合してください。", ("start", False)),
                           ("午後5時から受付を停止します。", None), ("会議室は15時から使えません。", None),
                           ("受付は午後5時で終了します。", ("end", True))):
            with self.subTest(text=text):
                found = yomiyasu_diff._find_numbers(text, yomiyasu_diff._analyze(text))
                self.assertEqual(yomiyasu_diff._time_role(yomiyasu_diff._Sentence(text, 1, 0), found), role)

    def test_stop_and_weak_rewordings_stay_quiet(self):
        # 同じ時刻を言い換えただけのお知らせ（停止の語、弱い語どうし）には出さない（3.4.1 と同じ）
        for old, new in (("午後5時から受付を停止します。", "17時に受付を終了します。"),
                         ("午後5時から受付を停止します。", "受付は17時までです。"),
                         ("サーバーは午後11時から停止します。", "サーバーは23時まで使えます。"),
                         ("会場は午後9時に閉まります。", "会場は21時から使えなくなります。"),
                         ("午後10時からメンテナンスのため利用できません。", "利用は22時までです。"),
                         ("受付は午後5時で終了します。", "17時から受付を停止します。"),
                         ("午後2時に集合してください。", "14時までに集まってください。"),
                         ("本日は午後6時から店内の清掃のため営業を休止します。", "本日の営業は18時までです。")):
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([], 0))


class SharedValueTest(unittest.TestCase):
    def test_one_value_does_not_cancel_two(self):
        for old, new, found in SHARED_VALUES:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), (found, len(found)))

    def test_converted_or_merged_times_stay_quiet(self):
        for old, new in SHARED_QUIET:
            with self.subTest(old=old, new=new):
                self.assertEqual(numbers(old, new), ([], 0))


class LeadingUnpairedTest(unittest.TestCase):
    """issue #94: 組の文より前の文は、側ごとの最初の組の文のときだけ読む（組の文ごとに前の文をたどり直さない）。"""

    def test_only_the_first_paired_sentence_reads_the_leading_sentences(self):
        sentences = [yomiyasu_diff._Sentence(f"文{index}。", 1, index * 3) for index in range(1000)]
        with mock.patch.object(yomiyasu_diff, "_sentence_numbers", return_value=[]) as read:
            found = [yomiyasu_diff._leading_unpaired(None, 0, sentences, index, 500) for index in range(500, 1000)]
        self.assertEqual(read.call_count, 500)
        self.assertEqual(len(found[0]), 500)
        self.assertEqual(sum(1 for leading in found[1:] if leading), 0)

    def test_split_sentence_with_the_same_times_stays_quiet(self):
        """1文を開場と開演の2文に分けて24時制にした推敲は、時刻が同じなら候補を出さない（3.4.1 と同じ）。"""
        self.assertEqual(numbers("開場は午後5時半、開演は午後6時です。", "開場は17時30分です。開演は18時です。"), ([], 0))
        self.assertEqual(numbers("消した文です。\n\n開場は午後5時半、開演は午後6時です。", "開場は17時30分です。開演は18時です。"), ([], 0))


if __name__ == "__main__":
    unittest.main()
