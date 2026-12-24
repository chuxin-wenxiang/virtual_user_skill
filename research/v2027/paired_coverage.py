"""Describe coverage in sealed v2027 contrasts. No model, identity, imputation or new score."""
from collections import Counter, defaultdict
from itertools import product

import evidence_trial as et
from evidence_trial import digest, require


GROUPS = ("both", "first_only", "reference_only", "neither")


def _group(x, y):
    return "both" if x and y else "first_only" if x else "reference_only" if y else "neither"


def _grid(key, raw, saved):
    """An invalid or missing response still has a planned slot."""
    require(isinstance(key, dict) and key.get("protocol") == et.VERSION and
            type(key.get("synthetic")) is bool and isinstance(key.get("controls"), dict)
            and isinstance(key.get("rows"), list), "Expected an evidence contrast")
    et.check_seal(key, raw, saved)
    cells = {}
    for row in key["rows"]:
        cell = tuple(row[k] for k in ("person", "question", "arm", "repeat"))
        require(et.integer(row["repeat"], 1, et.REPS) and cell not in cells,
                "Duplicate or invalid position")
        cells[cell] = row["slot"]
    expected = set(product(key["controls"], et.QUESTIONS, et.arms_for(key), range(1, et.REPS+1)))
    require(expected and cells.keys() == expected and len(set(cells.values())) == len(cells),
            "Incomplete or ambiguous planned grid")
    require(set(cells.values()) == saved["states"].keys(), "Non-matching seal")
    return cells


def _partition(key, saved, cells, question, first, ref):
    """Return internal groups, never emit person or task identifiers."""
    for person in key["controls"]:
        pairs = []
        for i in range(1, et.REPS+1):
            a, b = (cells[person, question, arm, i] for arm in (first, ref))
            pairs.append(tuple(s if saved["states"][s] == "answered" else None for s in (a, b)))
        yield pairs


def _counts(counts):
    return {name: counts[name] for name in GROUPS}


def describe(key, raw, saved):
    """Measure joint availability only. No answers, holdouts or reviewer identities are returned."""
    cells = _grid(key, raw, saved)
    n = len(key["controls"])
    total = n * et.REPS
    out = {"people": n, "planned_per_arm_question": total, "posthoc": True,
           "synthetic": key["synthetic"], "manifest_sha256": digest(key), "seal_sha256": digest(saved)}
    for q in et.QUESTIONS:
        out[q] = {}
        for a, b in et.pairs_for(key):
            people, rounds = Counter(), Counter()
            common_round = all_rounds = 0
            for pairs in _partition(key, saved, cells, q, a, b):
                people[_group(any(x for x, y in pairs), any(y for x, y in pairs))] += 1
                rounds.update(_group(x, y) for x, y in pairs)
                shared = sum(bool(x and y) for x, y in pairs)
                common_round += shared > 0
                all_rounds += shared == et.REPS
            require(sum(rounds.values()) == total and sum(people.values()) == n, "Lost a comparison")
            result = {"people_with_any_answer": _counts(people), "same_round": _counts(rounds),
                      "people_with_a_shared_round": common_round, "people_with_every_round_shared": all_rounds}
            if q == "Q3":
                # Each credited position is in [0, 1]. These are algebraic
                # bounds from coverage alone, not estimates or confidence limits.
                result["possible_difference_pp_from_coverage"] = [
                    round(-100*(rounds["both"] + rounds["reference_only"])/total, 4),
                    round(100*(rounds["both"] + rounds["first_only"])/total, 4)]
                result["max_absolute_shared_round_contribution_pp"] = round(100*rounds["both"]/total, 4)
            out[q][a+"-minus-"+b] = result
    return out


def verified_contributions(folder, key, raw, saved, targets, themes, sources):
    """Explain the existing, fully scored Q3 report. Never infer missing human judgments."""
    cells = _grid(key, raw, saved)
    folder = et.private(folder)
    path = folder/"supported-rated-summary.private.json"
    et.checked_file(path)
    require(isinstance(themes, (list, tuple)) and isinstance(sources, (list, tuple)) and
            len(themes) == len(sources) == 2, "Need both sets of original ratings")
    ratings = et.checked_marks(folder, key, raw, saved, targets, themes)
    support = et.checked_marks(folder, key, raw, saved, None, sources, prompts=et.read_prompts(folder, key))
    require({s["reviewer"] for s in themes}.isdisjoint(s["reviewer"] for s in sources),
            "Use separate reviewers")
    summary = et.summarize(key, raw, saved, targets, ratings, support)
    summary["rating_files_sha256"] = [digest(s) for s in themes]
    summary["support_files_sha256"] = [digest(s) for s in sources]
    require(digest(et.au.read_object(path)) == digest(summary), "Original report and sheets disagree")

    def quarters(slot):
        if slot is None or support[slot] != [2, 2]:
            return 0
        return sum(x or 0 for x in ratings[slot])

    total = len(key["controls"]) * et.REPS
    result = {"synthetic": key["synthetic"], "posthoc": True, "independence_verified": False,
              "original_report_sha256": digest(summary), "planned_per_arm": total, "Q3": {}}
    for a, b in et.pairs_for(key):
        name = a+"-minus-"+b
        by_person, by_round = defaultdict(int), defaultdict(int)
        for pairs in _partition(key, saved, cells, "Q3", a, b):
            person_part = _group(any(x for x, y in pairs), any(y for x, y in pairs))
            for x, y in pairs:
                delta = quarters(x) - quarters(y)
                by_person[person_part] += delta
                by_round[_group(x, y)] += delta
        diff = summary["Q3"]["fully_supported_paired"][name]["difference_pp"]
        require(sum(by_round.values()) == sum(by_person.values()) and
                abs(100*sum(by_round.values())/(4*total) - diff) <= 0.000050001,
                "Contribution sum does not reproduce the original score")

        def pp(counts):
            return {g: round(100*counts[g]/(4*total), 4) for g in GROUPS}

        result["Q3"][name] = {"difference_pp": diff, "by_person_pp": pp(by_person),
                             "by_same_round_pp": pp(by_round)}
    return result
