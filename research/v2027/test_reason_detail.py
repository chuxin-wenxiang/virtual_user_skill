"""Synthetic invariants for sentence diagnostics. Never supply new answers."""
from copy import deepcopy
import unittest

import reason_detail as rd
from test_memory_retention import fixture, encode
from test_memory_trial import ERR


class SentenceTest(unittest.TestCase):
    def test_no_join_across_punctuation(self):
        self.assertNotIn("车晚",rd._grams("接车，晚点"))
        self.assertIn("车晚",rd._grams("接车晚点"))

    def test_earliest_tie_and_no_cross_quote_splice(self):
        sample=rd.fragments("等车。排队。",["排队和等车"])
        self.assertEqual(sample["first"],sample["overlap"])
        self.assertEqual(sample["last"],["排队。"])
        self.assertEqual(sample["original"],["等车。排队。"])
        with self.assertRaises(ERR):rd.fragments("。。",["等车"])

    def test_three_repeats_are_not_three_people(self):
        data=fixture()
        before=deepcopy(data)
        stats=rd.analyze(data,set(data),encode)
        self.assertEqual((stats["matched"],stats["pairs"],stats["new_responses"]),(2,1,0))
        self.assertEqual(data,before)
        for arm in stats["arms"].values():
            self.assertEqual(arm["paired"]["positions"],6)
            self.assertEqual(arm["paired"]["comparisons"],6)
            self.assertEqual(arm["paired"]["people"],2)
            self.assertEqual(arm["multi_sentence"]["positions"],0)
            self.assertEqual(arm["first_leave_one_out"],[])

    def test_only_actual_quotes_enter_the_intersection(self):
        data=fixture()
        d=data["left-id"]
        d["answers"]["Q3","memory",1].update(refs=["S002"])
        d["answers"]["Q3","reference",1].update(reason="看重接车。需要确认。")
        stats=rd.analyze(data,set(data),encode)["arms"]
        self.assertEqual(stats["memory"]["paired"]["positions"],5)
        self.assertEqual(stats["reference"]["multi_sentence"]["positions"],1)
        self.assertEqual(stats["behavior"]["paired"]["positions"],6)

    def test_disjoint_reports_missing_separately_from_ties(self):
        d=fixture()
        for encode_fn,expect in [(encode,(1,0)),(lambda xs:{s:(0,0) for s in xs},(0,1))]:
            measured=rd.analyze(d,set(d),encode_fn,disjoint=True)
            a=measured["arms"]["behavior"]["disjoint_first"]
            self.assertEqual((a["sets"],a["pairs"]),(1,1))
            self.assertEqual((a["tied"],a["missing"]),expect)
            self.assertEqual(a["median"],None if a["missing"] else 0)

    def test_disjoint_people_weighted_even_when_not_every_response_is_present(self):
        d=fixture()
        for i in rd.REPEATS:
            d["left-id"]["answers"]["Q3","behavior",i].update(reason="接车。晚餐。")
        measured=rd.analyze(d,set(d),encode,disjoint=True)["arms"]["behavior"]
        a=measured["disjoint_first"]
        self.assertEqual(a["median"],measured["paired"]["relative_to_original"]["first"]["difference"])

    def test_no_peers_and_invalid_eligibility(self):
        d=fixture()
        self.assertFalse(rd.analyze(d,{"left-id"},encode)["arms"])
        with self.assertRaises(ERR):rd.analyze(d,{"other"},encode)


if __name__=="__main__":
    unittest.main()
