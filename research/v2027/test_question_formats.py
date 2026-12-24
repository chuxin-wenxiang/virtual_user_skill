"""Only invented histories, with no network or real reviewers."""
from copy import deepcopy
from itertools import product
import json
from unittest.mock import patch
import unittest

import question_formats as qf
from question_formats import et


class FormatTests(unittest.TestCase):
    def setUp(self):
        directory = et.ROOT / "skills/authentic-user-v2027/examples/profiles"
        self.k, self.p = et.build(et.sample_spec(), directory, "b" * 64, True)
        self.rows = self.k["rows"]
        self.manifest = et.digest(self.k)
        self.config, self.expected = qf.freeze(self.k, self.p)

    def test_directions_are_disjoint_and_by_question_only(self):
        with patch("socket.socket", side_effect=AssertionError):
            for q in et.QUESTIONS:
                rules = qf.response_schema(q)
                self.assertFalse(rules["additionalProperties"])
                self.assertCountEqual(rules["properties"], rules["required"])
                for d in (*et.CHOICES, "unknown", None, 0, False, [], "null", "P"):
                    valid = d in (*et.CHOICES, "unknown") if q == "Q2" else d is None
                    item = dict(direction=d, reason="", refs=[])
                    self.assertEqual(qf.shape_ok(q, item), valid)
        for row in self.rows:
            slot = row["slot"]
            given = qf.for_slot(self.config, self.expected, self.manifest, slot, self.p[slot])
            self.assertEqual(given, qf.response_schema(row["question"]))
            given["required"].clear()
            self.assertEqual(self.expected, et.digest(self.config))
        with self.assertRaises(et.au.InputError):
            qf.response_schema("other")

    def test_freeze_includes_all_positions_and_no_history(self):
        self.assertEqual(len(self.config["per_slot"]), 18)
        self.assertEqual(self.config, json.loads(json.dumps(self.config)))
        for text in ("demo-rich", "T001", "domestic_hotel", "tag_times", "buyer_id"):
            self.assertNotIn(text, json.dumps(self.config))
        for k in ("question", "duplicate", "prompt", "incomplete", "extra", "repeat"):
            grid, prompts = deepcopy((self.k, self.p))
            r = grid["rows"][0]
            if k == "question":
                r["question"] = "Q2" if r["question"] == "Q3" else "Q3"
            elif k == "duplicate":
                grid["rows"][-1] = r
            elif k == "prompt":
                prompts[r["slot"]] += "\n"
            elif k == "incomplete":
                grid["rows"].pop()
            elif k == "extra":
                prompts["unknown"] = "different study"
            else:
                r["repeat"] = True
            with self.assertRaises(et.au.InputError):
                qf.freeze(grid, prompts)

    def test_refuse_untrusted_change_before_any_use(self):
        slot = self.rows[0]["slot"]
        prompt = self.p[slot]
        wrong = deepcopy(self.config)
        wrong["formats"]["Q3"]["properties"]["direction"] = {"type": "string"}
        base = [self.config, self.expected, self.manifest, slot, prompt]
        for i, bad in enumerate((wrong, "bad", "bad", "bad", prompt + " ")):
            args = base.copy()
            args[i] = bad
            with self.assertRaises(et.au.InputError):
                qf.for_slot(*args)

    def test_misbound_schema_fails_even_if_manifest_digest_was_copied(self):
        swapped = deepcopy(self.config)
        row = self.rows[0]
        slot = row["slot"]
        other = "Q3" if row["question"] == "Q2" else "Q2"
        swapped["per_slot"][slot][1] = et.digest(qf.response_schema(other))
        with self.assertRaises(et.au.InputError):
            qf.for_slot(swapped, et.digest(swapped), self.manifest, slot, self.p[slot])

    def test_boundary_structures_and_original_rules(self):
        a = dict(direction=None, reason="甲" * 160, refs=["T001", "V073", "S1234", "S100"])
        self.assertTrue(qf.shape_ok("Q3", a))
        for bad in (dict(a, reason="甲" * 161), dict(a, refs=["T001"] * 5), dict(a, refs=["S１２３"]),
                    dict(a, refs="T001"), dict(a, extra=0), {}, None):
            self.assertFalse(qf.shape_ok("Q3", bad))
        row = next(r for r in self.rows if r["question"] == "Q3" and r["arm"] == "tags")
        for bad in (dict(a, refs=["V073"]), dict(a, refs=["T001"] * 2),
                    dict(a, reason="", refs=["T001"]), dict(a, refs=[]), dict(a, refs=["T001\n"])):
            self.assertTrue(qf.shape_ok("Q3", bad))
            with self.assertRaises(et.au.InputError):
                et.valid_answer(row, bad)

    def test_audit_preserves_all_receipts_and_denominators(self):
        raw = et.demo_responses(self.k)
        rows = {r["slot"]: r for r in self.rows}
        changed = [r for r in raw["responses"] if rows[r["slot"]]["question"] == "Q3"
                   and rows[r["slot"]]["arm"] == "text"]
        for r, direction in zip(changed, ["promoter", "unknown", "private-value"], strict=True):
            r["answer"]["direction"] = direction
        saved = et.seal(self.k, raw)
        original = deepcopy((self.k, raw, saved))
        report = qf.format_audit(self.k, raw, saved)
        self.assertEqual(original, (self.k, raw, saved))
        self.assertEqual(report["positions"], 18)
        self.assertEqual(report["answers_changed"], 0)
        self.assertNotIn("private-value", json.dumps(report))
        for q, a in product(et.QUESTIONS, et.ARMS):
            group = report["by_question"][q][a]
            self.assertEqual(sum(group[k] for k in ("answered","invalid","abstained","missing")), 3)
        v = report["by_question"]["Q3"]["text"]
        self.assertEqual((v["invalid"], v["non_null_direction"], v["invalid_outside_new_shape"]), (3, 3, 3))
        self.assertEqual((v["direction_class"], v["direction_unknown"], v["direction_other"]), (1, 1, 1))
        self.assertEqual(v["non_null_with_text_and_refs"], 3)
        self.assertEqual(report["by_question"]["Q3"]["time"]["invalid"], 3)
        self.assertEqual(report["by_question"]["Q3"]["time"]["invalid_outside_new_shape"], 0)
        raw["responses"].pop()
        with self.assertRaises(et.au.InputError):
            qf.format_audit(self.k, raw, saved)

    def test_empty_or_malformed_outputs(self):
        raw = et.demo_responses(self.k)
        raw["responses"][0]["output_tokens"] = 0
        raw["responses"][1]["answer"] = "raw private data"
        result = qf.format_audit(self.k, raw, et.seal(self.k, raw))
        self.assertIn("Empty output", json.dumps(result))
        self.assertIn("Unexpected fields", json.dumps(result))
        self.assertNotIn("private data", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
