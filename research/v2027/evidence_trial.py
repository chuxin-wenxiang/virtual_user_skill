#!/usr/bin/env python3
"""Local three-condition research dry run. No model client, network or paid fallback."""
import argparse
from collections import Counter, defaultdict
import hashlib
from itertools import permutations
import json
from pathlib import Path
import random
import re
import secrets
from statistics import mean

from comparison import ROOT, au, vw, digest, require, cp, ab
import frequency
import decision_protocol as dp
import evidence_questions as questions
import history_update as history
import memory_trial as memory


VERSION = questions.PROTOCOL
ARMS = ("tags", "time", "text")
PAIRS = (("time", "tags"), ("text", "time"), ("text", "tags"))
ORDERS = tuple(permutations(ARMS))
QUESTIONS = questions.QUESTIONS
CHOICES = tuple(dp.DIRECTIONS)
REPS = 3
TEMPLATE = Path(__file__).with_name("theme_review.html")


def fields(item, names):
    require(isinstance(item, dict) and set(item) == set(names.split()), "Unexpected fields")


def integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


def sample_spec():
    return {"seed": "synthetic-contrast", "model": "synthetic-test", "max_prompt_chars": 12000,
            "max_output_tokens": 400, "exclude": [],
            "people": [{"buyer_id": "demo-rich", "industry": "domestic_hotel", "cutoff": "2025-09-25T10:00:00+08:00"}]}


def design(key):
    if "design" not in key:
        return None
    require(key["design"] in (history.DESIGN, memory.DESIGN), "Unrecognized contrast design")
    return key["design"]


def arms_for(key):
    return {None:ARMS, history.DESIGN:history.ARMS, memory.DESIGN:memory.ARMS}[design(key)]


def pairs_for(key):
    return {None:PAIRS, history.DESIGN:history.PAIRS, memory.DESIGN:memory.PAIRS}[design(key)]


