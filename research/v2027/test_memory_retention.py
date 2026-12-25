"""Synthetic post-seal controls for same-response comparisons."""
import json
from copy import deepcopy
import unittest

import memory_retention as mt
from test_memory_recheck import case, blank
from test_memory_trial import ERR


def fixture():
    data = {"left-id": case(recent="接车晚点", later="接车又晚点"),
            "right-id": case(recent="晚餐排队", later="晚餐又排队")}
    for d in data.values():
        d["history"]["industry"] = "domestic_hotel"
    return data


def encode(strings):
    return {s: (1, 0) if "接车" in s else (0, 1) if "晚餐" in s else (1, 1)
            for s in strings}


def compare(data, fn=encode):
    return mt.compare(data, set(data), fn)["arms"]["behavior"]


class Retention(unittest.TestCase):
    def test_reverse_explanation_without_reselecting_the_quotes(self):
        data = fixture()
        for p, q in [("left-id", "right-id"), ("right-id", "left-id")]:
            for i in mt.REPEATS:
                data[p]["answers"]["Q3", "behavior", i]["reason"] = data[q]["history"]["feedback"][1]["text"]
        original = deepcopy(data)
        answer = compare(data)
        self.assertEqual(answer["both"], dict(people=2, positions=6, comparisons=6, skipped=0,
                                               source=1, explanation=0, difference=-1,
                                               improved=0, tied=0, lower=2))
        self.assertEqual(answer["exchange"]["source"]["wins"], 3)
        self.assertEqual(answer["exchange"]["explanation"]["wins"], 0)
        self.assertEqual(data, original)
        dump = json.dumps(answer, ensure_ascii=False)
        for x in ("left-id", "right-id", "接车", "晚餐"):
            self.assertNotIn(x, dump)

    def test_one_generic_response_can_win_the_exchange_without_two_winners(self):
        data = fixture()
        for i in mt.REPEATS:
            data["left-id"]["answers"]["Q3", "behavior", i]["reason"] = "一般情况"
        res = compare(data)
        self.assertEqual(res["both"]["explanation"], 0.75)
        self.assertEqual(res["exchange"]["explanation"],
                         dict(wins=3, ties=0, both_strict=0, score=1))
        self.assertEqual(res["exchange"]["source"]["both_strict"], 3)
        tied = compare(data, lambda s: {x:(1, 0) for x in s})
        self.assertEqual(tied["exchange"]["explanation"]["ties"], 3)
        self.assertEqual(tied["both"]["source"], 0.5)

    def test_no_cited_words_and_missing_removed_from_both_sides(self):
        data = fixture()
        items = data["left-id"]["answers"]
        items["Q3", "behavior", 1] = blank("missing")
        items["Q3", "behavior", 2].update(refs=["S002", "T001"])
        res = compare(data)
        self.assertEqual(res["both"]["positions"], 4)
        self.assertEqual(res["both"]["comparisons"], 4)
        self.assertEqual(res["exchange"]["planned"], 3)
        self.assertEqual(res["exchange"]["skipped"], 2)
        self.assertEqual(res["exchange"]["observed"], 1)
        self.assertEqual(res["both"]["difference"], 0)

    def test_only_cited_material_leaves_the_view_and_hiding_target_does_not_change_it(self):
        data = fixture()
        a, strings = mt._material(data)
        self.assertEqual(strings, {"接车晚点", "晚餐排队"})
        data["left-id"]["later"] = "完全不同的后续说法"
        self.assertEqual(mt._material(data), (a, strings))
        def check(s):
            self.assertEqual(set(s), strings | {"完全不同的后续说法", "晚餐又排队"})
            return encode(s)
        compare(data, check)

    def test_multiple_citations_are_normalized_before_pooling(self):
        data = fixture()
        d = data["left-id"]
        d["history"]["feedback"][0]["text"] = "晚餐先到"
        d["answers"]["Q3", "behavior", 1].update(refs=["V002", "S002", "V001"])
        def scaled(s):
            return {x: (0, 100) if x == "晚餐先到" else y for x, y in encode(s).items()}
        out = compare(data, scaled)
        self.assertEqual(out["both"]["positions"], 6)
        self.assertAlmostEqual(out["both"]["source"], 5.5/6)
        self.assertEqual(out["one"]["positions"], 5)
        self.assertEqual(out["one_no_longer"]["positions"], 5)
        self.assertEqual(out["middle"]["positions"], 5)

    def test_fixed_windows_and_length_subset(self):
        data = fixture()
        data["left-id"]["answers"]["Q3", "behavior", 1]["reason"] = "很慢"
        rows, _ = mt._material(data)
        row = rows["left-id", "behavior", 1]
        self.assertNotIn("one_no_longer", row)
        self.assertEqual(row["start"], (["接车"], ["很慢"]))
        self.assertEqual(row["middle"], (["车晚"], ["很慢"]))
        self.assertEqual(row["end"], (["晚点"], ["很慢"]))
        self.assertEqual(compare(data)["one_no_longer"]["positions"], 5)
        for n, edge in ((0, "start"), (3, "middle"), (1, "other")):
            with self.assertRaises(ERR):
                mt._crop("很慢", n, edge)

    def test_deletion_removes_both_roles_and_rebuilds_comparisons(self):
        data = fixture()
        self.assertEqual(compare(data)["delete_one"], dict(available=0, low=None, high=None))
        data["third-id"] = deepcopy(data["left-id"])
        data["left-id"]["history"]["tag_times"].append(dict(ref="T002", tag="到店"))
        data["right-id"]["history"]["tag_times"][0]["tag"] = "到店"
        result = mt.compare(data, set(data), encode)
        self.assertEqual(result["pairs"], 2)
        self.assertEqual(result["matched"], 3)
        arm = result["arms"]["behavior"]
        self.assertEqual(arm["both"]["comparisons"], 12)
        self.assertAlmostEqual(arm["both"]["source"], (0.75+1+0.5)/3)
        self.assertEqual(arm["delete_one"], dict(available=2, low=0, high=0))
        self.assertEqual(arm["exchange"]["observed"], 6)

    def test_zero_vector_missing_preserves_common_denominator(self):
        out = compare(fixture(), lambda s: {x:(0, 0) for x in s})
        self.assertIsNone(out["both"]["source"])
        self.assertIsNone(out["both"]["difference"])
        self.assertEqual(out["both"]["skipped"], 6)
        self.assertEqual(out["exchange"]["observed"], 0)
        self.assertIsNone(out["exchange"]["source"]["score"])

    def test_mismatched_or_invalid_encoder_rejected(self):
        for fn in (lambda s: {}, lambda s: {t:(float("inf"),) for t in s},
                   lambda s: {t: (1,) if t == s[0] else (1, 2) for t in s}):
            with self.assertRaises(ERR):
                compare(fixture(), fn)

    def test_group_matching_never_relaxes_missing_criteria(self):
        for criterion in ("sector", "score", "tags"):
            data = fixture()
            d = data["left-id"]["history"]
            if criterion == "sector":
                d["industry"] = "train"
            if criterion == "score":
                d["surveys"][-1]["scores"] = [9]
            if criterion == "tags":
                d["tag_times"][0]["tag"] = "到店"
            out = mt.compare(data, set(data), lambda s:self.fail("No peers"))
            self.assertEqual((out["eligible"], out["matched"], out["arms"]), (2, 0, {}))

    def test_unknown_subset_and_grid_rejected_before_encoding(self):
        data = fixture()
        for keep in (set(), {"stranger"}, list(data)):
            with self.assertRaises(ERR):
                mt.compare(data, keep, encode)
        data["left-id"]["answers"].pop(("Q2", "memory", 2))
        with self.assertRaises(ERR):
            mt.compare(data, {"right-id"}, encode)
