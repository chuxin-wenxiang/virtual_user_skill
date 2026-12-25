"""Small synthetic checks for post-seal exclusions and literal stability."""
from copy import deepcopy
import unittest

from test_memory_trial import ERR
import memory_recheck as rc


def case(earlier="加床另收费", recent="接机只到八点", later="说好接机只到八点"):
    d = dict(history=dict(surveys=[dict(ref="S001", scores=[2]), dict(ref="S002", scores=[10])],
                          feedback=[dict(ref="V001", text=earlier), dict(ref="V002", text=recent)],
                          tag_times=[dict(ref="T001", tag="服务")]),
             older_refs={"V001"}, later=later, latest="promoter", truth="promoter",
             repeated=False, answers={})
    for arm in rc.ARMS:
        for i in rc.REPEATS:
            d["answers"]["Q2", arm, i] = dict(state="answered", direction="promoter",
                                                  refs=["S002"], reason="估计沿用最近打分")
            d["answers"]["Q3", arm, i] = dict(state="answered", direction=None,
                                                  refs=["V002"], reason=recent)
    return d


def blank(state):
    return dict(state=state, direction=None, reason="", refs=[])


class Recheck(unittest.TestCase):
    def test_switching_details_with_and_without_a_common_opportunity(self):
        d = case(recent="寄存柜和接站车和行李车")
        for i, text in enumerate(("寄存柜", "接站车", "行李车"), 1):
            d["answers"]["Q3", "behavior", i]["reason"] = text
        d["answers"]["Q3", "memory", 2].update(reason="加床另收费", refs=["V001"])
        cohort = {"p":d}
        result = rc.repeat_detail(cohort, set(cohort))
        self.assertEqual(result["arms"]["reference"]["common_wording"], 1)
        self.assertEqual(result["arms"]["memory"]["no_shared_opportunity"], 1)
        self.assertEqual(result["arms"]["behavior"]["separate_wording"], 1)
        d["answers"]["Q3", "reference", 2] = blank("missing")
        result = rc.repeat_detail(cohort, {"p"})
        self.assertEqual(result["arms"]["reference"]["incomplete"], 1)
        with self.assertRaises(ERR):
            rc.repeat_detail(cohort, {"other"})

    def test_references_are_diagnostic_only_and_do_not_change_registered_results(self):
        d = case()
        d["answers"]["Q2", "behavior", 2]["reason"] = "S001、S002最近两次均为10分"
        d["answers"]["Q2", "reference", 1]["reason"] = "六次同业调查均为10分"
        d["answers"]["Q2", "memory", 3]["reason"] = "最近两次均为0"
        original = deepcopy(d)
        self.assertEqual(rc.reference_flags({"x": d}), {
            ("x", "Q2", "behavior", 2): ["missing_latest_scores", "uncited_locator"],
            ("x", "Q2", "reference", 1): ["too_few_score_times"],
            ("x", "Q2", "memory", 3): ["missing_latest_scores"]})
        self.assertEqual(d, original)

    def test_exclusion_does_not_promote_shared_fragments(self):
        data = {"kept": case(), "unknown": case(), "damaged": case("要看加热费", "排队安检太久")}
        data["kept"]["repeated"] = True
        before = deepcopy(data)
        x = rc.sensitivity(data, {"unknown"}, {"damaged"})
        self.assertEqual(data, before)
        self.assertEqual([x[k]["planned"] for k in ("original", "direct", "intact")], [9, 6, 3])
        self.assertEqual(x["intact"]["arms"]["reference"]["Q3"]["any_detail"], 0)
        self.assertIsNone(x["nonrepeat"])
        self.assertNotIn("kept", str(x))
        self.assertNotIn("接机", str(x))

    def test_changed_does_not_mean_abstentions_are_successes(self):
        d = case()
        d["truth"] = "detractor"
        for n, state in enumerate(("invalid", "abstained", "missing"), 1):
            d["answers"]["Q2", "memory", n] = blank(state)
        x = rc.sensitivity({"p": d}, set(), set())["original"]
        self.assertEqual((x["planned"], x["persist_hits"], x["changed"]), (3, 0, 1))
        c = x["arms"]["memory"]["Q2"]
        self.assertEqual((c["changed_hit"], c["changed_missing"], c["changed_abstained"],
                          c["changed_invalid"], c["answered"]), (0, 1, 1, 1, 0))
        self.assertEqual(x["arms"]["reference"]["Q2"]["latest"], 3)
        self.assertEqual(x["arms"]["reference"]["Q2"]["hit"], 0)

    def test_literal_stability_requires_one_shared_cited_fragment(self):
        d = case(recent="我需要寄存柜和行李车或接站车")
        for i, phrase in enumerate(("寄存柜", "行李车", "接站车"), 1):
            d["answers"]["Q3", "memory", i]["reason"] = phrase
        d["answers"]["Q3", "behavior", 1] = blank("missing")
        d["answers"]["Q3", "behavior", 2]["refs"] = ["T001"]
        x = rc.sensitivity({"p": d}, set(), set())["original"]
        r, m, b = (x["arms"][a]["Q3"] for a in rc.ARMS)
        self.assertEqual((r["same_three_hits"], m["any_three_hits"], m["same_three_hits"]), (1, 1, 0))
        self.assertEqual((b["any_three_hits"], b["unlinked"], b["no_quote"], b["missing"]), (0, 1, 1, 1))
        self.assertEqual(x["two_period_opportunities"], 3)

    def test_no_recent_source_is_distinct_from_no_corresponding_score(self):
        d = case()
        for i, refs in enumerate((["T001"], ["S001"], ["S002"]), 1):
            d["answers"]["Q2", "reference", i]["refs"] = refs
        c = rc.sensitivity({"p": d}, set(), set())["original"]["arms"]["reference"]["Q2"]
        self.assertEqual((c["no_latest_ref"], c["no_score_ref"], c["no_same_grade_ref"]), (2, 1, 2))

    def test_invalid_grid_or_unsealed_references(self):
        for bad in ({"refs": ["V999"]}, {"direction": "detractor"}, {"state": "missing"},
                    {"refs": ["V001", "V001"]}, {"reason": ""}):
            d = case()
            d["answers"]["Q3", "memory", 1].update(bad)
            with self.assertRaises(ERR):
                rc.screen({"p": d})
        d = case()
        del d["answers"]["Q2", "reference", 2]
        with self.assertRaises(ERR):
            rc.screen({"p": d})
        with self.assertRaises(ERR):
            rc.sensitivity({"p": case()}, {"other"}, set())
        with self.assertRaises(ERR):
            rc.sensitivity({"p": case()}, [], set())
        with self.assertRaises(ERR):
            rc.screen({"p": case()}, True)


if __name__ == "__main__":
    unittest.main()
