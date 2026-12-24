"""Post-hoc aggregate checks for already opened v2027 studies, one panel at a time.

Use the matching frozen dataset reader after checking the seal, source bundle and
holdouts. These checks cannot grade answers or certify a reader's inputs. Nothing
individual, including a fragment, is returned. No model, service or file access.
"""
from collections import Counter
from itertools import product

from comparison import au, ab
import transition_metrics as tm


REPEATS = (1, 2, 3)
STATES = ("answered", "abstained", "invalid", "missing")


def _require(ok):
    if not ok:
        raise ValueError("Expected a complete, verified contrast with unambiguous surveys")


def _signals(person, arm):
    """Choose prompts for an interview without consulting the later outcome."""
    points = person["history"]["surveys"]
    times = [au.date_value(s["date"]) for s in points]
    _require(len(times) >= 2 and times == sorted(set(times)))
    cats = []
    for item in points:
        _require(len(item["scores"]) == 1)
        n = item["scores"][0]
        _require(type(n) is int and 0 <= n <= 10)
        cats.append(ab.segment(n))
    latest = cats[-1]
    _require(person["latest"] == latest and person["mode"] == max(reversed(cats), key=Counter(cats).get))
    _require(person.get("previous", cats[-2]) == cats[-2])
    flags = tm.flags(latest, person["mode"], cats[-2], len(set(cats)) > 1)
    _require(all(("Q2", arm, i) in person["answers"] for i in REPEATS))
    status = []
    for repeat in REPEATS:
        item = person["answers"]["Q2", arm, repeat]
        state = item["state"]
        _require(state in STATES and (item["direction"] in tm.CLASSES if state == "answered"
                                      else item["direction"] is None))
        status.append(state)
    flags.update(any_abstain="abstained" in status, all_abstain=status.count("abstained") == 3,
                 all_answered=status.count("answered") == 3, zero_valid="answered" not in status,
                 any_invalid="invalid" in status, any_missing="missing" in status)
    return flags


def workload(data, arm):
    """A person counts once, regardless of the number of responses or abstentions."""
    _require(data and arm in ("time", "text", "survey", "full"))
    signals = [_signals(d, arm) for d in data.values()]
    moves = [tm.move(d["latest"], d["truth"]) for d in data.values()]
    changed = len(moves) - moves.count("same")
    rows = {}
    for name in signals[0]:
        selected = [m for f, m in zip(signals, moves, strict=True) if f[name]]
        up, down = selected.count("up"), selected.count("down")
        rows[name] = {"reviewed": len(selected), "stable": selected.count("same"),
                      "changed": up + down, "up": up, "down": down, "missed": changed - up - down}
    return {"posthoc": True, "people": len(signals), "changed": changed,
            "up": moves.count("up"), "down": moves.count("down"), "rules": rows}


