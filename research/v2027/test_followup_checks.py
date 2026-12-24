"""Small fabricated panels. No private files, user text or generation."""
from copy import deepcopy
from itertools import product
import json
import unittest

import followup_checks as fc


def case(first=6, last=10, outcome="detractor"):
    grade = fc.ab.segment(last)
    panel = dict(answers={}, latest=grade, previous=fc.ab.segment(first), mode=grade, truth=outcome, industry="demo", later="合成留出",
                 older_refs={"V001"}, history={
                     "surveys": [{"date":"2024-01-01","scores":[first]}, {"date":"2024-12-01","scores":[last]}],
                     "tag_times":[{"tag":"停车费"}],
                     "feedback":[{"ref":"V001","text":"双层窗，预付押金，停车费"},
                                 {"ref":"V002","text":"改了主意，防滑垫，预付押金"}]})
    for arm, i in product(("earlier", "survey", "full"), fc.REPEATS):
        panel["answers"]["Q2", arm, i] = dict(state="answered", direction=grade)
        panel["answers"]["Q3", arm, i] = dict(state="answered", refs=["V001"], reason="双层窗")
    return panel


class Followup(unittest.TestCase):
    def setUp(self):
        self.item = case()
        self.data = {"fictional-id": self.item}
        self.answers = self.item["answers"]

    def test_all_status_combinations(self):
        for states in product(fc.STATES, repeat=3):
            for i, s in enumerate(states, 1):
                self.answers["Q2","full",i].update(state=s, direction="passive" if s=="answered" else None)
            report = fc.workload(self.data, "full")
            self.assertEqual((report["people"],report["changed"],report["down"]), (1,1,1))
            for name, test in dict(any_missing="missing" in states, any_invalid="invalid" in states,
                                   all_abstain=states.count("abstained")==3, any_abstain="abstained" in states,
                                   zero_valid="answered" not in states, all_answered=states.count("answered")==3).items():
                row = report["rules"][name]
                self.assertEqual((row["reviewed"],row["changed"],row["missed"]),(int(test),int(test),1-int(test)))

    def test_selection_cannot_see_outcome(self):
        self.data["control"] = case(9,10,"promoter")
        self.data["rising"] = case(0,0,"passive")
        before = fc.workload(self.data, "survey")
        for row in self.data.values():
            row["truth"] = row["latest"]
        after = fc.workload(self.data, "survey")
        self.assertEqual((before["up"],before["down"],after["changed"]), (1,1,0))
        self.assertEqual(before["rules"]["watch"]["reviewed"],2)
        self.assertEqual(before["rules"]["adjacent"]["reviewed"],1)
        for k, v in before["rules"].items():
            self.assertEqual(v["reviewed"],after["rules"][k]["reviewed"])
            self.assertEqual(v["reviewed"],v["stable"]+v["up"]+v["down"])
            self.assertEqual(before["changed"],v["missed"]+v["changed"])

    def test_ambiguous_or_mismatched_survey_rejected(self):
        for item in ([9,10],[],[True],["9"],[11],[-1],[6]):
            row = case()
            row["history"]["surveys"][1]["scores"] = item
            with self.assertRaises(ValueError):
                fc.workload({"p":row},"full")
        self.item["history"]["surveys"][1]["date"] = "2023-12-31T16:00:00Z"
        with self.assertRaises(ValueError):
            fc.workload(self.data,"full")

    def test_incomplete_or_invalid_answer_rejected(self):
        for arm in ("earlier","time","unrelated"):
            with self.assertRaises(ValueError):
                fc.workload(self.data,arm)
        for value in ({"state":"missing","direction":"passive"},{"state":"answered","direction":"unknown"}):
            self.answers["Q2","survey",1] = value
            with self.assertRaises(ValueError):
                fc.workload(self.data,"survey")
        self.answers.pop(("Q3","full",3))
        with self.assertRaises(ValueError):
            fc.detail_turnover(self.data)

    def test_turnover_mutually_exclusive_old_new_and_combined(self):
        self.answers["Q3","full",1].update(refs=["V002"],reason="防滑垫")
        self.answers["Q3","full",2].update(refs=["V002"],reason="防滑垫，预付押金")
        self.answers["Q3","survey",3].update(reason="停车费")
        self.answers["Q3","full",3].update(reason="预付押金")
        out = fc.detail_turnover(self.data)
        self.assertEqual(out["counts"]["old_before"],dict(neither=0,old=0,new=1,both=1))
        self.assertEqual(out["counts"]["none_before"],dict(neither=0,old=1,new=0,both=0))
        self.assertEqual((out["both_have_detail"],out["with_identical_fragment"]),(2,0))
        self.assertEqual(out["people_by_change"],dict(gain=1,even=0,loss=0))
        self.assertEqual(out["new_quote_cues"]["any"],1)
        self.assertEqual(out["subsets"]["all"]["cited_old"],1)
        self.assertEqual(out["subsets"]["all"]["hit_old"],2)
        self.assertEqual(out["subsets"]["all"]["earlier_detail_in_survey"],2)
        for s in ("fictional-id","V002","双层窗","防滑垫","2024-12"):
            self.assertNotIn(s,json.dumps(out,ensure_ascii=False))

    def test_label_overlap_peer_exclusion_and_boundaries(self):
        peer = self.data["other"] = deepcopy(self.item)
        self.assertEqual(fc.detail_turnover(self.data)["counts"]["none_before"]["neither"],6)
        peer["industry"] = "another"
        self.assertEqual(fc.detail_turnover(self.data)["with_identical_fragment"],6)
        self.answers["Q3","full",1].update(reason="双，层窗，停车费")
        self.answers["Q3","full",2].update(reason="防滑垫")
        self.answers["Q3","full",3].update(state="abstained",reason="",refs=[])
        out = fc.detail_turnover(self.data)
        self.assertEqual(out["counts"]["old_before"]["neither"],3)
        self.assertEqual(out["people_by_change"]["loss"],1)
        self.assertEqual(out["with_identical_fragment"],3)

    def test_projects_both_research_designs_without_mutating(self):
        import evidence_trial as et
        import update_diagnostics as ud
        for temporal in (True,False):
            spec = et.sample_spec()
            if temporal:
                spec["design"] = ud.hu.DESIGN
            demo = et.ROOT / "skills/authentic-user-v2027/examples/profiles"
            key,prompts = et.build(spec,demo,"1"*64,True)
            raw = et.demo_responses(key)
            sealed = et.seal(key,raw)
            targets = et.outcomes(key,spec,demo,raw,sealed)
            data = (ud if temporal else ud.cd).dataset(key,raw,sealed,targets,prompts)
            original = deepcopy(data)
            out = fc.workload(data,"full" if temporal else "text")
            self.assertEqual(out["people"],1)
            if temporal:
                self.assertEqual(fc.detail_turnover(data)["subsets"]["all"]["planned"],3)
            self.assertEqual(original,data)

    def test_subgroups_share_all_peers_and_holdout_cannot_change_lexicon(self):
        self.data["second"] = case(9,10,"promoter")
        for i in fc.REPEATS:
            self.answers["Q3","full",i].update(refs=["V002"],reason="防滑垫")
        out = fc.detail_turnover(self.data)
        self.assertEqual(out["subsets"]["later_changed"]["available"],0)
        self.assertEqual(out["subsets"]["later_changed"]["cited"],3)
        self.data["second"]["industry"] = "other"
        out = fc.detail_turnover(self.data)
        self.assertEqual(out["subsets"]["later_changed"]["hit"],3)
        self.assertEqual(out["subsets"]["later_same"]["hit"],0)
        self.item["truth"] = "promoter"
        control = fc.detail_turnover(self.data)
        self.assertIsNone(control["subsets"]["later_changed"])
        self.assertEqual(out["counts"],control["counts"])
        self.assertEqual(out["subsets"]["all"],control["subsets"]["all"])

    def test_multiple_new_sources_and_q2_abstention(self):
        self.item["history"]["feedback"].append({"ref":"V003","text":"停车费"})
        self.answers["Q3","full",1].update(reason="防滑垫",refs=["V003"])
        self.answers["Q3","full",2].update(reason="防滑垫",refs=["V002","V003"])
        self.answers["Q2","full",2].update(state="abstained",direction=None)
        out = fc.detail_turnover(self.data)["subsets"]["all"]
        self.assertEqual((out["available"],out["cited"],out["any_novel_cited"]),(3,2,1))
        self.assertEqual((out["hit"],out["hit_and_abstained"],out["people_used"]),(1,1,1))

    def test_bad_window_or_attribution_rejected(self):
        for width in (True,5,0,2.5):
            with self.assertRaises(ValueError):
                fc.detail_turnover(self.data,width)
        for bad in (["V001","V001"],["V003"],["V002"],[]):
            self.answers["Q3","survey",1].update(refs=bad)
            with self.assertRaises(ValueError):
                fc.detail_turnover(self.data)

    def test_old_reference_reappearing_inside_new_source_stays_old(self):
        self.answers["Q3","full",1].update(reason="预付押金",refs=["V002"])
        self.answers["Q3","full",2].update(reason="停车费",refs=["V001"])
        out = fc.detail_turnover(self.data)
        self.assertEqual(out["counts"]["old_before"],dict(neither=1, old=2, new=0, both=0))
        self.assertEqual((out["both_have_detail"], out["with_identical_fragment"]),(2,1))


if __name__ == "__main__":
    unittest.main()
