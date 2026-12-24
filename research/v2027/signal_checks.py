"""Post-hoc checks for completed local studies. No data access or model calls.

The caller supplies already aligned, de-identified records. No row identifiers,
dates, scores, source text, or group labels are included in the result. Small
counts may still be sensitive. Keep all study outputs in a private directory.
"""
from collections import Counter, defaultdict
from math import isfinite
from statistics import mean

from transition_metrics import CLASSES, require


TOLERANCE = 1e-6


def _category(score):
    if score is None:
        return None
    require(type(score) is int and 0 <= score <= 10, "Invalid survey score")
    return CLASSES[0 if score < 7 else 1 if score < 9 else 2]


def _window(sequence):
    grades = tuple(map(_category, sequence))
    switch = any(a != b and a is not None and b is not None for a, b in zip(grades, grades[1:]))
    return {
        "known_last": bool(grades and grades[-1] is not None),
        "last_high": bool(grades and grades[-1] == "promoter"),
        "unresolved": None in grades,
        "switched": switch,
        "previous_drop_within_high": sequence[-2:] == (10, 9),
        "all_tens": len(sequence) >= 2 and all(score == 10 for score in sequence),
    }


def blind_spots(rows):
    """Compare a historical screen to the full window and an already sealed outcome.

    One entry per subject. The selected points must be a time-ordered subset of
    the full window, indexed from zero. A point cannot be split across excerpts.
    For ambiguous or missing selected endpoints do not infer an origin.
    """
    require(rows, "No study records")
    groups = {k: Counter() for k in ("all", "previously_high", "departures",
                                     "high_without_prior_switch", "missed_departures")}
    signatures = defaultdict(Counter)
    seen = set()
    for r in rows:
        person = r["person"]
        require(isinstance(person, str) and person.strip() and person not in seen,
                "Repeated or missing subject")
        seen.add(person)
        require(isinstance(r["scores"], (list, tuple)), "Expected a sequence of survey points")
        sequence = tuple(r["scores"])
        selected = r["selected"]
        require(isinstance(selected, (list, tuple)) and
                all(type(i) is int and 0 <= i < len(sequence) for i in selected) and
                list(selected) == sorted(set(selected)), "Selected time indices must increase")
        n, kept = r["quotes"], r["selected_quotes"]
        require(type(n) is int and type(kept) is int and 0 <= kept <= n, "Inconsistent quote counts")
        require(r["outcome"] in CLASSES, "Missing actual later class")
        shown = tuple(sequence[i] for i in selected)
        prior, full = _window(shown), _window(sequence)
        high = prior["last_high"]
        drop = high and r["outcome"] != "promoter"
        unflagged = high and not prior["switched"]
        if unflagged and not full["unresolved"] and len(sequence) >= 2:
            signatures[sequence][drop] += 1
        counts = dict(people=1, omitted_points=len(sequence) - len(shown),
                      omitted_quotes=n - kept,
                      selected_last_unknown=int(not prior["known_last"]),
                      omitted_latest=int(bool(sequence) and (not selected or selected[-1] != len(sequence) - 1)),
                      history_incomplete=int(len(sequence) != len(shown) or n != kept),
                      no_visible_quotes=int(not kept), no_full_quotes=int(not n),
                      quotes_lost_entirely=int(n > 0 and not kept),
                      additional_switched_history=int(full["switched"] and not prior["switched"]),
                      apparent_switch_only_in_excerpt=int(prior["switched"] and not full["switched"]),
                      last_two_ten_to_nine=int(full["previous_drop_within_high"]),
                      all_tens=int(full["all_tens"]),
                      all_tens_no_quotes=int(full["all_tens"] and not n),
                      dropped_from_selected_high=int(drop))
        for key, condition in (("all", True), ("previously_high", high), ("departures", drop),
                               ("high_without_prior_switch", unflagged),
                               ("missed_departures", unflagged and drop)):
            if condition:
                groups[key].update(counts)
    eligible = sum(v[True] for v in signatures.values())
    mixed = sum(v[True] for v in signatures.values() if v[False])
    return {"groups": {key: dict(ct) if ct else {"people": 0} for key, ct in groups.items()},
            "missed_with_complete_sequence": eligible, "missed_with_same_scores_stable_peer": mixed}


def _vote(margin):
    if margin is None:
        return None
    require(type(margin) in (float, int) and abs(margin) <= 2 + TOLERANCE and isfinite(margin),
            "Expected a finite difference of cosine similarities")
    return _sign(margin)


def _sign(value):
    return 1 if value > TOLERANCE else -1 if value < -TOLERANCE else 0