def participants(spec, demo):
    fields(spec, "seed model max_prompt_chars max_output_tokens exclude people" + (" design" if design(spec) else ""))
    require(isinstance(spec["seed"], str) and re.fullmatch(r"[\w-]{8,64}", spec["seed"]),
            "Choose a stable local study seed")
    model = spec["model"]
    require(isinstance(model, str) and 1 <= len(model) <= 80 and model == model.strip()
            and model.lower() not in ("auto", "default", "latest")
            and (model == "synthetic-test") == demo, "Specify one fixed model label")
    require(integer(spec["max_prompt_chars"], 500, 40000) and integer(spec["max_output_tokens"], 128, 4000),
            "Set identical budgets before making packets")
    people = spec["people"]
    require(isinstance(people, list) and 1 <= len(people) <= 64, "Expected 1–64 people")
    excluded = spec["exclude"]
    require(isinstance(excluded, list) and (excluded or demo) and
            all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", v) for v in excluded)
            and len(excluded) == len(set(excluded)), "Supply distinct previously used IDs")
    seen = set(excluded)
    for row in people:
        fields(row, "buyer_id industry cutoff")
        uid = row["buyer_id"]
        require(isinstance(uid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", uid)
                and uid not in seen, "Duplicate or previously used person")
        seen.add(uid)
        require(isinstance(row["industry"], str) and row["industry"] in au.INDUSTRIES, "Unknown industry")
        au.date_value(row["cutoff"])
    return sorted(people, key=lambda r: digest([spec["seed"], r["buyer_id"]]))


def project(archive, sector, cutoff):
    """Use whole windows. No text-dependent ranking, latest-label hints, or cross-record join."""
    end = au.date_value(cutoff)
    report, _ = frequency.compute(archive, sector, cutoff)
    stats = report["survey_tags"]
    tags = [{"ref": f"T{i:03d}", "tag": item["value"], "timestamps": item["times"]}
            for i, item in enumerate(stats["items"], 1)]
    surveys, quotes = defaultdict(set), defaultdict(set)
    evidence = []
    for row in au.records_from(archive, end, sector):
        require(au.date_value(row["date"]) < end and row["industry"] == sector, "Out-of-scope source")
        when = row["date"]
        if row["kind"] == "survey" and row["score"] is not None:
            surveys[when].add(row["score"])
            evidence.append(dict(row, id=f"E{len(evidence)+1:03d}"))
        elif row["kind"] == "verbatim" and cp.meaningful(row["text"]):
            quotes[when].add(row["text"])
    require(tags and len(surveys) >= 2 and quotes, "All conditions need common material")
    series = [{"ref": f"S{i:03d}", "date": time, "scores": sorted(surveys[time])}
              for i, time in enumerate(sorted(surveys), 1)]
    # The middle arm gets the same time and multiplicity signals, but no words.
    # Keep each quote individually addressable. Grouping a date's quotes under
    # one citation would allow one speaker or amount to be attributed to another.
    ordered = [(time, text) for time in sorted(quotes) for text in sorted(quotes[time])]
    spans = [{"ref": f"V{i:03d}", "date": time} for i, (time, _) in enumerate(ordered, 1)]
    a = {"industry": au.INDUSTRIES[sector], "tag_times": tags}
    b = dict(a, surveys=series, feedback=spans)
    c = dict(b, feedback=[dict(span, text=text) for span, (_, text) in zip(spans, ordered, strict=True)])
    base = ab.card(evidence, sector)
    return dict(zip(ARMS, (a, b, c))), {"latest": base["direction"], "mode": dp.history_mode(base)["direction"]}


def guard_identity(person, archive, view):
    """Catch direct echoes in free text. This cannot confer permission or guarantee anonymity."""
    identity = {person["buyer_id"]}
    facts = archive.get("L1_facts", {})
    if isinstance(facts, dict):
        for fields in (archive, facts, facts.get("demographics", {})):
            if isinstance(fields, dict):
                identity.update(s.strip() for k in ("buyer_nick", "nickname", "buyer_name")
                                if isinstance(s := fields.get(k), str) and s.strip())
    for token in identity:
        for s in ([tag["tag"] for tag in view["tag_times"]] + [q["text"] for q in view["feedback"]]):
            require(token.casefold() not in s.casefold(), "A known identifier appears in a tag or verbatim")


def request(view, question, layout=None, arm=None):
    require(layout in (None, history.DESIGN, memory.DESIGN), "Unknown question layout")
    if layout == memory.DESIGN:
        extra = memory.instructions(view, question, arm)+"\n"
    else:
        extra = history.instructions(question)+"\n" if layout else ""
    return questions.prefix(question) + extra + au.canonical(view)


def build(spec, root, nonce, demo=False):
    """Use a private nonce for opaque task identifiers, never in the prompt."""
    require(isinstance(nonce, str) and re.fullmatch("[0-9a-f]{64}", nonce), "Bad study nonce")
    roster = participants(spec, demo)
    prompts, rows, controls, archives = {}, [], {}, {}
    schemas = questions.schemas()
    layout = design(spec)
    arms = arms_for(spec)
    order = list(permutations(arms))
    random.Random(spec["seed"]).shuffle(order)
    for index, person in enumerate(roster):
        identifier = f"P{index+1:03d}"
        archive, _ = au.load_archive(root, person["buyer_id"])
        # Private commitment only. A later target or ID edit must invalidate
        # the study even though no held-out material enters the model prompts.
        archives[identifier] = digest([nonce, archive])
        require((archive.get("synthetic") is True) == demo, "Real and synthetic inputs cannot be combined")
        project_view = {None:project, history.DESIGN:history.project, memory.DESIGN:memory.project}[layout]
        panels, controls[identifier] = project_view(archive, person["industry"], person["cutoff"])
        if layout == memory.DESIGN:
            memory.check(panels)
        guard_identity(person, archive, panels[arms[-1]])
        for j, q in enumerate(QUESTIONS):
            for k in range(REPS):
                # Three cyclic rotations give every condition one exposure in each position.
                seq = order[(index+j) % len(order)]
                for pos, arm in enumerate(seq[k:]+seq[:k]):
                    slot = digest([nonce, identifier, q, k, pos])[:24]
                    prompt = request(panels[arm], q, layout, arm)
                    require(len(prompt) <= spec["max_prompt_chars"], "One arm exceeds budget. Do not truncate or drop it")
                    require(slot not in prompts, "Repeated task ID")
                    prompts[slot] = prompt
                    v = panels[arm]
                    refs = [row["ref"] for key in ("tag_times", "surveys", "feedback") for row in v.get(key, [])]
                    rows.append({"slot": slot, "person": identifier, "question": q, "repeat": k+1,
                                 "position": pos+1, "arm": arm, "refs": refs, "prompt_sha256": vw.text_digest(prompt),
                                 "schema_sha256": digest(schemas[q])})
    # Shuffle blocks while preserving each block's randomized condition order.
    rows.sort(key=lambda r: (digest([nonce, r["person"], r["question"], r["repeat"]]), r["position"]))
    key = {"protocol": VERSION, "skill": au.VERSION, "synthetic": demo, "spec_sha256": digest(spec),
           "nonce": nonce, "model": spec["model"], "max_output_tokens": spec["max_output_tokens"],
           "question_schemas": schemas,
           "max_prompt_chars": spec["max_prompt_chars"], "rows": rows, "controls": controls,
           "private_archive_commitments": archives,
           "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (
               Path(__file__), Path(au.__file__), Path(frequency.__file__), Path(cp.__file__),
               Path(dp.__file__), Path(ab.__file__), Path(vw.__file__), Path(questions.__file__), TEMPLATE)}}
    if layout:
        key["design"] = layout
        sources = [history, history.update]
        if layout == memory.DESIGN:
            sources.extend((memory, memory.memory, memory.memory.sr))
        for source in sources:
            path = Path(source.__file__)
            key["source_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    require(len(au.canonical(key).encode("utf-8")) <= 8*1024*1024, "Manifest exceeds file budget")
    return key, prompts


def private(path):
    path = Path(path).expanduser()
    require(not path.is_symlink() and not path.resolve().is_relative_to(ROOT),
            "Use a private output directory outside the repository")
    return path.resolve()


def checked_file(path):
    require(not path.is_symlink() and path.is_file(), "Expected a regular file")


def publish_inputs(folder, inputs):
    key, prompts = inputs
    folder = vw.new_dir(private(folder))
    tasks = vw.new_dir(folder / "requests")
    for slot, prompt in prompts.items():
        au.write_new(tasks / (slot+".txt"), prompt)
    au.write_new(folder / "study.private.json", au.canonical(key))
    return {"protocol": VERSION, **({"design":key["design"]} if design(key) else {}), "people": len(key["controls"]), "planned": len(prompts), "manifest_sha256": digest(key),
            "synthetic": key["synthetic"], "model_calls": 0}


def verify(folder, spec, root, demo):
    folder = private(folder)
    source, tasks = folder / "study.private.json", folder / "requests"
    checked_file(source)
    saved = au.read_object(source)
    require(saved.get("protocol") == VERSION, "Different protocol. Use the original frozen study code")
    expected, prompts = build(spec, root, saved.get("nonce"), demo)
    require(digest(saved) == digest(expected), "Study does not match the roster and current source records")
    require(not tasks.is_symlink() and tasks.is_dir() and
            {p.name for p in tasks.iterdir()} == {s+".txt" for s in prompts}, "Incomplete request set")
    for slot, prompt in prompts.items():
        path = tasks / (slot+".txt")
        checked_file(path)
        require(path.read_bytes() == prompt.encode("utf-8"), "Prompt differs from recomputation")
    return expected


def valid_answer(row, item):
    """Check shape and ID membership only. A plausible reason still needs a human."""
    fields(item, "direction reason refs")
    direction, text, refs = item["direction"], item["reason"], item["refs"]
    require(row["question"] in QUESTIONS, "Unknown question")
    require(row.get("arm") in (*ARMS, *history.ARMS, *memory.ARMS), "Unknown evidence arm")
    q2 = row["question"] == "Q2"
    require(direction in (*CHOICES, "unknown") if q2 else direction is None, "Invalid direction")
    require(isinstance(text, str) and len(text) <= 160 and text.strip() == text and
            not re.search(r"[\x00-\x1f\x7f]", text), "Invalid reason")
    require(isinstance(refs, list) and len(refs) <= 4 and
            all(isinstance(r, str) and r in row["refs"] for r in refs) and len(set(refs)) == len(refs),
            "Bad or missing source reference")
    require(bool(text) == bool(refs) and (not q2 or bool(text) == (direction != "unknown")),
            "Abstention and explanation disagree")
    require(not text or row["arm"] in ("text", *history.ARMS, *memory.ARMS) or any(not s.startswith("V") for s in refs),
            "Feedback dates alone cannot support a reason")
    return "answered" if text else "abstained"


def seal(key, responses):
    """Count missing and malformed answers in place. Fail the study on wrong task bindings."""
    require(key.get("protocol") == VERSION and key.get("question_schemas") == questions.schemas(),
            "Different protocol or response schema. Use the frozen study code")
    bindings = {q:digest(schema) for q,schema in key["question_schemas"].items()}
    require(all(r["question"] in bindings and
                r.get("schema_sha256") == bindings[r["question"]] for r in key["rows"]),
            "Answers are bound to a different question schema")
    require(all(r["arm"] in arms_for(key) for r in key["rows"]), "Arms do not match design")
    fields(responses, "manifest_sha256 synthetic responses")
    require(responses["manifest_sha256"] == digest(key) and responses["synthetic"] is key["synthetic"],
            "Responses do not belong to this study")
    submitted = responses["responses"]
    require(isinstance(submitted, list), "Expected a response list")
    slots = {r["slot"]: r for r in key["rows"]}
    require(len(slots) == len(key["rows"]), "Duplicated planned slot")
    seen, ids, states = set(), set(), {s: "missing" for s in slots}
    for resp in submitted:
        fields(resp, "slot prompt_sha256 model output_tokens response_id answer")
        slot, rid = resp["slot"], resp["response_id"]
        require(isinstance(slot, str) and slot in slots and slot not in seen, "Unknown or duplicated slot")
        require(isinstance(rid, str) and rid.strip() and rid not in ids and rid.strip() == rid,
                "Invalid or duplicated response")
        row = slots[slot]
        require(resp["model"] == key["model"] and resp["prompt_sha256"] == row["prompt_sha256"]
                and integer(resp["output_tokens"], 0, key["max_output_tokens"]), "Incorrect binding or model budget")
        seen.add(slot)
        ids.add(rid)
        try:
            require(resp["output_tokens"] > 0, "An empty response cannot support an answer")
            states[slot] = valid_answer(row, resp["answer"])
        except au.InputError:
            states[slot] = "invalid"
    return {"manifest_sha256": digest(key), "responses_sha256": digest(responses),
            "model_phases_declared_ended": True, "states": states}


def check_seal(key, responses, saved):
    rebuilt = seal(key, responses)
    require(digest(saved) == digest(rebuilt), "Answer seal changed")
    return rebuilt


def outcomes(key, spec, root, responses, saved):
    """Only read holdout fields after rebuilding the input set and checking the answer seal."""
    check_seal(key, responses, saved)
    require(digest(spec) == key["spec_sha256"], "Roster changed")
    result = {}
    for i, person in enumerate(participants(spec, key["synthetic"])):
        archive, _ = au.load_archive(root, person["buyer_id"])
        require(digest([key["nonce"], archive]) == key["private_archive_commitments"][f"P{i+1:03d}"],
                "Archive changed after staging")
        end = au.date_value(person["cutoff"])
        chosen = [r for r in au.records_from(archive, industry=person["industry"])
                  if au.date_value(r["date"]) == end and r["kind"] == "verbatim" and cp.meaningful(r["text"])]
        texts = {r["text"] for r in chosen}
        scores = {r["score"] for r in chosen}
        require(len(texts) == len(scores) == 1 and None not in scores,
                "Need one unambiguous scored verbatim at the cutoff. Do not switch targets")
        result[f"P{i+1:03d}"] = {"text": texts.pop(), "direction": ab.segment(scores.pop())}
    return result


def deck(key, responses, saved, targets, salt):
    """Blind only the explanation-to-later-text task. Do not show names, scores, or machine outcomes."""
    check_seal(key, responses, saved)
    require(isinstance(salt, str) and re.fullmatch("[0-9a-f]{64}", salt), "Bad deck salt")
    answers = {i["slot"]: i["answer"] for i in responses["responses"]}
    links, tasks = {}, []
    for r in key["rows"]:
        slot = r["slot"]
        if r["question"] == "Q3" and saved["states"][slot] == "answered":
            code = digest([salt, slot])[:20]
            require(code not in links, "Repeated review ID")
            links[code] = slot
            tasks.append({"item": code, "hypothesis": answers[slot]["reason"],
                          "later_text": targets[r["person"]]["text"]})
    tasks.sort(key=lambda item: item["item"])
    body = {"synthetic": key["synthetic"], "tasks": tasks, "kind": "theme",
            "rubric": "只比较给出的假设和后续文本。关键对象、条件和意思匹配给2分。仅主题相关给1分。无关或矛盾给0分。无法判断就选择对应选项并说明原因。"}
    mapping = {"deck_sha256": digest(body), "seal_sha256": digest(saved), "targets_sha256": digest(targets),
               "links": links, "salt": salt}
    return body, mapping


def source_deck(key, responses, saved, prompts, salt):
    """A second, separate review. It must work before opening the holdout."""
    check_seal(key, responses, saved)
    require(isinstance(salt, str) and re.fullmatch("[0-9a-f]{64}", salt), "Bad deck salt")
    answers = {i["slot"]: i["answer"] for i in responses["responses"]}
    links, tasks = {}, []
    for row in key["rows"]:
        slot = row["slot"]
        if saved["states"][slot] != "answered":
            continue
        q = row["question"]
        require(vw.text_digest(prompts[slot]) == row["prompt_sha256"], "Changed prompt")
        view = json.loads(prompts[slot].rsplit("\n",1)[1])
        require(request(view, q, design(key), row["arm"]) == prompts[slot], "Prompt cannot be reconstructed")
        book = {}
        for v in view["tag_times"]:
            book[v["ref"]] = f"问卷标签　{v['tag']}　出现于 {v['timestamps']} 个不同调查时点"
        for v in view.get("surveys", []):
            book[v["ref"]] = f"同一调查时点　{v['date']}　分数集合 {v['scores']}"
        for v in view.get("feedback", []):
            book[v["ref"]] = f"反馈时点　{v['date']}　" + v.get("text", "仅有日期")
        item = answers[slot]
        code = digest(["support", salt, slot])[:20]
        require(code not in links, "Repeated review ID")
        links[code] = slot
        label = "同业评价类别假设 · " + dp.DIRECTIONS[item["direction"]] if q == "Q2" else "影响因素假设"
        tasks.append({"item": code, "hypothesis": label + "\n" + item["reason"],
                      "sources": [book[ref] for ref in item["refs"]]})
    tasks.sort(key=lambda item: item["item"])
    body = {"synthetic": key["synthetic"], "tasks": tasks, "kind": "support",
            "rubric": "只看引到的字段。每个历史前提都有依据、推断范围恰当给2分。部分有据但有遗漏或扩大给1分。关键前提缺失或矛盾给0分。材料含糊选无法判断。不能凭标签补写经历，也不能把过去的评分当作未来事实。"}
    return body, {"deck_sha256": digest(body), "seal_sha256": digest(saved), "links": links, "salt": salt}


def marks(body, mapping, sheets):
    """Review all presented items. Keep unresolved ratings out of the numerator only."""
    require(mapping["deck_sha256"] == digest(body), "Changed rating task")
    require(len(sheets) == 2, "Two separately completed sheets required")
    seen = set()
    totals = defaultdict(list)
    for sheet in sheets:
        fields(sheet, "deck_sha256 synthetic origin reviewer ratings")
        alias = sheet["reviewer"]
        require(isinstance(alias, str) and re.fullmatch("[A-Z][A-Z0-9_-]{1,15}", alias)
                and alias not in seen, "Use distinct reviewer aliases")
        seen.add(alias)
        require(sheet["deck_sha256"] == digest(body) and sheet["synthetic"] is body["synthetic"]
                and sheet["origin"] == ("synthetic-test" if body["synthetic"] else "human-self-report"),
                "Incorrect rating source")
        ratings = sheet["ratings"]
        require(isinstance(ratings, dict) and ratings.keys() == mapping["links"].keys(), "Incomplete ratings")
        for item, result in ratings.items():
            fields(result, "score note")
            score, note = result["score"], result["note"]
            require((score is None or integer(score, 0, 2)) and isinstance(note, str)
                    and 1 <= len(note.strip()) <= 300, "Score or reason missing")
            totals[mapping["links"][item]].append(score)
    return dict(totals)


def interval(delta):
    """Resample people, always retaining their complete paired repeat vectors."""
    if len(delta) < 2:
        return None
    rng = random.Random(20261216)
    means = sorted(sum(rng.choices(delta, k=len(delta)))*100/len(delta) for _ in range(4000))
    return [round(means[i], 4) for i in (99, 3899)]


def contrast(vectors, pairs):
    out = {}
    for better, reference in pairs:
        a, b = vectors[better], vectors[reference]
        require(a and a.keys() == b.keys(), "Unpaired people")
        delta = [a[p] - b[p] for p in sorted(a)]
        out[better+"-minus-"+reference] = {
            "people": len(delta), "difference_pp": round(mean(delta)*100, 4),
            "descriptive_ci95_pp": interval(delta),
            "higher": sum(x > 0 for x in delta), "lower": sum(x < 0 for x in delta),
            "tied": sum(x == 0 for x in delta)}
    return out


def category_rates(actual, estimated):
    """Report all three denominators. Do not treat absent classes as zero recall."""
    require(len(actual) == len(estimated), "Unequal position counts")
    by_class = {}
    for label in CHOICES:
        support = actual.count(label)
        hits = sum(a == b == label for a, b in zip(actual, estimated))
        by_class[label] = {"planned": support, "correct": hits, "recall": hits/support if support else None}
    values = [c["recall"] for c in by_class.values()]
    return {"by_class": by_class, "macro_recall": None if None in values else mean(values)}


def summarize(key, responses, saved, targets, ratings, support=None):
    """Every planned position stays in the denominator. Never infer human labels from the model."""
    check_seal(key, responses, saved)
    controls = key["controls"]
    people = sorted(controls)
    require(controls.keys() == targets.keys() and all(v["direction"] in CHOICES for v in targets.values()),
            "Incomplete targets")
    answers = {i["slot"]: i["answer"] for i in responses["responses"]}
    expected = {r["slot"] for r in key["rows"]
                if r["question"] == "Q3" and saved["states"][r["slot"]] == "answered"}
    if ratings is not None:
        require(ratings.keys() == expected, "Ratings do not match the planned response set")
    if support is not None:
        require(support.keys() == {s for s,v in saved["states"].items() if v == "answered"},
                "Incomplete source checks")
    n = len(people)
    report = {"protocol": VERSION, "synthetic": key["synthetic"], "people": n, "planned": len(key["rows"]),
              "planned_per_arm_question": n*REPS, "manifest_sha256": digest(key), "seal_sha256": digest(saved),
              "target_sha256": digest(targets), "target_at_cutoff": "scored_verbatim", "ratings_received": ratings is not None,
              "independence_verified": False, "source_support_assessed": support is not None, "model_calls_by_tool": 0,
              "provider_receipts_verified": False, "all_positions_returned": "missing" not in saved["states"].values()}
    methods, comparisons = arms_for(key), pairs_for(key)
    controls_to_compare = ("previous","latest","mode") if design(key) else ("latest","mode")
    if design(key):
        report["design"] = key["design"]
    for q in QUESTIONS:
        vectors, arms, supported_vectors = {}, {}, {}
        if q == "Q2":
            actual = [targets[p]["direction"] for p in people for _ in range(REPS)]
            for name in controls_to_compare:
                vec = {p: int(controls[p][name] == targets[p]["direction"]) for p in people}
                vectors[name] = vec
                arms[name] = {"correct": sum(vec.values())*REPS,
                              "classified": sum(controls[p][name] in CHOICES for p in people)*REPS,
                              "hit": mean(vec.values()),
                              **category_rates(actual, [controls[p][name] for p in people for _ in range(REPS)])}
        for arm in methods:
            states, by_person = Counter(), defaultdict(list)
            eq_latest = Counter(dict.fromkeys(("matches", "deviations", "changed_correct", "changed_planned",
                                             "lost_to_absence", "lost_to_change", "no_baseline"), 0))
            disagreement = undecided = same = wrong_same = 0
            quality = Counter()
            credited = defaultdict(float)
            points = {}
            for r in key["rows"]:
                if (r["question"], r["arm"]) != (q, arm):
                    continue
                p, slot = r["person"], r["slot"]
                state = saved["states"][slot]
                states[state] += 1
                passed = False
                if support is not None and state == "answered":
                    votes = support[slot]
                    passed = votes == [2,2]
                    quality["both_full"] += int(passed)
                    quality["any_unsupported"] += int(0 in votes)
                    quality["any_partial"] += int(1 in votes)
                    quality["any_uncertain"] += int(None in votes)
                    quality["disagree"] += int(votes[0] != votes[1])
                if q == "Q2":
                    pick = answers[slot]["direction"] if state == "answered" else None
                    by_person[p].append(pick)
                    if passed:
                        credited[p] += int(pick == targets[p]["direction"])
                    last = controls[p]["latest"]
                    if last not in CHOICES:
                        eq_latest["no_baseline"] += 1
                    else:
                        if pick is not None:
                            eq_latest["matches" if pick == last else "deviations"] += 1
                        if last != targets[p]["direction"]:
                            eq_latest["changed_planned"] += 1
                            eq_latest["changed_correct"] += int(pick == targets[p]["direction"])
                        elif pick is None:
                            eq_latest["lost_to_absence"] += 1
                        elif pick != last:
                            eq_latest["lost_to_change"] += 1
                elif ratings is not None:
                    pair = ratings[slot] if state == "answered" else [None, None]
                    if state == "answered":
                        if None in pair:
                            undecided += 1
                        elif pair[0] != pair[1]:
                            disagreement += 1
                    # Two raters, 0..2 each. Null keeps its denominator and adds no points.
                    by_person[p].append(sum(x or 0 for x in pair)/4)
                    if passed:
                        credited[p] += by_person[p][-1]
            require(sum(states.values()) == n*REPS, "Incomplete grid")
            if q == "Q2" or ratings is not None:
                for p in people:
                    values = by_person[p]
                    require(len(values) == REPS, "Wrong repeat count")
                    if q == "Q2":
                        target = targets[p]["direction"]
                        points[p] = sum(v == target for v in values)/REPS
                        stable = None not in values and len(set(values)) == 1
                        same += int(stable)
                        wrong_same += int(stable and values[0] != target)
                    else:
                        points[p] = mean(values)
                vectors[arm] = points
            result = {"states": {v: states[v] for v in ("answered", "abstained", "invalid", "missing")}}
            if support is not None:
                result["support"] = {k: quality[k] for k in ("both_full", "any_unsupported", "any_partial",
                                                              "any_uncertain", "disagree")}
                if q == "Q2" or ratings is not None:
                    supported_vectors[arm] = {p: credited[p]/REPS for p in people}
                    result["fully_supported_score"] = mean(supported_vectors[arm].values())
            if q == "Q2":
                result.update(correct=round(sum(points.values())*REPS), hit=mean(points.values()),
                              same_all_repeats=same, same_but_wrong=wrong_same, vs_latest=dict(eq_latest),
                              **category_rates(actual, [v for p in people for v in by_person[p]]))
            elif ratings is not None:
                result.update(theme_points=mean(points.values()), disagreement=disagreement,
                              at_least_one_undecided=undecided)
            arms[arm] = result
        pairs = comparisons if q == "Q3" else comparisons + tuple((a,b) for a in methods for b in controls_to_compare)
        report[q] = {"arms": arms, "paired": contrast(vectors, pairs) if vectors else None,
                     "fully_supported_paired": contrast(supported_vectors, comparisons) if supported_vectors else None}
    return report


def demo_responses(key):
    """Synthetic plumbing check only. No generated answers or simulated human ratings in a real study."""
    require(key["synthetic"] is True, "Demo only")
    rows = []
    for r in key["rows"]:
        if r["repeat"] == 3 and r["arm"] == arms_for(key)[0]:
            continue
        answer = {"direction": None, "reason": ("可能在意预订前能否看清改期条件。" if r["arm"] == arms_for(key)[2] else "可能在意付款前能否看清价格。"),
                  "refs": ["V001" if r["arm"] == arms_for(key)[2] else "T001"]}
        if r["question"] == "Q2":
            if r["arm"] == arms_for(key)[1] and r["repeat"] == 2:
                answer = {"direction": "unknown", "reason": "", "refs": []}
            else:
                answer["refs"] = ["T002"]
                answer["direction"] = "detractor"
                answer["reason"] = "可能担心更改日期时遇到限制。"
        elif r["arm"] == arms_for(key)[1]:
            answer["refs"] = ["V999"]
        rows.append({"slot": r["slot"], "prompt_sha256": r["prompt_sha256"], "model": key["model"],
                     "output_tokens": 45, "response_id": "demo-"+r["slot"], "answer": answer})
    return {"synthetic": True, "manifest_sha256": digest(key), "responses": rows}


def render(body):
    template = TEMPLATE.read_text(encoding="utf-8")
    marker = "@@THEME_PACK@@"
    require(template.count(marker) == 1, "Review template changed")
    payload = au.canonical({"body": body, "hash": digest(body)}).replace("<", r"\u003c")
    return template.replace(marker, payload)


def packet_paths(folder, source):
    if source:
        return folder/"source-key.private.json", folder/"source-reviewer"/"sources.html"
    return folder/"rating-key.private.json", folder/"reviewer"/"themes.html"


def make_deck(folder, key, raw, saved, targets, *, prompts=None):
    source = prompts is not None
    path, page = packet_paths(folder, source)
    body, mapping = (source_deck(key, raw, saved, prompts, secrets.token_hex(32)) if source else
                     deck(key, raw, saved, targets, secrets.token_hex(32)))
    require(not page.parent.exists() and not page.parent.is_symlink(), "Use a new review directory")
    vw.save(path, mapping)
    vw.new_dir(page.parent)
    au.write_new(page, render(body))
    return body


def verified_packet(folder, key, raw, saved, targets, *, prompts=None):
    """Rebuild the original shuffled packet. This also works with zero eligible answers."""
    path, page = packet_paths(folder, prompts is not None)
    checked_file(path)
    meta = au.read_object(path)
    body, rebuilt = (source_deck(key, raw, saved, prompts, meta.get("salt")) if prompts is not None else
                     deck(key, raw, saved, targets, meta.get("salt")))
    require(digest(meta) == digest(rebuilt), "Reviewer key changed")
    require(not page.parent.is_symlink() and set(page.parent.iterdir()) == {page},
            "The review packet must contain only the blinded tasks")
    checked_file(page)
    require(page.read_bytes() == render(body).encode("utf-8"), "Changed reviewer file")
    return body, rebuilt


def checked_marks(folder, key, raw, saved, targets, scores, *, prompts=None):
    if not scores:
        return None
    body, rebuilt = verified_packet(folder, key, raw, saved, targets, prompts=prompts)
    require(body["tasks"], "No hypothesis to score. Report coverage alone")
    return marks(body, rebuilt, scores)


def read_prompts(folder, key):
    result = {}
    for row in key["rows"]:
        slot = row["slot"]
        path = folder/"requests"/(slot+".txt")
        checked_file(path)
        result[slot] = path.read_bytes().decode("utf-8")
    return result


def report(folder, key, raw, saved, targets, scores, sources=()):
    ratings = checked_marks(folder,key,raw,saved,targets,scores)
    support = checked_marks(folder,key,raw,saved,None,sources,prompts=read_prompts(folder,key)) if sources else None
    if sources and scores:
        require({s["reviewer"] for s in scores}.isdisjoint(s["reviewer"] for s in sources),
                "Use separate reviewers for source support and later theme match")
    summary = summarize(key, raw, saved, targets, ratings, support)
    if scores:
        summary["rating_files_sha256"] = [digest(sheet) for sheet in scores]
    if sources:
        summary["support_files_sha256"] = [digest(sheet) for sheet in sources]
    name = ("supported-" if sources else "") + ("rated-" if scores else "") + "summary.private.json"
    vw.save(folder / name, summary)
    return {"people": summary["people"], "planned": summary["planned"], "synthetic": key["synthetic"],
            "ratings_received": bool(scores), "support_received": bool(sources), "local_report": name, "model_calls": 0}


def read_scores(paths):
    out = []
    for p in paths or ():
        checked_file(p)
        out.append(au.read_object(p))
    return out


def demo_sheets(folder, body):
    require(body["synthetic"] is True, "Only for demo")
    prefix = "SOURCE" if body["kind"] == "support" else "THEME"
    sheets = []
    for i in (1, 2):
        code = prefix+str(i)
        sheet = {"deck_sha256": digest(body), "synthetic": True, "origin": "synthetic-test",
                 "reviewer": code, "ratings": {t["item"]: {"score": 1, "note": "预写演示分"} for t in body["tasks"]}}
        vw.save(folder / f"demo-{code}.private.json", sheet)
        sheets.append(sheet)
    return sheets


def run(args):
    demo = args.action == "demo"
    folder = private(args.dir)
    if demo:
        spec, root = sample_spec(), ROOT/"skills/authentic-user-v2027/examples/profiles"
        if getattr(args,"time_update",False):
            spec["design"] = history.DESIGN
        if getattr(args,"memory",False):
            spec["design"] = memory.DESIGN
    else:
        checked_file(args.spec)
        spec, root = au.read_object(args.spec), args.profiles_dir
    if demo or args.action == "stage":
        built = build(spec, root, secrets.token_hex(32), demo)
        staged = publish_inputs(folder, built)
        if not demo:
            return staged
    key = verify(folder, spec, root, demo)
    if args.action == "verify":
        return {"protocol": VERSION, "verified": True, "manifest_sha256": digest(key),
                "planned": len(key["rows"]), "model_calls": 0}
    require(demo or digest(key) == args.manifest_sha256, "Check the original manifest digest")
    path = folder / "answers-seal.private.json"
    if demo:
        raw = demo_responses(key)
        vw.save(folder / "responses.private.json", raw)
    else:
        checked_file(args.responses)
        raw = au.read_object(args.responses)
    if demo or args.action == "seal":
        require(demo or args.model_phases_ended, "End all model work before sealing answers")
        saved = seal(key, raw)
        vw.save(path, saved)
        if not demo:
            return {"answer_seal_sha256": digest(saved), "status": dict(Counter(saved["states"].values())),
                    "target_scoring_performed": False, "model_calls": 0}
    checked_file(path)
    saved = au.read_object(path)
    require(demo or args.seal_sha256 == digest(saved), "Check the original answer seal")
    if demo or args.action == "sources":
        body = make_deck(folder, key, raw, saved, None, prompts=read_prompts(folder,key))
        if not demo:
            return {"deck_sha256": digest(body), "items": len(body["tasks"]), "target_scoring_performed": False, "model_calls": 0}
        sources = demo_sheets(folder, body)
    verified_packet(folder, key, raw, saved, None, prompts=read_prompts(folder, key))
    targets = outcomes(key, spec, root, raw, saved)
    if demo or args.action == "deck":
        body = make_deck(folder, key, raw, saved, targets)
        if not demo:
            return {"deck_sha256": digest(body), "items": len(body["tasks"]), "model_calls": 0}
    if demo:
        sheets = demo_sheets(folder, body)
    else:
        sheets = read_scores(args.scores)
        sources = read_scores(args.support_scores)
    return report(folder, key, raw, saved, targets, sheets, sources)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="action", required=True)
    for cmd in ("demo", "stage", "verify", "seal", "sources", "deck", "report"):
        p = cmds.add_parser(cmd)
        p.add_argument("--dir", type=Path, required=True)
        if cmd == "demo":
            condition = p.add_mutually_exclusive_group()
            condition.add_argument("--time-update", action="store_true", help="Use the three visible time windows")
            condition.add_argument("--memory", action="store_true", help="Same history with memory and behavior checks")
        if cmd != "demo":
            p.add_argument("--spec", type=Path, required=True)
            p.add_argument("--profiles-dir", type=Path, required=True)
        if cmd in ("seal", "sources", "deck", "report"):
            p.add_argument("--responses", type=Path, required=True)
            p.add_argument("--manifest-sha256", required=True)
        if cmd == "seal":
            p.add_argument("--model-phases-ended", action="store_true",
                           help="Declare generation and all model reviews over, including early stops")
        if cmd in ("sources", "deck", "report"):
            p.add_argument("--seal-sha256", required=True)
        if cmd == "report":
            p.add_argument("--scores", type=Path, nargs=2)
            p.add_argument("--support-scores", type=Path, nargs=2)
    try:
        status = run(parser.parse_args(argv))
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, OverflowError) as exc:
        parser.error(str(exc) if isinstance(exc, au.InputError) else "Check local files and study settings")
    print(json.dumps(status, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
