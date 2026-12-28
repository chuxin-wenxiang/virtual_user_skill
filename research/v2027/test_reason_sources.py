"""Post-seal, paired source vs later matching, entirely synthetic."""
from copy import deepcopy
import json
import unittest

import reason_sources as rs
from test_memory_retention import fixture, encode
from test_memory_recheck import blank, case
from test_memory_trial import ERR


def run_arm(data, fn=encode, arm="behavior"):
    return rs.analyze(data, set(data), fn)["arms"][arm]


class ReasonSourcesTest(unittest.TestCase):
    def test_same_quote_but_future_feedback_reversed(self):
        data = fixture()
        left, right = data.values()
        left["later"], right["later"] = right["later"], left["later"]
        before = deepcopy(data)
        r = rs.analyze(data, set(data), encode)
        self.assertEqual(data, before)
        self.assertEqual((r["eligible"], r["matched"], r["planned_pair_rounds"]), (2, 2, 3))
        arm = r["arms"]["behavior"]
        self.assertEqual(arm["full"], arm["single_same_period"])
        self.assertEqual(arm["leave_one_out"], {})
        full = arm["full"]
        self.assertEqual(full["score"], dict(reason_to_quote=1, quote_to_later=0, reason_to_later=0))
        self.assertEqual(full["directed"], 6)
        self.assertEqual(full["both_strict"]["reason_to_quote"], 3)
        text = json.dumps(r, ensure_ascii=False)
        for secret in ("left-id", "right-id", "接车", "晚餐", "V002"):
            self.assertNotIn(secret, text)

    def test_reason_and_quote_can_match_while_reason_and_later_do_not(self):
        data = fixture()
        # Nearer to the other future wording even though close to one's own quote.
        data["left-id"]["answers"]["Q3", "behavior", 1]["reason"] = "解释甲"
        angles = {"接车晚点": 20, "晚餐排队": 100, "接车又晚点": 0,
                  "晚餐又排队": 60, "解释甲": 41}
        from math import radians, cos, sin
        def fn(texts):
            return {s: (cos(radians(angles[s])), sin(radians(angles[s]))) for s in texts}
        full = run_arm(data, fn)["full"]
        self.assertEqual((full["first_two_strict"], full["third_losses"], full["third_wins"]), (6, 1, 5))
        self.assertEqual(full["third_ties"], 0)
        self.assertEqual(full["strict"]["reason_to_later"], 5)
        self.assertEqual(full["both_strict"]["reason_to_later"], 2)

    def test_exclude_both_directions_for_missing_answer_or_uncited_wording(self):
        data = fixture()
        data["left-id"]["answers"]["Q3", "behavior", 1] = blank("missing")
        data["right-id"]["answers"]["Q3", "behavior", 2]["refs"] = ["S001"]
        result = rs.analyze(data, set(data), encode)
        arm = result["arms"]["behavior"]
        self.assertEqual(arm["skipped_pair_rounds"], 2)
        self.assertEqual((arm["full"]["paired_rounds"], arm["full"]["directed"]), (1, 2))
        self.assertEqual(result["contrasts"]["behavior-minus-memory"]["words"]["paired_rounds"], 1)

    def test_either_person_changing_fields_breaks_the_fixed_pair(self):
        data = fixture()
        left = data["left-id"]["answers"]
        right = data["right-id"]["answers"]
        left["Q3", "behavior", 1]["refs"] = ["V002", "S001"]
        right["Q3", "behavior", 2]["refs"] = ["V001"]
        left["Q3", "behavior", 3]["refs"] = ["V002", "V001"]
        result = rs.analyze(data, set(data), encode)
        arm = result["arms"]["behavior"]
        self.assertEqual(arm["full"]["paired_rounds"], 3)
        self.assertEqual(arm["single_same_period"]["paired_rounds"], 1)
        diff = result["contrasts"]["behavior-minus-memory"]
        self.assertEqual(diff["available"]["paired_rounds"], 3)
        self.assertEqual(diff["words"]["paired_rounds"], 1)
        self.assertEqual(diff["refs"]["paired_rounds"], 0)
        self.assertIsNone(diff["refs"]["delta"]["reason_to_quote"])
        self.assertEqual(diff["words"]["delta"]["quote_to_later"], 0)

    def test_ties_are_half_and_not_strict(self):
        full = run_arm(fixture(), lambda texts: {s: (1, 1) for s in texts})["full"]
        self.assertEqual(set(full["score"].values()), {0.5})
        self.assertEqual(set(full["strict"].values()), {0})
        self.assertEqual(set(full["both_strict"].values()), {0})
        self.assertEqual(full["first_two_strict"], 0)

    def test_mixed_source_loses_whole_pair_if_one_embedding_is_missing(self):
        data = fixture()
        data["left-id"]["answers"]["Q3", "behavior", 1]["refs"] = ["V001", "V002"]
        arm = run_arm(data, lambda texts: {**encode(texts), "加床另收费": (0, 0)})
        self.assertEqual(arm["skipped_pair_rounds"], 1)
        empty = run_arm(data, lambda texts: {s: (0, 0) for s in texts})
        self.assertEqual(empty["skipped_pair_rounds"], 3)
        self.assertIsNone(empty["full"]["score"]["reason_to_quote"])

    def test_earlier_and_later_roles_must_be_shared_for_single_period(self):
        data = fixture()
        for person in data.values():
            person["answers"]["Q3", "behavior", 1]["refs"] = ["V001"]
        data["left-id"]["answers"]["Q3", "behavior", 3]["refs"] = ["V001"]
        subset = run_arm(data)["single_same_period"]
        self.assertEqual(subset["paired_rounds"], 2)

    def test_weight_by_person_and_delete_in_both_roles(self):
        data = fixture()
        third = case(recent="别的条件", later="别的条件")
        third["history"]["industry"] = "domestic_hotel"
        data["third"] = third
        data["left-id"]["history"]["tag_times"].append(dict(ref="T002", tag="时效"))
        third["history"]["tag_times"] = [dict(ref="T001", tag="时效")]
        for i in rs.REPEATS:
            third["answers"]["Q3", "behavior", i]["reason"] = "接车"
        arm = run_arm(data)
        self.assertEqual(arm["full"]["people"], 3)
        self.assertEqual(arm["full"]["directed"], 12)
        self.assertEqual(arm["full"]["strict"]["reason_to_quote"], 9)
        self.assertAlmostEqual(arm["full"]["score"]["reason_to_quote"], 2/3)
        self.assertEqual(arm["leave_one_out"]["reason_to_quote"], [0.5, 1])

    def test_wrong_panel_or_vector_rejected(self):
        data = fixture()
        with self.assertRaises(ERR):
            rs.analyze(data, {"someone"}, encode)
        for result in ({}, None):
            with self.assertRaises(ERR):
                run_arm(data, lambda _: result)
        with self.assertRaises(ERR):
            run_arm(data, lambda texts: {s: (1,) if "晚餐" in s else (1, 1) for s in texts})
        data["left-id"]["answers"]["Q3", "memory", 1]["refs"] = ["V999"]
        with self.assertRaises(ERR):
            run_arm(data)

    def test_no_peer_no_encoding(self):
        data = fixture()
        data["left-id"]["history"]["industry"] = "rental"
        r = rs.analyze(data, set(data), lambda _: self.fail("Must not encode"))
        self.assertEqual((r["matched"], r["planned_pair_rounds"], r["arms"]), (0, 0, {}))


if __name__ == "__main__":
    unittest.main()
