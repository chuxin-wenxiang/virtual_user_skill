"""Local, paired history ablations. No client, prompts, credentials, archive or target file I/O.

Call views() with the original *selected, normalized, single-industry* history.
Keep its private features in memory. Freeze model predictions before the caller
supplies any outcomes to summarize(). Eligibility depends only on visible rows.
"""
from collections import Counter, defaultdict

from pathlib import Path
import random
import sys

import transition_metrics as tm
from transition_metrics import require

# Keep the caller's frozen history implementation when replaying a closed study.
sys.path.append(str(Path(__file__).resolve().parents[2] / "skills/authentic-user-v2027/scripts"))
import history_backtest as ht

au = ht.au

METHODS = ("earlier", "survey", "wording")
PAIRS = (("survey", "earlier"), ("wording", "survey"), ("wording", "earlier"))


def views(rows, industry, cutoff):
    """Hold history selection fixed. Mask a whole time point, then restore it in two steps.

    Return a reason for abstaining on gaps rather than moving the time origin.
    Caller keeps all such rows in the eligibility denominator. Fail closed on
    invalid inputs. A matched timestamp is not an event-level join.
    """
    require(industry in au.INDUSTRIES and isinstance(rows, (tuple, list)), "Expected one selected industry")
    boundary = au.date_value(cutoff)
    ids, groups, dated = set(), defaultdict(set), []
    for row in rows:
        require(isinstance(row, dict) and row.get("industry") == industry
                and row.get("kind") in ("survey", "verbatim"), "Use original same-industry records")
        stamp = au.date_value(row.get("date"))
        require(stamp < boundary, "Observation at or beyond cutoff")
        identifier = row.get("id")
        require(isinstance(identifier, str) and identifier not in ids, "Duplicate or missing row")
        ids.add(identifier)
        score = row.get("score")
        require(score is None or type(score) is int and 0 <= score <= 10, "Invalid score")
        if row["kind"] == "survey":
            require("text" not in row and isinstance(row.get("tags"), list) and
                    all(isinstance(t, str) and t.strip() for t in row["tags"]), "Use normalized survey records")
            if score is not None:
                groups[stamp].add(score)
            else:
                groups.setdefault(stamp, set())
        else:
            require(isinstance(row.get("text"), str) and row["text"].strip() and "tags" not in row,
                    "Use normalized feedback records")
        require(not dated or stamp >= dated[-1][0], "Keep original chronological order")
        dated.append((stamp, row))

    if len(groups) < 2:
        return {"status": "insufficient_history"}
    if any(len(scores) != 1 for scores in groups.values()):
        return {"status": "ambiguous_score"}
    last = max(groups)
    if dated[-1][0] > last:
        return {"status": "feedback_after_last_survey"}
    earlier = [r for stamp, r in dated if stamp < last]
    survey = [r for stamp, r in dated if stamp < last or r["kind"] == "survey"]
    available = len(rows) - len(survey)
    features = {name: ht.features(industry, subset, boundary)
                for name, subset in zip(METHODS, (earlier, survey, rows), strict=True)}
    before, added, full = (features[key] for key in METHODS)
    require(before["text"] == added["text"] and
            {k: v for k, v in added.items() if k != "text"} == {k: v for k, v in full.items() if k != "text"}
            and (added["text"] != full["text"]) == bool(available), "Another feature changed with the text")
    return {"status": "eligible", "previous": before["latest"], "latest": full["latest"],
            "same_time_texts": available, "features": features}


def interval(delta):
    """Resample whole people, never separate the two views of their score."""
    size = len(delta)
    if size < 2:
        return None
    rng = random.Random(20261216)
    values = sorted(sum(rng.choices(delta, k=size)) for _ in range(4000))
    return [round(values[i]*100/size, 4) for i in (99, 3899)]


def difference(cases, new, old):
    """Changes count only classification flips. Keep both-wrong flips explicit."""
    require(cases and (new, old) in PAIRS, "Missing cases or unknown comparison")
    delta, flips = [], 0
    for person in sorted(cases):
        a, b, target = (cases[person][k] for k in (new, old, "truth"))
        delta.append(int(a == target) - int(b == target))
        flips += a != b
    better, worse = delta.count(1), delta.count(-1)
    return {"n": len(delta), "changed": flips, "corrected": better, "lost": worse,
            "changed_but_both_wrong": flips - better - worse,
            "both_right": sum(c[new] == c[old] == c["truth"] for c in cases.values()),
            "same_wrong": sum(c[new] == c[old] != c["truth"] for c in cases.values()),
            "difference_pp": round(sum(delta) * 100 / len(delta), 4),
            "descriptive_ci95_pp": interval(delta)}


def _panel(cases):
    if not cases:
        return {"people": 0}
    methods = {k: tm.paired([(r["latest"], r["truth"], [r[k]]) for r in cases.values()])
               for k in (*METHODS, "previous", "latest")}
    comparisons = {a + "_minus_" + b: difference(cases, a, b) for a, b in PAIRS}
    return {"people": len(cases), "methods": methods, "comparisons": comparisons}


def summarize(stages, predictions, outcomes):
    """One row per participant. Compare all predictions against the same later target.

    'latest' always means the actual latest *visible* class in the full window,
    including for the earlier arm. It is a common evaluation origin, not an
    additional input to the masked model. Reports have counts and no row data.
    """
    require(stages and stages.keys() == outcomes.keys(), "Include outcomes for the whole original cohort")
    reasons = Counter()
    eligible = {}
    for person, stage in stages.items():
        require(isinstance(person, str) and person.strip() and isinstance(stage, dict)
                and outcomes[person] in tm.CLASSES, "Bad participant or target")
        status = stage.get("status")
        require(status in ("eligible", "insufficient_history", "ambiguous_score", "feedback_after_last_survey"),
                "Unrecognized status")
        reasons[status] += 1
        if status != "eligible":
            continue
        row = predictions.get(person)
        require(isinstance(row, dict) and row.keys() == set(METHODS) and
                all(v in tm.CLASSES for v in row.values()), "Incomplete predictions")
        n = stage.get("same_time_texts")
        require(type(n) is int and n >= 0 and (n or row["survey"] == row["wording"]),
                "Prediction changed without an additional text")
        require(all(stage.get(k) in tm.CLASSES for k in ("previous", "latest")), "Bad historical categories")
        eligible[person] = dict(row, latest=stage["latest"], previous=stage["previous"],
                                text=n > 0, truth=outcomes[person])
    require(eligible.keys() == predictions.keys(), "Prediction roster mismatch")
    text = {p: r for p, r in eligible.items() if r["text"]}
    changed = {p: r for p, r in text.items() if r["latest"] != r["previous"]}
    return {"planned": len(stages), "eligibility": dict(reasons), "all": _panel(eligible),
            "with_text": _panel(text), "with_text_and_recent_switch": _panel(changed)}