def detail_turnover(data, width=3):
    """Decompose B to C on the same person and repeat, never assume semantic loss."""
    import update_diagnostics as ud

    _require(data and type(width) is int and width in (2, 3, 4))

    def words(text):
        return ud.hu.update.fragments(text, width)

    parts = {}
    labels = set()
    sector = {}
    cues = Counter()
    needed = set(product(("Q3",), ud.ARMS, REPEATS)) | set(product(("Q2",), ("full",), REPEATS))
    for p, d in data.items():
        history = d["history"]
        _require(needed <= d["answers"].keys())
        parts[p] = {q["ref"]: words(q["text"]) for q in history["feedback"]}
        _require(len(parts[p]) == len(history["feedback"]) and d["older_refs"]
                 and d["older_refs"] < parts[p].keys())
        sector.setdefault(d["industry"], Counter()).update(set().union(*parts[p].values()))
        for quote in history["feedback"]:
            if quote["ref"] not in d["older_refs"]:
                cues["added"] += 1
                findings = ud.hu.update.signals(quote["text"])
                cues["any"] += bool(findings)
                cues.update(findings)
        for entry in history["tag_times"]:
            labels.update(words(entry["tag"]))

    cols = {(False, False): "neither", (True, False): "old", (False, True): "new", (True, True): "both"}
    matrix = {k: dict.fromkeys(cols.values(), 0) for k in ("none_before", "old_before")}
    by_person = Counter()
    common, same_word = 0, 0
    strata = {name: Counter() for name in ("all", "visible_changed", "visible_same", "later_changed", "later_same")}
    for p, d in data.items():
        shared = labels | {s for s, n in sector[d["industry"]].items() if n > 1}
        old = set().union(*(parts[p][ref] for ref in d["older_refs"]))
        added_refs = parts[p].keys() - d["older_refs"]
        all_parts = set().union(*parts[p].values()) - shared
        novel = all_parts - old
        change = 0
        used = referred = False
        record = Counter(people=1)

        def hits(arm, i):
            answer = d["answers"]["Q3", arm, i]
            _require(answer["state"] in STATES)
            if answer["state"] != "answered":
                _require(not answer["refs"] and not answer["reason"])
                return set()
            _require(answer["reason"].strip() and answer["refs"] and len(answer["refs"]) == len(set(answer["refs"])))
            references = {ref for ref in answer["refs"] if ref.startswith("V")}
            _require(references <= parts[p].keys())
            _require(arm == "full" or references <= d["older_refs"])
            cited = set().union(*(parts[p][ref] for ref in references))
            return (words(answer["reason"]) & cited) - shared

        for i in REPEATS:
            before, after = hits("survey", i), hits("full", i)
            cited_refs = set(d["answers"]["Q3","full",i]["refs"])
            refs = cited_refs & added_refs
            introduced = set().union(*(parts[p][ref] for ref in refs)) & novel
            prediction = d["answers"]["Q2","full",i]
            _require(prediction["state"] in STATES)
            abstained = prediction["state"] == "abstained"
            retained = bool(after & novel)
            _require(retained == bool(after - old) and (not retained or introduced))
            used |= retained
            referred |= bool(refs)
            record.update(planned=1, available=bool(novel), cited=bool(refs), any_novel_cited=bool(introduced),
                          hit=retained, hit_and_abstained=retained and abstained, abstained=abstained)
            record.update(cited_old=bool(cited_refs & d["older_refs"]), hit_old=bool(after & old),
                          earlier_detail_in_survey=bool(before))
            _require(before <= old)
            older, newer = bool(after & old), bool(after - old)
            matrix["old_before" if before else "none_before"][cols[older, newer]] += 1
            common += bool(before and after)
            same_word += bool(before & after)
            change += bool(after) - bool(before)
        by_person["gain" if change > 0 else "loss" if change < 0 else "even"] += 1
        record.update(people_used=used, people_cited=referred)
        _require(all(d[k] in tm.CLASSES for k in ("latest", "previous", "truth")))
        for group in ("all", "visible_changed" if d["previous"] != d["latest"] else "visible_same",
                      "later_changed" if d["truth"] != d["latest"] else "later_same"):
            strata[group].update(record)

    def total(*names):
        return sum(row[name] for row in matrix.values() for name in names)

    primary = ud.details(data, width)["arms"]
    _require(strata["all"] == strata["visible_changed"] + strata["visible_same"]
             and strata["all"] == strata["later_changed"] + strata["later_same"]
             and strata["all"]["hit_old"] == total("old", "both")
             and strata["all"]["hit"] == total("new", "both")
             and strata["all"]["available"] == primary["full"]["new_only_available"])
    _require(total(*cols.values()) == len(data)*len(REPEATS)
             and sum(matrix["old_before"].values()) == primary["survey"]["cited_specific"]
             and total("old", "new", "both") == primary["full"]["cited_specific"]
             and total("new", "both") == primary["full"]["new_only_cited"]
             and total("old", "both") == primary["full"]["old_specific"])
    return {"posthoc": True, "people": len(data), "width": width, "counts": matrix,
            "new_quote_cues": dict(cues), "both_have_detail": common, "with_identical_fragment": same_word,
            "subsets": {k: dict(v) if v else None for k, v in strata.items()},
            "people_by_change": {k: by_person[k] for k in ("gain", "even", "loss")}}
