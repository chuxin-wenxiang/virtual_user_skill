from argparse import Namespace
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import evidence_use as eu
from evidence_use import cd, et, vw, au, digest

PROFILES = et.ROOT/"skills/authentic-user-v2027/examples/profiles"


class EvidenceUseTests(unittest.TestCase):
    def setUp(self):
        self.spec = et.sample_spec()
        self.key, self.prompts = et.build(self.spec, PROFILES, "c" * 64, True)
        self.raw = et.demo_responses(self.key)
        self.saved = et.seal(self.key, self.raw)
        self.outcomes = et.outcomes(self.key, self.spec, PROFILES, self.raw, self.saved)
        self.args = self.key, self.raw, self.saved, self.outcomes, self.prompts
        self.data = cd.dataset(*self.args)
        self.v = next(iter(self.data.values()))

    def test_rejection_is_final_and_unknown_not_a_miss_on_source(self):
        prior = deepcopy(self.args)
        with patch("socket.socket", side_effect=AssertionError("offline")):
            result = eu.analyze(*self.args, self.spec["seed"])
        self.assertEqual(prior, self.args)
        self.assertEqual(result["answers_changed"], 0)
        self.assertFalse(result["human_scores"])
        self.assertNotIn("matched_Q3", result)
        self.assertNotIn("demo-rich", json.dumps(result))
        for methods in result["references"].values():
            for arm in methods.values():
                self.assertEqual(sum(arm[k] for k in ("answered", "invalid", "missing", "abstained")), 3)
                self.assertLessEqual(arm["has_quote"], arm["answered"])
        self.raw["responses"].pop()
        with self.assertRaises(au.InputError):
            eu.analyze(*self.args, self.spec["seed"])

    def test_grade_markers_and_blank_reasons_are_not_recovered(self):
        rows = {r["slot"]: r for r in self.key["rows"]}
        for row in self.raw["responses"]:
            pos = rows[row["slot"]]
            if pos["question"] == "Q3":
                row["answer"] = dict(direction="unknown", reason=["9分", "", "promoter"][pos["repeat"]-1],
                                     refs=["T001"])
        saved = et.seal(self.key, self.raw)
        diagnostics = eu.reason_format(self.key, self.raw, saved)
        self.assertEqual(diagnostics, {"invalid": 8, "nonempty_reason": 5, "grade_word_in_reason": 5})
        self.assertEqual(sum(v == "invalid" for v in saved["states"].values()), 8)
        self.assertEqual(sum(v == "missing" for v in saved["states"].values()), 2)
        self.assertNotIn("promoter", json.dumps(diagnostics))

    def test_feedback_time_is_not_a_quote_and_deviation_needs_both(self):
        v, ans = self.v, self.v["answers"]
        history = v["history"]
        last = history["surveys"][-1]
        quote = history["feedback"][-1]
        quote["date"] = last["date"]
        new = next(d for d in et.CHOICES if d != v["latest"])
        for arm in ("time", "text"):
            for i in cd.REPEATS:
                ans["Q2", arm, i] = dict(state="answered", refs=[last["ref"], quote["ref"]], direction=new)
        stats = eu.references(self.data)["Q2"]
        self.assertEqual(stats["text"]["latest_and_recent"], 3)
        self.assertEqual(stats["time"]["has_quote"], 0)
        self.assertEqual(stats["time"]["different_without_both"], 3)
        self.assertEqual(stats["text"]["different_with_both"], 3)
        quote["date"] = "2019-01-01T00:00:00+08:00"
        self.assertEqual(eu.references(self.data)["Q2"]["text"]["latest_and_recent"], 0)
        ans["Q2", "time", 1]["refs"] = ["V999"]
        with self.assertRaises(au.InputError):
            eu.references(self.data)

    def test_overlap_difference_keeps_all_planned_misses(self):
        v = self.v
        success = dict(state="answered", direction=v["truth"])
        wrong = dict(state="answered", direction=next(d for d in et.CHOICES if d != v["truth"]))
        missing = dict(state="abstained", direction=None)
        for i, (x, y) in enumerate(((success, missing), (wrong, success), (wrong, wrong)), 1):
            v["answers"]["Q2", "text", i] = x
            v["answers"]["Q2", "time", i] = y
        change = eu.paired_change(self.data)["text-minus-time"]
        self.assertEqual(change["all"], {"gain": 1, "loss": 1, "both_miss": 1})
        self.assertEqual(change["both_answered"], {"loss": 1, "both_miss": 1})
        self.assertEqual((change["overlap_count"], change["difference"]), (2, 0))

    def test_only_actual_quote_used(self):
        ans = self.v["answers"]
        quote = self.v["history"]["feedback"][-1]
        for i in cd.REPEATS:
            ans["Q3", "text", i] = dict(state="answered", reason="演示", refs=["T001"])
        ans["Q3", "text", 1]["refs"].append(quote["ref"])
        s = next(iter(eu.citation_streams(self.data).values()))
        self.assertEqual(s["streams"]["cited"], [[cd.clean(quote["text"])], [], []])
        ans["Q3", "text", 1]["state"] = "invalid"
        with self.assertRaises(au.InputError):
            eu.citation_streams(self.data)

    def test_same_positions_missing_tie_and_direction(self):
        a, b, t = (1,0), (0,1), (.5,.5)
        v = {"a": {"target": a, "streams": {"cited": [a,b,t], "text": [b,a,b]}},
             "b": {"target": b, "streams": {"cited": [b,None,b], "text": [b,a,None]}}}
        pairs = [("a","b")]
        r = eu.direct(v, pairs)
        n = r["positions"]
        self.assertEqual((r["observed_people"], r["observed_pairs"]), (2,1))
        self.assertEqual((n["planned"], n["observed"], n["unavailable"]), (6,4,2))
        self.assertEqual((n["cited_only_win"], n["reason_only_win"], n["ties_involved"], n["both_win"]),
                         (1,1,1,1))
        self.assertEqual(r["matched_difference_pp_all_planned"], 8.3333)
        self.assertIsNone(r["descriptive_ci95_pp"])
        self.assertEqual(r, eu.direct(v, [("b","a")]))
        self.assertIsNone(eu.direct(v, [])["matched_difference_pp_all_planned"])
        for bad in ([("a","b"), ("b","a")], [("a","a")], [("a","c")]):
            with self.assertRaises(au.InputError):
                eu.direct(v, bad)

    def test_zero_observations_counted_as_missing(self):
        empty = {"target": (1,0), "streams": {"cited": [None]*3, "text": [None]*3}}
        r = eu.direct({"a":empty, "b":empty}, [("a","b")])
        self.assertEqual(r["positions"].get("observed", 0), 0)
        self.assertEqual(r["positions"]["unavailable"], 6)
        self.assertEqual(r["observed_people"], 0)
        self.assertIsNone(r["matched_difference_pp_all_planned"])
        self.assertIsNone(r["descriptive_ci95_pp"])

    def test_incomplete_source_stage_blocks_targets(self):
        with TemporaryDirectory() as name:
            root = Path(name)
            study = root/"study"
            et.publish_inputs(study,(self.key,self.prompts))
            for path, value in ((root/"spec",self.spec), (root/"raw",self.raw),
                                (study/"answers-seal.private.json",self.saved)):
                vw.save(path, value)
            args = Namespace(dir=study, profiles_dir=PROFILES, spec=root/"spec", responses=root/"raw",
                             manifest_sha256=digest(self.key), seal_sha256=digest(self.saved), encoder=None,
                             encoder_sha256=None, model_phases_ended=False)
            with patch.object(et, "outcomes", side_effect=AssertionError("too early")):
                with self.assertRaises(au.InputError):
                    eu.run(args)
                args.model_phases_ended = True
                with patch.object(et, "verify", return_value=self.key):
                    with self.assertRaises(au.InputError):
                        eu.run(args)


if __name__ == "__main__":
    unittest.main()
