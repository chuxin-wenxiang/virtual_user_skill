"""Post-seal sensitivity analysis only. No I/O or regrading of the original study.

Call with the complete memory_diagnostics.dataset and externally audited sets of
participant keys. No material from the holdout is used to infer source quality.
"""
from collections import Counter
from statistics import mean

import memory_diagnostics as md
from memory_diagnostics import ARMS, PAIRS, REPEATS, STATES, et, require


def reference_flags(data, checker=None):
    """Post hoc literal scope diagnostics. Keep the preregistered states untouched.

    Use the answer-level references of the short survey. The interview has
    narrower clause-specific lists. Neither check establishes semantic support.
    """
    if checker is None:
        from decision_review import survey_gaps as checker
    import re
    result = {}
    for p, d in data.items():
        timeline = [({s["ref"]}, set(s["scores"])) for s in d["history"]["surveys"]]
        for (q, arm, i), item in d["answers"].items():
            if item["state"] != "answered":
                continue
            flags = set()
            for part in re.split(r"[，；。！？\n]", item["reason"]):
                flags.update(checker(part, item["refs"], timeline, research=True))
            if flags:
                result[p, q, arm, i] = sorted(flags)
    return result


def screen(data, width=3):
    """One private locator per position. Signals identify review work, not semantic support."""
    require(data and type(width) is int and width in (2, 3, 4), "Check the trial and width")
    words = md.vocabulary(data, width)
    positions = {}
    for p, d in data.items():
        view = d["history"]
        surveys = {s["ref"]: s["scores"][0] for s in view["surveys"]}
        last = view["surveys"][-1]["ref"]
        recent = words[p].keys() - d["older_refs"]
        require(recent and d["older_refs"] and d["older_refs"] <= words[p].keys(),
                "Missing an evidence period")
        tags = {t["ref"] for t in view["tag_times"]}
        all_refs = surveys.keys() | words[p].keys() | tags
        expected = {(q, a, i) for q in ("Q2", "Q3") for a in ARMS for i in REPEATS}
        require(d["answers"].keys() == expected, "Incomplete grid")
        for (q, arm, i), item in d["answers"].items():
            status = item["state"]
            refs = set(item["refs"])
            done = status == "answered"
            require(status in STATES and refs <= all_refs and len(refs) == len(item["refs"])
                    and ((done and refs and item["reason"]) or
                         (not done and not refs and not item["reason"] and item["direction"] is None)),
                    "Unexpected normalized response")
            flags = dict(state=status)
            positions[p, q, arm, i] = flags
            if not done:
                continue
            cited = refs & words[p].keys()
            flags.update(no_quote=not cited, recent_quote=bool(cited & recent),
                         earlier_quote=bool(cited & d["older_refs"]))
            if q == "Q2":
                label = item["direction"]
                require(label in md.CHOICES, "Expected a known grade")
                flags.update(latest=label == d["latest"], hit=label == d["truth"],
                             no_latest_ref=last not in refs,
                             no_score_ref=not bool(refs & surveys.keys()),
                             no_same_grade_ref=not any(et.ab.segment(surveys[r]) == label
                                                       for r in refs & surveys.keys()))
            else:
                require(item["direction"] is None, "An explanation cannot carry a grade")
                f = md.detail_flags(d, words[p], item, width)
                flags.update(any_detail=f["any_cited"], earlier=f["old_only_cited"],
                             recent=f["new_only_cited"], both=f["both_cited"],
                             unlinked=f["uncited_only"], no_distinct=bool(cited) and not f["any_cited"],
                             later=f["in_later"])
    return positions


