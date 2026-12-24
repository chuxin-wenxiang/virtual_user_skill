"""Local response contracts for future evidence-contrast runs.

No network, scoring, repairs or reading of targets. Keep the separate schema
commitment alongside the original manifest before the first authorized call.
Do not retrofit a new contract to an in-progress or completed trial.
"""
from collections import Counter
import re

import evidence_trial as et


VERSION = "evidence-answer-by-question-v1"


def response_schema(question):
    """Keep conditions identical within a question. Never encode a history in the schema."""
    et.require(question in ("Q2", "Q3"), "Unsupported research question")
    direction = ({"type": "string", "enum": [*et.CHOICES, "unknown"]} if question == "Q2"
                 else {"type": "null"})
    return {
        "type": "object",
        "properties": {
            "direction": direction,
            "reason": {"type": "string", "maxLength": 160},
            "refs": {"type": "array", "maxItems": 4,
                     "items": {"type": "string", "pattern": "^[TSV][0-9]{3,}$"}},
        },
        "required": ["direction", "reason", "refs"],
        "additionalProperties": False,
    }


def _verified_spec(key, prompts):
    """Supply from et.verify/read_prompts, or et.build for synthetic checks."""
    et.require(key["protocol"] == et.VERSION and type(key["synthetic"]) is bool,
               "Unexpected study protocol")
    schema = {q: response_schema(q) for q in et.QUESTIONS}
    entries, counts = {}, Counter()
    for row in key["rows"]:
        slot, q, arm = (row[f] for f in ("slot", "question", "arm"))
        et.require(isinstance(slot, str) and slot in prompts and slot not in entries
                   and q in schema and arm in et.ARMS, "Missing or repeated position")
        text = prompts[slot]
        et.require(isinstance(text, str) and text.startswith(et.INSTRUCTIONS + "\n" + q + "　" +
                   et.QUESTIONS[q] + "\n") and et.vw.text_digest(text) == row["prompt_sha256"],
                   "Prompt does not match the requested question")
        cell = (row["person"], q, arm, row["repeat"])
        et.require(row["person"] in key["controls"] and et.integer(row["repeat"], 1, et.REPS)
                   and not counts[cell], "Unknown or repeated grid position")
        counts[cell] += 1
        entries[slot] = [row["prompt_sha256"], et.digest(schema[q])]
    n = len(key["controls"]) * len(schema) * len(et.ARMS) * et.REPS
    et.require(n > 0 and len(entries) == n and entries.keys() == prompts.keys(), "Incomplete position grid")
    return {"version": VERSION, "synthetic": key["synthetic"], "manifest_sha256": et.digest(key),
            "formats": schema, "per_slot": entries}


def freeze(key, prompts):
    """Return an unexported, local file to save with vw.save, and its independent checksum."""
    config = _verified_spec(key, prompts)
    return config, et.digest(config)


def for_slot(config, expected, manifest, slot, prompt):
    """Do not trust a caller-supplied question or derive it from untrusted text."""
    et.require(config["version"] == VERSION and et.digest(config) == expected and
               config["manifest_sha256"] == manifest, "Different study or answer formats")
    et.require(isinstance(slot, str) and slot in config["per_slot"], "Unknown position")
    text_sha, schema_sha = config["per_slot"][slot]
    et.require(isinstance(prompt, str) and et.vw.text_digest(prompt) == text_sha, "Prompt changed after freezing")
    choices = [q for q in et.QUESTIONS if et.digest(response_schema(q)) == schema_sha]
    et.require(len(choices) == 1 and config["formats"][choices[0]] == response_schema(choices[0]),
               "Wrong or ambiguous response format")
    question = choices[0]
    et.require(prompt.startswith(et.INSTRUCTIONS + "\n" + question + "　" + et.QUESTIONS[question] + "\n"),
               "Question and format disagree")
    return response_schema(question)


def shape_ok(question, answer):
    """Only the shape above. et.valid_answer is still required for local acceptance."""
    rule = response_schema(question)["properties"]
    if not isinstance(answer, dict) or answer.keys() != rule.keys():
        return False
    direction = answer["direction"]
    if question == "Q3":
        if direction is not None:
            return False
    elif direction not in rule["direction"]["enum"]:
        return False
    text, refs = answer["reason"], answer["refs"]
    field = rule["refs"]
    return (isinstance(text, str) and len(text) <= rule["reason"]["maxLength"]
            and isinstance(refs, list) and len(refs) <= field["maxItems"]
            and all(isinstance(s, str) and re.search(field["items"]["pattern"], s) for s in refs))


def format_audit(key, raw, saved):
    """Count invalid responses by their first rejection. Preserve the original denominator."""
    et.check_seal(key, raw, saved)
    answer = {v["slot"]: v for v in raw["responses"]}
    groups = {q: {a: Counter() for a in et.ARMS} for q in et.QUESTIONS}
    for row in key["rows"]:
        slot, q = row["slot"], row["question"]
        out = groups[q][row["arm"]]
        state = saved["states"][slot]
        out["planned"] += 1
        out[state] += 1
        if state == "missing":
            continue
        response = answer[slot]
        item = response["answer"]
        if state == "invalid":
            if not shape_ok(q, item):
                out["invalid_outside_new_shape"] += 1
            if response["output_tokens"] == 0:
                reason = "Empty output"
            else:
                try:
                    et.valid_answer(row, item)
                except et.au.InputError as exc:
                    reason = str(exc)
                else:
                    raise et.au.InputError("Invalid status cannot be reproduced")
            out["error: " + reason] += 1
            if (q == "Q3" and isinstance(item, dict) and "direction" in item
                    and item["direction"] is not None):
                out["non_null_direction"] += 1
                if item["direction"] in et.CHOICES:
                    out["direction_class"] += 1
                elif item["direction"] == "unknown":
                    out["direction_unknown"] += 1
                else:
                    out["direction_other"] += 1
                if (isinstance(item.get("reason"), str) and item["reason"].strip()
                        and isinstance(item.get("refs"), list) and item["refs"]):
                    out["non_null_with_text_and_refs"] += 1
        elif not shape_ok(q, item):
            out["previously_valid_outside_new_shape"] += 1
    return {"posthoc": True, "model_calls": 0, "synthetic": key["synthetic"],
            "positions": len(key["rows"]), "counterfactual_format": VERSION,
            "answers_changed": 0, "by_question": groups}
