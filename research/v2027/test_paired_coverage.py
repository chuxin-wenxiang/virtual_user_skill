from copy import deepcopy
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paired_coverage import describe, verified_contributions, et

PROFILES = et.ROOT/"skills/authentic-user-v2027/examples/profiles"
PAIR = "text-minus-time"


class CoverageTests(unittest.TestCase):
    def setUp(self):
        spec = et.sample_spec()
        self.k, self.prompts = et.build(spec, PROFILES, "5"*64, True)
        self.raw = et.demo_responses(self.k)
        self.saved = et.seal(self.k, self.raw)
        self.args = (self.k, self.raw, self.saved)
        self.spec = spec

    def prepare(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        folder = Path(td.name)/"test"
        et.publish_inputs(folder, (self.k,self.prompts))
        t = et.outcomes(self.k, self.spec, PROFILES, self.raw, self.saved)
        src = et.demo_sheets(folder, et.make_deck(folder, *self.args, None, prompts=self.prompts))
        thm = et.demo_sheets(folder, et.make_deck(folder, *self.args, t))
        return folder, t, thm, src

    def test_synthetic_missing_invalid_and_abstentions(self):
        before = deepcopy(self.args)
        with patch("socket.socket", side_effect=AssertionError("offline")):
            out = describe(*self.args)
        self.assertEqual(before, self.args)
        self.assertEqual(out["Q3"][PAIR]["same_round"],
                         dict(both=0,first_only=3,reference_only=0,neither=0))
        self.assertEqual(out["Q3"][PAIR]["people_with_any_answer"]["first_only"], 1)
        self.assertEqual(out["Q3"][PAIR]["possible_difference_pp_from_coverage"], [0,100])
        self.assertEqual(out["Q2"][PAIR]["same_round"]["both"],2)
        self.assertEqual(out["Q2"][PAIR]["people_with_every_round_shared"],0)
        self.assertEqual(out["Q2"]["text-minus-tags"]["same_round"]["first_only"],1)
        self.assertNotIn("P001", json.dumps(out))
        self.assertNotIn("ratings", json.dumps(out))

    def test_exhaustive_shared_round_patterns(self):
        source = self.raw["responses"]
        slots = {r["slot"]:(r["arm"], r["repeat"]) for r in self.k["rows"] if r["question"]=="Q3"}
        for pattern in product((False,True), repeat=6):
            work = deepcopy(source)
            for r in work:
                arm, i = slots.get(r["slot"],(None,0))
                if arm not in ("text","time"):
                    continue
                keep = pattern[i-1+3*(arm=="time")]
                r["answer"] = {"direction":None, "reason":"合成" if keep else "", "refs":["T001"] if keep else []}
            raw = dict(self.raw, responses=work)
            v = describe(self.k,raw,et.seal(self.k,raw))["Q3"][PAIR]
            a = {i for i in range(3) if pattern[i]}
            b = {i for i in range(3) if pattern[3+i]}
            self.assertEqual(v["same_round"],dict(both=len(a & b),first_only=len(a-b),
                                                  reference_only=len(b-a),neither=3-len(a|b)))
            self.assertEqual(v["people_with_any_answer"]["both"], int(bool(a) and bool(b)))
            self.assertEqual(v["people_with_a_shared_round"], int(bool(a & b)))
            self.assertEqual(v["people_with_every_round_shared"], int(len(a & b)==3))
            self.assertEqual(v["max_absolute_shared_round_contribution_pp"],round(100*len(a & b)/3,4))
            self.assertEqual(v["possible_difference_pp_from_coverage"],
                             [round(-100*len(b)/3,4),round(100*len(a)/3,4)])

    def test_non_simultaneous_responses_and_counted_scores(self):
        slots = {r["slot"]:(r["arm"],r["repeat"]) for r in self.k["rows"] if r["question"]=="Q3"}
        for r in self.raw["responses"]:
            a, i = slots.get(r["slot"],(None,0))
            if a in ("time","text"):
                keep = i == (1 if a=="time" else 2)
                r["answer"] = {"direction":None,"reason":"合成" if keep else "","refs":["T001"] if keep else []}
        self.saved = et.seal(self.k,self.raw)
        self.args = (self.k,self.raw,self.saved)
        f,t,themes,sources = self.prepare()
        for s in sources:
            for j in s["ratings"].values():
                j["score"] = 2
        for s in themes:
            for j in s["ratings"].values():
                j["score"] = 1
        et.report(f,*self.args,t,themes,sources)
        result = verified_contributions(f,*self.args,t,themes,sources)["Q3"][PAIR]
        self.assertEqual(result["difference_pp"],0)
        self.assertEqual(result["by_person_pp"]["both"],0)
        self.assertEqual(result["by_same_round_pp"]["first_only"],16.6667)
        self.assertEqual(result["by_same_round_pp"]["reference_only"],-16.6667)

    def test_incomplete_grid_rejected_even_if_resealed(self):
        k = deepcopy(self.k)
        k["rows"].pop()
        raw = {**self.raw, "manifest_sha256":et.digest(k), "responses":[]}
        with self.assertRaises(et.au.InputError):
            describe(k,raw,et.seal(k,raw))

    def test_changed_seal_or_repeat_rejected(self):
        bad = deepcopy(self.saved)
        bad["states"][next(iter(bad["states"]))] = "tampered"
        with self.assertRaises(et.au.InputError):
            describe(self.k,self.raw,bad)
        for val in (True,0,4):
            k = deepcopy(self.k)
            k["rows"][0]["repeat"] = val
            raw = {**self.raw, "manifest_sha256":et.digest(k), "responses":[]}
            with self.assertRaises(et.au.InputError):
                describe(k,raw,et.seal(k,raw))

    def test_decomposition_requires_complete_original_report(self):
        f,t,themes,sources = self.prepare()
        with self.assertRaises(et.au.InputError):
            verified_contributions(f,*self.args,t,themes,sources)
        et.report(f,*self.args,t,themes,sources)
        path = f/"supported-rated-summary.private.json"
        before = path.read_bytes()
        actual = verified_contributions(f,*self.args,t,themes,sources)
        self.assertEqual(before,path.read_bytes())
        self.assertFalse(actual["independence_verified"])
        self.assertEqual(actual["Q3"][PAIR]["difference_pp"],0)
        with self.assertRaises(et.au.InputError):
            verified_contributions(f,*self.args,t,themes,[])
        sources[1]["reviewer"] = themes[0]["reviewer"]
        with self.assertRaises(et.au.InputError):
            verified_contributions(f,*self.args,t,themes,sources)

    def test_unresolved_vote_and_changed_report(self):
        f,t,themes,sources = self.prepare()
        for s in sources:
            for i in s["ratings"].values():
                i["score"] = 2
        for i in themes[0]["ratings"].values():
            i["score"] = None
        et.report(f,*self.args,t,themes,sources)
        result = verified_contributions(f,*self.args,t,themes,sources)
        self.assertEqual(result["Q3"][PAIR]["difference_pp"],25)
        self.assertEqual(result["Q3"][PAIR]["by_same_round_pp"]["first_only"],25)
        path = f/"supported-rated-summary.private.json"
        summary = et.au.read_object(path)
        summary["Q3"]["fully_supported_paired"][PAIR]["difference_pp"] = 0
        path.write_text(et.au.canonical(summary),encoding="utf-8")
        with self.assertRaises(et.au.InputError):
            verified_contributions(f,*self.args,t,themes,sources)

    def test_people_are_not_repeats(self):
        k = deepcopy(self.k)
        k["controls"]["P002"] = k["controls"]["P001"]
        added = [dict(r,person="P002",slot="x"+r["slot"]) for r in k["rows"]]
        k["rows"].extend(added)
        raw = {**self.raw, "manifest_sha256":et.digest(k)}
        out = describe(k,raw,et.seal(k,raw))
        self.assertEqual(out["people"],2)
        self.assertEqual(out["planned_per_arm_question"],6)
        self.assertEqual(out["Q3"][PAIR]["people_with_any_answer"]["neither"],1)
        self.assertEqual(out["Q3"][PAIR]["same_round"]["neither"],3)
        self.assertEqual(out["Q3"][PAIR]["possible_difference_pp_from_coverage"],[0,50])


if __name__ == "__main__":
    unittest.main()
