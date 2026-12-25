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


class DisjointSensitivity(unittest.TestCase):
    def test_all_graphs_on_five_people_match_exhaustive_edge_search(self):
        from itertools import combinations
        nodes = tuple("abcde")
        edges = list(combinations(nodes, 2))
        for mask in range(1 << len(edges)):
            visible = [edge for j, edge in enumerate(edges) if mask & (1 << j)]
            graph = {p: [] for p in nodes}
            for p, q in visible:
                graph[p].append(q)
                graph[q].append(p)
            expected = []
            for n in (2, 1):
                expected = [t for t in combinations(visible, n)
                            if len({p for edge in t for p in edge}) == 2*n]
                if expected:
                    break
            found = mt._disjoint_sets(graph)
            self.assertEqual(set(found), set(expected))
            self.assertEqual(len(found), len(expected))

    def test_keep_only_maximum_size_not_every_locally_finished_set(self):
        graph = {"a": ["b"], "b": ["a", "c"], "c": ["b", "d"], "d": ["c"]}
        self.assertEqual(mt._disjoint_sets(graph), ((("a", "b"), ("c", "d")),))
        self.assertEqual(mt._disjoint_sets({}), ())

    def test_no_selection_on_missing_or_changed_answers(self):
        data = fixture()
        data["third"] = deepcopy(data["right-id"])
        first = mt.disjoint(data, set(data), encode)
        self.assertEqual((first["sets"], first["matched"], first["pairs_per_set"]), (3, 3, 1))
        self.assertEqual(first["arms"]["behavior"]["tied"], 3)
        for p in ("right-id", "third"):
            data[p]["later"] = "接车条件有变化"
            for i in mt.REPEATS:
                data[p]["answers"]["Q3", "behavior", i] = blank("missing")
        original = deepcopy(data)
        second = mt.disjoint(data, set(data), encode)
        self.assertEqual(data, original)
        self.assertEqual(second["sets"], 3)
        a = second["arms"]["behavior"]
        self.assertEqual((a["scored"], a["missing"], a["tied"]), (2, 1, 2))
        self.assertEqual(a["people_range"], [0, 1])
        self.assertEqual(a["positions_range"], [0, 3])
        for sensitive in ("接车", "晚餐", "left-id", "right-id", "third"):
            self.assertNotIn(sensitive, json.dumps(second, ensure_ascii=False))

    def test_report_negative_and_positive_directions(self):
        data = fixture()
        for p, q in (("left-id", "right-id"), ("right-id", "left-id")):
            for i in mt.REPEATS:
                data[p]["answers"]["Q3", "behavior", i]["reason"] = data[q]["later"]
        a = mt.disjoint(data, set(data), encode)["arms"]["behavior"]
        self.assertEqual((a["median"], a["low"], a["high"], a["lower"]), (-1, -1, -1, 1))
        data["left-id"]["later"], data["right-id"]["later"] = data["right-id"]["later"], data["left-id"]["later"]
        b = mt.disjoint(data, set(data), encode)["arms"]["behavior"]
        self.assertEqual((b["median"], b["higher"]), (1, 1))

    def test_disjoint_pairs_weight_people_even_with_asymmetric_missingness(self):
        data = fixture()
        data["third"] = deepcopy(data["left-id"])
        data["fourth"] = deepcopy(data["right-id"])
        for p in ("third", "fourth"):
            data[p]["history"]["tag_times"][0]["tag"] = "位置"
        for i in mt.REPEATS:
            data["left-id"]["answers"]["Q3", "behavior", i]["reason"] = "晚餐"
            data["right-id"]["answers"]["Q3", "behavior", i] = blank("missing")
        out = mt.disjoint(data, set(data), encode)
        self.assertEqual((out["sets"], out["pairs_per_set"]), (1, 2))
        self.assertAlmostEqual(out["arms"]["behavior"]["median"], -1/3)
        self.assertEqual(out["arms"]["behavior"]["people_range"], [3, 3])
        self.assertAlmostEqual(compare(data)["both"]["difference"], -1/3)

    def test_empty_material_does_not_become_a_tie(self):
        data = fixture()
        out = mt.disjoint(data, set(data), lambda ss: {s: (0, 0) for s in ss})
        a = out["arms"]["behavior"]
        self.assertEqual((a["scored"], a["missing"], a["tied"]), (0, 1, 0))
        self.assertEqual(a["skipped_range"], [6, 6])
        self.assertIsNone(a["median"])
        out = mt.disjoint(data, {"left-id"}, lambda ss: self.fail("No encoding"))
        self.assertEqual((out["sets"], out["pairs_per_set"], out["arms"]), (0, 0, {}))

    def test_reject_overlarge_asymmetric_and_invalid_inputs(self):
        for graph in ({"a": ["b"]}, {"a": ["a"]}, dict.fromkeys(range(17), []),
                      {p: [q for q in range(12) if p != q] for p in range(12)}):
            with self.assertRaises(ERR):
                mt._disjoint_sets(graph)
        with self.assertRaises(ERR):
            mt.disjoint(fixture(), {"stranger"}, encode)
