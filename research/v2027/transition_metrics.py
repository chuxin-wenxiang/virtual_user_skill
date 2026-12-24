"""Local descriptive changes relative to the most recent selected survey.

One row per person. Predictions may have repeats. Missing positions count as
misses, including in the changed subset. A change alert and an exact new class
are different outcomes. Nothing here estimates individual probabilities.
"""
from collections import Counter
from math import ceil
from statistics import mean


CLASSES = ("detractor", "passive", "promoter")
UNKNOWN = (None, "unknown")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ratio(a, n):
    return a / n if n else None


def move(start, end):
    require(start in CLASSES and end in CLASSES, "Unclassified move")
    delta = CLASSES.index(end) - CLASSES.index(start)
    return "up" if delta > 0 else "down" if delta < 0 else "same"


def paired(rows):
    """Take (last, actual, sequence of predictions), including no-history cases."""
    n = len(rows)
    require(n, "Empty panel")
    reps = len(rows[0][2])
    require(reps > 0, "Need fixed positions")
    matrix = {t: dict.fromkeys((*CLASSES, "unclassified"), 0) for t in CLASSES}
    counts = Counter(dict.fromkeys((
        "classified", "correct", "unclassified", "no_last", "stable", "changed",
        "reported_change", "correct_change", "wrong_new_class", "missed_change",
        "absent_changed", "stable_correct", "false_change", "absent_stable",
        "compared_repeats", "unanimous", "unanimous_wrong",
        "up", "down", "detected_up", "detected_down", "exact_up", "exact_down",
        "from_promoter_changed", "from_promoter_detected", "from_promoter_exact"), 0))
    for last, target, attempts in rows:
        require(target in CLASSES and last in CLASSES + UNKNOWN, "Invalid historical or target class")
        require(isinstance(attempts, (list, tuple)) and len(attempts) == reps, "Unequal positions")
        require(all(p in CLASSES + UNKNOWN for p in attempts), "Unknown prediction")
        if reps > 1 and all(p in CLASSES for p in attempts):
            counts["compared_repeats"] += 1
            if len(set(attempts)) == 1:
                counts["unanimous"] += 1
                counts["unanimous_wrong"] += attempts[0] != target
        for p in attempts:
            known = p in CLASSES
            counts["classified" if known else "unclassified"] += 1
            counts["correct"] += p == target
            matrix[target][p if known else "unclassified"] += 1
            if last not in CLASSES:
                counts["no_last"] += 1
                continue
            changed = target != last
            alert = known and p != last
            counts["reported_change"] += alert
            if not changed:
                counts["stable"] += 1
                counts["absent_stable" if not known else "false_change" if alert else "stable_correct"] += 1
                continue
            counts["changed"] += 1
            status = ("absent_changed" if not known else "missed_change" if not alert else
                      "correct_change" if target == p else "wrong_new_class")
            counts[status] += 1
            direction = move(last, target)
            counts[direction] += 1
            counts["detected_" + direction] += known and move(last, p) == direction
            counts["exact_" + direction] += p == target
            if last == "promoter":
                counts["from_promoter_changed"] += 1
                counts["from_promoter_detected"] += alert
                counts["from_promoter_exact"] += p == target
    detected = counts["correct_change"] + counts["wrong_new_class"]
    require(counts["reported_change"] == detected + counts["false_change"] and
            counts["changed"] == detected + counts["missed_change"] + counts["absent_changed"] and
            counts["stable"] + counts["changed"] + counts["no_last"] == n * reps and
            counts["stable"] == counts["false_change"] + counts["stable_correct"] + counts["absent_stable"],
            "Non-exhaustive transition accounting")
    recall = {t: ratio(matrix[t][t], sum(matrix[t].values())) for t in CLASSES}
    return dict(counts, people=n, repeats=reps, planned=n * reps, confusion=matrix, recall=recall,
                macro_recall=None if None in recall.values() else mean(recall.values()),
                accuracy=counts["correct"] / (n * reps), changed_people=counts["changed"] // reps,
                alert_precision=ratio(detected, counts["reported_change"]),
                alert_recall=ratio(detected, counts["changed"]),
                exact_new_class_recall=ratio(counts["correct_change"], counts["changed"]),
                false_alarm_rate=ratio(counts["false_change"], counts["stable"]))


def flags(last, mode, previous, ever_changed):
    """Visible history only. No post-cutoff outcome is used to assign a flag."""
    require(all(v in CLASSES + UNKNOWN for v in (last, mode, previous)) and
            type(ever_changed) is bool, "Invalid historical signal")
    non = last in CLASSES and last != "promoter"
    return {"disagreement": mode in CLASSES and last in CLASSES and mode != last,
            "adjacent": previous in CLASSES and last in CLASSES and previous != last,
            "watch": non or ever_changed, "non_promoter": non, "ever_changed": ever_changed}


def triage(rows):
    """Describe possible interviewer workloads. No next-class prediction is returned."""
    scores = []
    for last, mode, previous, changed_before, truth in rows:
        signals = flags(last, mode, previous, changed_before)
        require(truth in CLASSES, "Invalid target")
        if last not in CLASSES:
            continue
        signals["combination"] = (2 * signals["disagreement"] + signals["adjacent"]
                                  + signals["non_promoter"] + signals["ever_changed"])
        scores.append((signals, last != truth, last == "promoter" and truth != last))
    n = len(scores)
    if not n:
        return {"eligible": 0, "excluded": len(rows)}
    total = sum(v for _, v, _ in scores)
    from_high = sum(v for _, _, v in scores)
    budget = ceil(n / 5)

    def results(weights):
        size = sum(weights)
        found = sum(w * v for w, (_, v, _) in zip(weights, scores, strict=True))
        found_high = sum(w * v for w, (_, _, v) in zip(weights, scores, strict=True))
        return {"reviewed": size, "found": found, "missed": total-found, "false_alerts": size-found,
                "precision": ratio(found, size), "recall": ratio(found, total),
                "from_promoter_found": found_high, "from_promoter_missed": from_high-found_high}

    def top(values):
        ordered = sorted(values, reverse=True)
        threshold = ordered[budget - 1]
        fraction = (budget - ordered.index(threshold)) / ordered.count(threshold)
        return results([1 if s > threshold else fraction if s == threshold else 0 for s in values])

    rules = ("disagreement", "adjacent", "watch", "non_promoter")
    fixed = {"all": results([1] * n)}
    shortlist = {"random_reference": top([0] * n)}
    for k in rules + ("combination",):
        values = [r[k] for r, _, _ in scores]
        if k in rules:
            fixed[k] = results(values)
        if k != "watch":
            shortlist[k] = top(values)
    return {"eligible": n, "excluded": len(rows)-n, "changed": total, "from_promoter_changed": from_high,
            "all_flagged": fixed, "budget": budget, "fractional_ties": True, "at_budget": shortlist}
