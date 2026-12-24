"""Local response contracts for future evidence-contrast runs.

No network, scoring, repairs or reading of targets. Keep the separate schema
commitment alongside the original manifest before the first authorized call.
Do not retrofit a new contract to an in-progress or completed trial.
"""
from collections import Counter
import json
import re
import unicodedata

import evidence_trial as et
import evidence_questions as questions
from evidence_questions import response_schema


VERSION = "evidence-answer-by-question-v2"


def _verified_spec(key, prompts):
    """Supply from et.verify/read_prompts, or et.build for synthetic checks."""
    et.require(key["protocol"] == et.VERSION == questions.PROTOCOL and type(key["synthetic"]) is bool,
               "Only a new question-specific study may be prepared")
    schema = questions.schemas()
    et.require(schema == key.get("question_schemas"), "Question schemas have changed")
    entries, counts, histories = {}, Counter(), {}
    for row in key["rows"]:
        slot, q, arm = (row[f] for f in ("slot", "question", "arm"))
        et.require(isinstance(slot, str) and slot in prompts and slot not in entries
                   and q in schema and arm in et.arms_for(key), "Missing or repeated position")
        text = prompts[slot]
        et.require(isinstance(text, str) and text.startswith(questions.prefix(q)) and
                   et.vw.text_digest(text) == row["prompt_sha256"] and
                   row.get("schema_sha256") == et.digest(schema[q]),
                   "Prompt does not match the requested question")
        if et.design(key):
            et.require(text.startswith(questions.prefix(q) + et.history.instructions(q) + "\n"),
                       "Missing time-comparison instructions")
        if et.design(key)==et.memory.DESIGN:
            view = json.loads(text.rsplit("\n",1)[-1])
            et.require(text==et.request(view,q,et.memory.DESIGN,arm), "Memory intervention mismatch")
            et.require(et.au.canonical(view)==histories.setdefault(row["person"],et.au.canonical(view)),
                       "Visible history changed between conditions")
        cell = (row["person"], q, arm, row["repeat"])
        et.require(row["person"] in key["controls"] and et.integer(row["repeat"], 1, et.REPS)
                   and not counts[cell], "Unknown or repeated grid position")
        counts[cell] += 1
        entries[slot] = [row["prompt_sha256"], et.digest(schema[q])]
    n = len(key["controls"]) * len(schema) * len(et.arms_for(key)) * et.REPS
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
    et.require(prompt.startswith(questions.prefix(question)),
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


# Screening only. A historical score in a reason can be relevant. A prediction
# can also avoid these words entirely. Never override the study score here.
_GRADE_LANGUAGE = re.compile(
    r'(?<![a-z])(?:promoter|passive|detractor|NPS)(?![a-z])|'
    r'(?<![0-9.])(?:10|[0-9])\s*分(?!钟)|(?:评分|得分|打分|评价)(?:档位|类别|分档)|'
    r'(?:我|用户|本人|下次|未来|估计|预计|可能|倾向|属于|仍会|会|是|为|保持|维持|转为)'
    r'(?:仍然|还|会|是|可能|倾向于|选择|继续|偏向|给出|评为){0,3}(?:不推荐|推荐|观望)(?:档|类|者|[。！？，、,.!? ]|$)', re.I)


def _check_study(key, raw, saved):
    et.require(key.get("protocol") == et.VERSION == questions.PROTOCOL,
               "Use the matching frozen research tools")
    et.check_seal(key, raw, saved)


def review_cues(key, raw, saved):
    """Aggregate text risk after sealing, without making any model or grading decision."""
    _check_study(key, raw, saved)
    answers = {r["slot"]:r["answer"] for r in raw["responses"]}
    out = {a: {s: {"positions":0, "with_reason":0, "grade_cue":0}
               for s in ("answered","abstained","invalid","missing")} for a in et.arms_for(key)}
    for r in key["rows"]:
        if r["question"] != "Q3":
            continue
        slot = r["slot"]
        state = saved["states"][slot]
        group = out[r["arm"]][state]
        group["positions"] += 1
        item = answers.get(slot)
        text = item.get("reason") if isinstance(item,dict) else None
        if isinstance(text,str) and text.strip():
            group["with_reason"] += 1
            group["grade_cue"] += bool(_GRADE_LANGUAGE.search(unicodedata.normalize("NFKC",text)))
    return out


def format_audit(key, raw, saved):
    """Count invalid responses by their first rejection. Preserve the original denominator."""
    _check_study(key, raw, saved)
    answer = {v["slot"]: v for v in raw["responses"]}
    groups = {q: {a: Counter() for a in et.arms_for(key)} for q in et.QUESTIONS}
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
            "answers_changed": 0, "by_question": groups,
            "q3_review_cues": review_cues(key,raw,saved)}