def repeat_detail(data, keep, width=3):
    """Distinguish switching sources from switching words in three answered short questions."""
    require(keep and set(keep) <= data.keys() and type(width) is int and width in (2, 3, 4),
            "Check the source cohort and fragment length")
    pool = md.vocabulary(data, width)
    arms = {}
    for arm in ARMS:
        tally = Counter(dict.fromkeys(("incomplete", "any_missing_detail", "common_wording",
                                       "separate_wording", "no_shared_opportunity"), 0))
        for p in sorted(keep):
            answers = [data[p]["answers"]["Q3", arm, i] for i in REPEATS]
            if not all(a["state"] == "answered" for a in answers):
                tally["incomplete"] += 1
                continue
            sources = [set(a["refs"]) & pool[p].keys() for a in answers]
            available = [set().union(*(pool[p][r] for r in refs)) for refs in sources]
            hits = [words & md.mt.memory.eu.fragments(a["reason"], width)
                    for words, a in zip(available, answers, strict=True)]
            if not all(hits):
                bucket = "any_missing_detail"
            elif set.intersection(*hits):
                bucket = "common_wording"
            elif set.intersection(*available):
                bucket = "separate_wording"
            else:
                bucket = "no_shared_opportunity"
            tally[bucket] += 1
        require(sum(tally.values()) == len(keep), "Repeated explanation counts differ")
        arms[arm] = dict(tally)
    return dict(people=len(keep), width=width, arms=arms)


def sensitivity(data, uncertain_source, incomplete_history, width=3):
    """Keep all three attempts per person. Freeze the phrase exclusion pool *before* slicing."""
    for excluded in (uncertain_source, incomplete_history):
        require(type(excluded) in (set, frozenset) and excluded <= data.keys(),
                "Unknown or unordered exclusion set")
    positions = screen(data, width)
    pool = md.vocabulary(data, width)
    subsets = {"original": set(data), "direct": data.keys() - uncertain_source,
               "intact": data.keys() - uncertain_source - incomplete_history}
    subsets["nonrepeat"] = {p for p in subsets["intact"] if not data[p]["repeated"]}

    def panel(people):
        if not people:
            return None
        changed = {p for p in people if data[p]["latest"] != data[p]["truth"]}
        result = dict(people=len(people), changed=len(changed), planned=len(people)*len(REPEATS),
                      persist_hits=(len(people)-len(changed))*len(REPEATS), arms={})
        rates = {k: {arm: {} for arm in ARMS}
                 for k in ("hit", "any_detail", "recent", "earlier", "both", "later")}
        opportunity = set()
        for p in people:
            old = set().union(*(pool[p][ref] for ref in data[p]["older_refs"]))
            new = set().union(*(s for ref, s in pool[p].items() if ref not in data[p]["older_refs"]))
            if old-new and new-old:
                opportunity.add(p)
        result["two_period_opportunities"] = len(opportunity)*len(REPEATS)
        for arm in ARMS:
            by_question = {}
            for q in ("Q2", "Q3"):
                counts = Counter(dict.fromkeys(STATES, 0))
                for p in sorted(people):
                    rows = [positions[p, q, arm, i] for i in REPEATS]
                    for r in rows:
                        counts[r["state"]] += 1
                        counts.update({k: int(v) for k, v in r.items() if k != "state"})
                        if q == "Q2" and p in changed:
                            counts["changed_" + r["state"]] += 1
                            counts["changed_hit"] += int(r.get("hit", False))
                    for metric in (("hit",) if q == "Q2" else tuple(k for k in rates if k != "hit")):
                        rates[metric][arm][p] = mean(int(r.get(metric, False)) for r in rows)
                    if q == "Q3":
                        # Same literal signal across attempts is stronger than three different hits.
                        repeated = Counter()
                        for i in REPEATS:
                            a = data[p]["answers"][q, arm, i]
                            cited = set().union(*(pool[p][r] for r in set(a["refs"]) & pool[p].keys()))
                            repeated.update(cited & md.mt.memory.eu.fragments(a["reason"], width))
                        counts["any_three_hits"] += int(rates["any_detail"][arm][p] == 1)
                        counts["same_three_hits"] += int(len(REPEATS) in repeated.values())
                require(sum(counts[k] for k in STATES) == result["planned"], "Unaccounted positions")
                by_question[q] = dict(counts)
            result["arms"][arm] = by_question
        result["paired"] = {k: et.contrast(r, PAIRS) for k, r in rates.items()}
        return result

    return {name: panel(people) for name, people in subsets.items()}
