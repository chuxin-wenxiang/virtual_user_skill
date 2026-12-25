"""Source-review decisions on synthetic clauses; no model or effectiveness claim."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import decision_protocol as protocol
import decision_review as review
import source_registry as sources


def history():
    return [
        {"id": "E001", "kind": "survey", "industry": "rental", "date": "2025-01-01", "score": 9, "tags": ["办理"]},
        {"id": "E002", "kind": "verbatim", "industry": "rental", "date": "2025-01-02", "score": 9, "text": "合成资料：办理顺利。"},
        {"id": "E003", "kind": "survey", "industry": "rental", "date": "2025-05-01", "score": 9, "tags": ["办理"]},
        {"id": "E004", "kind": "verbatim", "industry": "rental", "date": "2025-05-02", "score": 9, "text": "合成资料：办理方便。"},
        {"id": "E005", "kind": "survey", "industry": "rental", "date": "2025-09-01", "score": 10, "tags": ["办理"]},
        {"id": "E006", "kind": "verbatim", "industry": "rental", "date": "2025-09-02", "score": 10, "text": "合成资料：本次办理顺利。"},
    ]


def field(evidence, evidence_id, name):
    return next(ref for ref, value in sources.lookup(evidence).items()
                if value.get("evidence_id") == evidence_id and value.get("field") == name)


def candidate(evidence):
    wire = protocol.empty()
    wire["hypotheses"] = [{
        "text": "本次办理顺利，可能关注办理效率。",
        "source_refs": [field(evidence, "E006", "text")],
        "confidence": "low",
    }]
    wire["prediction"] = {
        "direction": "promoter",
        "reason": "所选最近同业调查评分为10分。",
        "source_refs": [field(evidence, "E005", "score")],
        "confidence": "low",
    }
    return wire


def assessment(evidence, wire):
    task = review.task(evidence, wire, "individual_memory", "rental")
    items = []
    for atom in task["atom_bindings"]:
        checks = []
        for clause in atom["clauses"]:
            index = clause["clause_index"]
            if atom["kind"] == "source_summary":
                role = "historical_claim"
            elif atom["kind"] == "attitude_estimate":
                role = "future_consequence" if index == 0 else "historical_claim"
            elif atom["kind"] == "topic_hypothesis":
                role = "historical_claim" if index == 0 else "topic_hypothesis"
            else:
                role = "future_condition" if index == 0 else "future_consequence"
            checks.append({
                "clause_index": index, "role": role,
                "premise": "grounded", "scope": "within_source",
                "inference": "faithful_summary" if role == "historical_claim" else "bounded_hypothesis",
                "source_refs": atom["selected_refs"], "issue": "none",
                "problem_span": "", "reason": "Synthetic source-bound contract fixture.",
            })
        items.append({"atom_index": atom["atom_index"], "clauses": checks})
    return {"review_version": 4, "evidence_sha256": task["evidence_sha256"],
            "wire_sha256": task["wire_sha256"], "items": items}


def mark_overclaim(evidence, wire, assessment_record, atom_index, clause_index):
    atom = review.task(evidence, wire, "individual_memory", "rental")["atom_bindings"][atom_index]
    assessment_record["items"][atom_index]["clauses"][clause_index].update(
        inference="overclaim", issue="unsupported_detail",
        problem_span=atom["clauses"][clause_index]["text"],
        reason="Synthetic explicit semantic rejection, with a valid problem span.",
    )


class DecisionReviewContractTests(unittest.TestCase):
    def setUp(self):
        self.evidence = history()
        self.wire = candidate(self.evidence)

    def derive(self, assessment_record):
        errors, policies, decisions = [], [], []
        original = copy.deepcopy(self.wire)
        final = review.apply(self.evidence, self.wire, assessment_record,
                             errors, policies, "individual_memory", "rental", decisions)
        self.assertEqual(self.wire, original)
        by_path = {tuple(item["component_path"]): item for item in decisions}
        self.assertEqual(set(by_path), {tuple(atom["component_path"]) for atom in
                         review.task(self.evidence, self.wire, "individual_memory", "rental")["atom_bindings"]})
        return final, errors, policies, by_path

    def test_local_scope_checks_route_only_the_affected_component_back_to_review(self):
        e, wire = self.evidence, self.wire
        last, prev = (field(e, k, "score") for k in ("E005", "E003"))
        for reason, refs, gap in (
                ("最近两次均为10分。", [last], "missing_latest_scores"),
                ("最近两次的记录里都是低分。", [last], "missing_latest_scores"),
                ("最近两次的退改记录和低分。", [last], "missing_latest_scores"),
                ("三次同业调查均为10分。", [last, prev], "too_few_score_times"),
                ("最近两次均为10分。", [last, prev], "stated_score_differs"),
                (f"最近一次调查评分为10分。另有{prev}。", [last], "uncited_locator"),
                ("最近一次调查评分为10分。", [last], None)):
            with self.subTest(reason=reason):
                wire["prediction"].update(reason=reason, source_refs=refs)
                original = copy.deepcopy(wire)
                record = assessment(e, wire)
                old, _ = review.assess(e, wire, record, "individual_memory", "rental")
                self.assertEqual(old["prediction"], original["prediction"])
                answer, audit = review.assess(e, wire, record, "individual_memory", "rental", survey_scope=True)
                self.assertEqual(wire, original)
                self.assertEqual(answer["hypotheses"], wire["hypotheses"])
                self.assertFalse(audit["policy_withdrawals"])
                if gap:
                    self.assertIsNone(answer["prediction"])
                    self.assertEqual(audit["review_contract_errors"][0]["status"], "review_pending")
                    self.assertIn(gap, audit["review_contract_errors"][0]["error"])
                else:
                    self.assertTrue(audit["all_reviews_valid"])
                    self.assertEqual(answer["prediction"], wire["prediction"])

    def test_scope_skips_nonclaims_and_requires_complete_tied_surveys(self):
        clock = [({"F001"}, {8}), ({"F002", "F003"}, {0})]
        self.assertEqual(review.survey_gaps("最近一次调查为0分", ["F002"], clock),
                         {"missing_latest_scores"})
        self.assertFalse(review.survey_gaps("最近一次调查为0分", ["F002","F003"], clock))
        self.assertEqual(review.survey_gaps("最近一次调查为8分", ["F002","F003"], clock),
                         {"stated_score_differs"})
        for phrase in ("如果最近两次均为0分", "假如最近两次调查给1分", "“最近两次均为0分”",
                       "上次朋友给了低分", "最近两次同事给了高分", "近两次租车的费率", "上次退款为0元", "最近两次调查？", "航班F123", "车次T001",
                       "上次调查提到办理慢", "不能说最近两次均为0分", "三次调查都提到隔音", "最近两次调查都提到隔音",
                       "第六次调查为10分", "反馈所附的两次评分均为0分"):
            self.assertFalse(review.survey_gaps(phrase, [], clock), phrase)
        clock[1][1].add(2)
        self.assertIn("incomplete_score_time", review.survey_gaps("最近一次评分", ["F002","F003"], clock))

    def test_prediction_overclaim_is_semantic_withdrawal_not_pending(self):
        record = assessment(self.evidence, self.wire)
        mark_overclaim(self.evidence, self.wire, record, 1, 0)
        final, errors, policies, decisions = self.derive(record)
        self.assertIsNone(final["prediction"])
        self.assertEqual(final["hypotheses"], self.wire["hypotheses"])
        self.assertEqual(errors, [])
        self.assertEqual(policies, [])
        self.assertEqual(decisions[("prediction",)]["status"], "semantic_withdrawal")
        self.assertEqual(decisions[("prediction",)]["atom_index"], 1)

    def test_historical_role_cannot_use_bounded_hypothesis_to_pass(self):
        record = assessment(self.evidence, self.wire)
        record["items"][0]["clauses"][0]["inference"] = "bounded_hypothesis"
        final, errors, policies, decisions = self.derive(record)
        self.assertEqual(final["hypotheses"], [])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["component_path"], ["hypotheses", 0])
        self.assertEqual(errors[0]["status"], "review_pending")
        self.assertEqual(policies, [])
        self.assertEqual(decisions[("hypotheses", 0)]["status"], "review_pending")
        self.assertEqual(decisions[("prediction",)]["status"], "kept")

    def test_legitimate_historical_clauses_inside_hypothesis_and_reason_survive(self):
        final, errors, policies, decisions = self.derive(assessment(self.evidence, self.wire))
        self.assertEqual(final, self.wire)
        self.assertEqual(errors, [])
        self.assertEqual(policies, [])
        self.assertTrue(all(item["status"] == "kept" for item in decisions.values()))

    def test_explicit_historical_overclaim_is_rejected_without_pending(self):
        record = assessment(self.evidence, self.wire)
        mark_overclaim(self.evidence, self.wire, record, 0, 0)
        final, errors, _, decisions = self.derive(record)
        self.assertEqual(final["hypotheses"], [])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(errors, [])
        self.assertEqual(decisions[("hypotheses", 0)]["status"], "semantic_withdrawal")

    def test_future_clause_cannot_be_accepted_as_faithful_history(self):
        record = assessment(self.evidence, self.wire)
        record["items"][0]["clauses"][1]["inference"] = "faithful_summary"
        final, errors, _, decisions = self.derive(record)
        self.assertEqual(final["hypotheses"], [])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(decisions[("hypotheses", 0)]["status"], "review_pending")

    def test_faithful_historical_summary_remains_deliverable(self):
        self.wire["summaries"] = [{"text": "所选原话记载本次办理顺利。",
                                   "source_refs": [field(self.evidence, "E006", "text")],
                                   "confidence": "low"}]
        final, errors, policies, decisions = self.derive(assessment(self.evidence, self.wire))
        self.assertEqual(final["summaries"], self.wire["summaries"])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(errors, [])
        self.assertEqual(policies, [])
        self.assertEqual(decisions[("summaries", 0)]["status"], "kept")

    def test_future_role_in_source_summary_is_isolated_not_relabelled(self):
        self.wire["summaries"] = [{"text": "如果此次办理顺利，可能给出推荐评价。",
                                   "source_refs": [field(self.evidence, "E006", "text")],
                                   "confidence": "low"}]
        record = assessment(self.evidence, self.wire)
        for clause in record["items"][0]["clauses"]:
            clause.update(role="future_condition" if clause["clause_index"] == 0 else "future_consequence",
                          inference="bounded_hypothesis")
        final, errors, _, decisions = self.derive(record)
        self.assertEqual(final["summaries"], [])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["component_path"], ["summaries", 0])
        self.assertEqual(decisions[("summaries", 0)]["status"], "review_pending")

    def test_legacy_apply_return_and_optional_audit_are_compatible(self):
        record = assessment(self.evidence, self.wire)
        final = review.apply(self.evidence, self.wire, record,
                             level="individual_memory", industry="rental")
        self.assertEqual(final, self.wire)
        self.assertNotIn("component_decisions", final)

    def test_boundary_policy_and_semantic_rejection_are_counted_without_double_counting(self):
        self.wire["hypotheses"] = [
            {"text": "本次已经获得赔付，所选资料未提到投诉。",
             "source_refs": [field(self.evidence, "E006", "text")], "confidence": "low"},
            {"text": "可能关注实际赔付。",
             "source_refs": [field(self.evidence, "E006", "text")], "confidence": "low"},
        ]
        record = assessment(self.evidence, self.wire)
        mark_overclaim(self.evidence, self.wire, record, 0, 0)
        record["items"][0]["clauses"][1].update(role="evidence_boundary", inference="faithful_summary")
        record["items"][1]["clauses"][0]["role"] = "topic_hypothesis"
        mark_overclaim(self.evidence, self.wire, record, 1, 0)
        final, errors, policies, decisions = self.derive(record)
        self.assertEqual(final["hypotheses"], [])
        self.assertEqual(final["prediction"], self.wire["prediction"])
        self.assertEqual(errors, [])
        self.assertEqual(len(policies), 1)
        self.assertEqual(decisions[("hypotheses", 0)]["status"], "boundary_policy_withdrawal")
        self.assertIs(decisions[("hypotheses", 0)]["semantic_supported"], False)
        self.assertEqual(decisions[("hypotheses", 0)]["boundary_clause_indices"], [1])
        self.assertEqual(review.decision_counts(list(decisions.values())), {
            "components": 3, "kept": 1, "semantic_withdrawal": 1,
            "boundary_policy_withdrawal": 1, "review_pending": 0,
            "policy_with_semantic_rejection": 1,
        })

    def test_supported_boundary_is_policy_withdrawal_without_semantic_rejection(self):
        self.wire["hypotheses"][0]["text"] = "本次办理顺利，所选资料未提到投诉。"
        record = assessment(self.evidence, self.wire)
        record["items"][0]["clauses"][1].update(role="evidence_boundary", inference="faithful_summary")
        final, errors, policies, decisions = self.derive(record)
        self.assertEqual(final["hypotheses"], [])
        self.assertEqual(errors, [])
        self.assertEqual(len(policies), 1)
        self.assertIs(decisions[("hypotheses", 0)]["semantic_supported"], True)
        counts = review.decision_counts(list(decisions.values()))
        self.assertEqual(counts["boundary_policy_withdrawal"], 1)
        self.assertEqual(counts["semantic_withdrawal"], 0)
        self.assertEqual(counts["policy_with_semantic_rejection"], 0)

    def test_reversed_review_items_keep_original_indices_and_component_paths(self):
        self.wire["hypotheses"].append({
            "text": "办理方便，可能关注办理规则。",
            "source_refs": [field(self.evidence, "E004", "text")], "confidence": "low",
        })
        record = assessment(self.evidence, self.wire)
        mark_overclaim(self.evidence, self.wire, record, 0, 0)
        expected_decisions, reversed_decisions = [], []
        expected = review.apply(self.evidence, self.wire, record, [], [],
                                "individual_memory", "rental", expected_decisions)
        record["items"].reverse()
        actual = review.apply(self.evidence, self.wire, record, [], [],
                              "individual_memory", "rental", reversed_decisions)
        self.assertEqual(actual, expected)
        self.assertEqual(actual["hypotheses"], self.wire["hypotheses"][1:])
        self.assertEqual(reversed_decisions, expected_decisions)
        self.assertEqual([(item["atom_index"], item["component_path"], item["status"])
                          for item in reversed_decisions], [
            (0, ["hypotheses", 0], "semantic_withdrawal"),
            (1, ["hypotheses", 1], "kept"),
            (2, ["prediction"], "kept"),
        ])

    def test_global_hash_failure_does_not_emit_local_decisions(self):
        for name in ("wire_sha256", "evidence_sha256"):
            with self.subTest(hash_field=name):
                record = assessment(self.evidence, self.wire)
                record[name] = "another-candidate"
                errors, policies, decisions = [], [], []
                with self.assertRaisesRegex(protocol.ProtocolError, "another decision candidate or source"):
                    review.apply(self.evidence, self.wire, record, errors, policies,
                                 "individual_memory", "rental", decisions)
                self.assertEqual(errors, [])
                self.assertEqual(policies, [])
                self.assertEqual(decisions, [])


if __name__ == "__main__":
    unittest.main()
