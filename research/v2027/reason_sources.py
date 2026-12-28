"""Does an existing explanation distinguish its own cited fields from a peer's?

Post-seal Q3 analysis. Supply the verified memory_diagnostics dataset and the
original local encoder. Only aggregate statistics leave the function. No
generation, review decisions, outcome-based pair selection, or file/network I/O.
"""
from collections import defaultdict
from statistics import mean

import memory_retention as mt
from memory_diagnostics import ARMS, PAIRS, REPEATS, cd, require


METRICS = ("reason_to_quote", "quote_to_later", "reason_to_later")


def _materials(data, peers, encode):
    """Use the selected quotation set of each specific answer, not the whole archive."""
    targets = {p: cd.clean(data[p]["later"]) for p in peers}
    texts = {t for t in targets.values() if t}
    rows = {}
    for p in sorted(peers):
        person = data[p]
        book = {q["ref"]: cd.clean(q["text"]) for q in person["history"]["feedback"]}
        require(len(book) == len(person["history"]["feedback"]), "Duplicate feedback key")
        for arm in ARMS:
            for i in REPEATS:
                item = person["answers"]["Q3", arm, i]
                refs = frozenset(item["refs"])
                words = refs.intersection(book)
                cited = [text for ref, text in book.items() if ref in words]
                body = cd.clean(item["reason"])
                if item["state"] != "answered" or not body or not cited or not all(cited):
                    continue
                texts.update([body, *cited])
                early = words.intersection(person["older_refs"])
                period = "early" if early == words else "mixed" if early else "recent"
                rows[p, arm, i] = (refs, words, period, body, cited)

    raw = encode(sorted(texts)) if texts else {}
    require(isinstance(raw, dict) and raw.keys() == texts, "Different texts returned by local encoder")
    vectors = {t: cd.norm(tuple(map(float, v))) for t, v in raw.items()}
    require(len({len(v) for v in vectors.values() if v is not None}) <= 1, "Vector shape differs")

    out = {}
    for key, (refs, words, period, body, cited) in rows.items():
        fields = [vectors[t] for t in cited]
        later = vectors.get(targets[key[0]])
        if None in (*fields, later, vectors[body]):
            continue
        quote = fields[0] if len(fields) == 1 else cd.norm(tuple(map(sum, zip(*fields, strict=True))))
        if quote is not None:
            out[key] = dict(refs=refs, words=words, period=period, quote=quote,
                            reason=vectors[body], later=later)
    return out


def _outcomes(own, peer):
    def wins(query, target):
        return cd.choice(cd.similarity(own[query], own[target]) - cd.similarity(own[query], peer[target]))
    return dict(reason_to_quote=wins("reason", "quote"),
                quote_to_later=wins("quote", "later"),
                reason_to_later=wins("reason", "later"))


def _average(sample):
    """Each participant has equal weight regardless of number of matches and usable rounds."""
    by_person = defaultdict(list)
    for (p, _, _), row in sample.items():
        by_person[p].append(row)
    return {name: mean(mean(v[name] for v in group) for group in by_person.values())
            if by_person else None for name in METRICS}


def _summarize(sample):
    people = {p for p, _, _ in sample}
    pairs = {(p, q, i) for p, q, i in sample if p < q}
    require(len(pairs)*2 == len(sample) and all((q, p, i) in sample for p, q, i in sample),
            "Need both sides of every comparison")
    first_two = [row for row in sample.values() if row["reason_to_quote"] == row["quote_to_later"] == 1]
    strict = {name: sum(v[name] == 1 for v in sample.values()) for name in METRICS}
    joint = {name: sum(sample[p, q, i][name] == sample[q, p, i][name] == 1
                       for p, q, i in pairs) for name in METRICS}
    return dict(people=len(people), positions=len({(p, i) for p, _, i in sample}),
                paired_rounds=len(pairs), directed=len(sample), score=_average(sample),
                strict=strict, both_strict=joint,
                first_two_strict=len(first_two),
                third_wins=sum(v["reason_to_later"] == 1 for v in first_two),
                third_ties=sum(v["reason_to_later"] == 0.5 for v in first_two),
                third_losses=sum(v["reason_to_later"] == 0 for v in first_two))


def _paired_change(before, after, same):
    left = {k: before[k] for k in sorted(same)}
    right = {k: after[k] for k in sorted(same)}
    a, b = _average(left), _average(right)
    return dict(people=len({k[0] for k in same}), paired_rounds=len(same)//2,
                before=a, after=b, delta={name: b[name]-a[name] if same else None for name in METRICS})


def analyze(data, keep, encode):
    """Same participants, arm, repeat, and comparison for all three columns."""
    require(isinstance(keep, (set, frozenset)) and keep and keep <= data.keys(), "Unknown subset")
    mt.mr.screen(data)
    peers = mt._peers(data, keep)
    planned = sum(map(len, peers.values()))*len(REPEATS)//2
    output = dict(eligible=len(keep), matched=len(peers), planned_pair_rounds=planned,
                  posthoc=True, semantic_grade=False, new_responses=0, arms={}, contrasts={})
    if not peers:
        return output
    views = _materials(data, peers, encode)
    measured = {}
    for arm in ARMS:
        sample = {}
        single = {}
        skipped = 0
        for p, others in sorted(peers.items()):
            for q in sorted(others):
                if q <= p:
                    continue
                for i in REPEATS:
                    a, b = views.get((p, arm, i)), views.get((q, arm, i))
                    if a is None or b is None:
                        skipped += 1
                        continue
                    sample[p, q, i] = _outcomes(a, b)
                    sample[q, p, i] = _outcomes(b, a)
                    if len(a["words"]) == len(b["words"]) == 1 and a["period"] == b["period"]:
                        single[p, q, i] = sample[p, q, i]
                        single[q, p, i] = sample[q, p, i]
        require(len(sample) == 2*(planned-skipped), "Unaccounted pair or round")
        measured[arm] = sample
        ranges = defaultdict(list)
        for person in sorted(peers):
            remaining = {k: v for k, v in sample.items() if person not in k[:2]}
            if remaining:
                for name, score in _average(remaining).items():
                    ranges[name].append(score)
        output["arms"][arm] = dict(skipped_pair_rounds=skipped, full=_summarize(sample),
                                  single_same_period=_summarize(single),
                                  leave_one_out={name: [min(v), max(v)] for name, v in ranges.items()})
    for new, old in PAIRS:
        a, b = measured[old], measured[new]
        shared = a.keys() & b.keys()
        result = {"available": _paired_change(a, b, shared)}
        for key in ("words", "refs"):
            fixed = {(p, q, i) for p, q, i in shared if all(
                views[k, old, i][key] == views[k, new, i][key] for k in (p, q))}
            require(all((q, p, i) in fixed for p, q, i in fixed), "Asymmetric fixed references")
            result[key] = _paired_change(a, b, fixed)
        output["contrasts"][new+"-minus-"+old] = result
    return output