def common_preference(pairs, groups, margin):
    """Remove the mean target preference of other histories in the same stratum.

    margin(h, a, b) is sim(history[h], later[a]) - sim(history[h], later[b]).
    None means unscorable. No training and no outcome reassignment. Single
    static history per subject. Compare like-for-like pairs only.
    """
    require(isinstance(pairs, (tuple, list)) and pairs and groups and callable(margin),
            "Missing comparison inputs")
    members = defaultdict(list)
    for subject, group in groups.items():
        require(group is not None, "Stratum missing")
        members[group].append(subject)
    used = set()
    for pair in pairs:
        require(isinstance(pair, (tuple, list)) and len(pair) == 2, "Expected a pair")
        a, b = pair
        require(a != b and a in groups and b in groups and groups[a] == groups[b] and
                not used.intersection(pair), "Repeated, missing, or mismatched pair")
        used.update(pair)
    out = Counter(dict.fromkeys(("pairs", "insufficient_peers", "missing_pair",
                                  "both_prefer_one_target", "same_as_peer_preference",
                                  "peer_preference_tied", "opposite_to_peer_preference",
                                  "swap_wins", "raw_both", "adjusted_both",
                                  "gained_both", "lost_both"), 0))
    out["planned_pairs"] = len(pairs)
    points = Counter()
    for a, b in pairs:
        x, y = margin(a, a, b), margin(b, b, a)
        left, right = _vote(x), _vote(y)
        if left is None or right is None:
            out["missing_pair"] += 1
            continue
        others = [margin(h, a, b) for h in members[groups[a]] if h != a and h != b]
        valid = [d for d in others if _vote(d) is not None]
        if len(valid) < 2:
            out["insufficient_peers"] += 1
            continue
        baseline = mean(valid)
        u, v = x - baseline, y + baseline
        require(abs((x + y) - (u + v)) < 1e-12, "Exchange margin changed")
        out["pairs"] += 1
        out["swap_wins"] += x + y > TOLERANCE
        if left * right == -1:
            out["both_prefer_one_target"] += 1
            side = _sign(baseline)
            out["peer_preference_tied" if not side else
                "same_as_peer_preference" if left == side else "opposite_to_peer_preference"] += 1
        raw = left == right == 1
        adjusted = _sign(u) == _sign(v) == 1
        out["raw_both"] += raw
        out["adjusted_both"] += adjusted
        out["gained_both"] += adjusted and not raw
        out["lost_both"] += raw and not adjusted
        points["raw"] += 1 + (left + right) / 2
        points["adjusted"] += 1 + (_sign(u) + _sign(v)) / 2
    n = out["pairs"]
    require(n + out["insufficient_peers"] + out["missing_pair"] == len(pairs)
            and max(out["raw_both"], out["adjusted_both"]) <= out["swap_wins"],
            "Pair counts differ")
    return {**out, **{key + "_person_score": points[key]/(2*n) if n else None
                      for key in ("raw", "adjusted")}}


def repeated_matches(pairs):
    """Each pair supplies two equal-length series of own-minus-other margins.

    A single missing position or a tie prevents claims about consistent choices.
    Missing or tied positions remain in every planned denominator.
    """
    require(isinstance(pairs, (tuple, list)) and pairs, "No paired repeat data")
    repeats = None
    people = Counter(dict.fromkeys(("always_self", "always_peer", "mixed", "unresolved"), 0))
    pair_counts = Counter(dict.fromkeys(("both_always_self", "both_always_peer",
                                          "same_target_every_time", "unresolved", "mixed"), 0))
    unobserved = ties = 0
    for pair in pairs:
        require(isinstance(pair, (tuple, list)) and len(pair) == 2, "Expected two series")
        sides = []
        for series in pair:
            require(isinstance(series, (tuple, list)) and len(series) >= 2, "Repeat series required")
            if repeats is None:
                repeats = len(series)
            require(len(series) == repeats, "Mismatched repeat count")
            votes = [_vote(d) for d in series]
            unobserved += votes.count(None)
            ties += votes.count(0)
            label = ("unresolved" if None in votes or 0 in votes else
                     "mixed" if len(set(votes)) > 1 else "always_self" if votes[0] > 0 else "always_peer")
            people[label] += 1
            sides.append(label)
        label = ("unresolved" if "unresolved" in sides else "mixed" if "mixed" in sides else
                 "same_target_every_time" if sides[0] != sides[1] else "both_" + sides[0])
        pair_counts[label] += 1
    require(sum(people.values()) == 2 * len(pairs) and sum(pair_counts.values()) == len(pairs),
            "Repeat totals differ")
    return {"pairs": len(pairs), "people": 2 * len(pairs), "repeats": repeats,
            "missing_positions": unobserved, "tied_positions": ties,
            "by_person": dict(people), "by_pair": dict(pair_counts)}
