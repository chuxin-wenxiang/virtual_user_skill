"""Descriptive, offline comparisons of actual Q3 citations and their explanations.

Input is a verified memory_diagnostics.dataset after opening the original holdout.
The caller supplies a local encoder. Only aggregates are returned. No new requests,
new answers, human grades, new enrollment or changes to the original experiment.
"""
from statistics import mean

import memory_followup as mf
import memory_recheck as mr
from memory_diagnostics import ARMS, REPEATS, cd, require


def _views(history, item):
    """Use only the quoted fields actually selected, in catalogue order."""
    quotes = [cd.clean(x["text"]) for x in history["feedback"] if x["ref"] in item["refs"]]
    quotes = [x for x in quotes if x]
    text = cd.clean(item["reason"])
    return text, quotes


def _crop(text, n, edge):
    require(edge in ("start", "middle", "end") and 0 < n <= len(text), "Invalid excerpt")
    offset = {"start": 0, "middle": (len(text) - n) // 2, "end": len(text) - n}[edge]
    return text[offset:offset + n]


def _material(data):
    """No window uses target text to choose wording. Same length means Unicode characters."""
    rows = {}
    strings = set()
    for p, d in data.items():
        for arm in ARMS:
            for i in REPEATS:
                answer = d["answers"]["Q3", arm, i]
                body, quotes = _views(d["history"], answer)
                rows[p, arm, i] = ir = {}
                if not (body and quotes):
                    continue
                ir["both"] = (quotes, [body])
                if len(quotes) == 1:
                    quote = quotes[0]
                    ir["one"] = ([quote], [body])
                    if len(body) >= len(quote):
                        ir["one_no_longer"] = ([quote], [body])
                    n = min(len(quote), len(body))
                    for edge in ("start", "middle", "end"):
                        ir[edge] = ([_crop(quote, n, edge)], [_crop(body, n, edge)])
                for a, b in ir.values():
                    strings.update(a + b)
    return rows, strings


def _comparison(rows, vectors, peers, arm, mode):
    """Average comparisons within each person. Removing a person removes both roles."""
    units = {}
    missing = positions = trials = 0
    for p, others in sorted(peers.items()):
        values = []
        for i in REPEATS:
            fields = rows[p, arm, i].get(mode)
            if fields is None:
                continue
            positions += 1
            a, b = fields
            for q in sorted(others):
                own, other = vectors[p]["target"], vectors[q]["target"]
                usable = all(v is not None for v in (a, b, own, other))
                trials += 1
                if not usable:
                    missing += 1
                    continue
                values.append(tuple(cd.choice(cd.similarity(v, own) - cd.similarity(v, other))
                                    for v in (a, b)))
        if values:
            units[p] = tuple(mean(x) for x in zip(*values, strict=True))
    diffs = [b - a for a, b in units.values()]
    return dict(people=len(units), positions=positions, comparisons=trials, skipped=missing,
                source=mean(a for a, b in units.values()) if units else None,
                explanation=mean(b for a, b in units.values()) if units else None,
                difference=mean(diffs) if diffs else None,
                improved=sum(x > 1e-12 for x in diffs), tied=sum(abs(x) <= 1e-12 for x in diffs),
                lower=sum(x < -1e-12 for x in diffs))


def _exchange(rows, vectors, peers, arm):
    """Compare both correct links against swapped links on the same two responses."""
    skipped = same_round = 0
    source, explanation = [], []
    for p, others in sorted(peers.items()):
        for q in sorted(others):
            if p >= q:
                continue
            own, other = vectors[p]["target"], vectors[q]["target"]
            for i in REPEATS:
                left = rows[p, arm, i].get("both")
                right = rows[q, arm, i].get("both")
                same_round += 1
                if not left or not right or None in (own, other, *left, *right):
                    skipped += 1
                    continue
                for x, y, out in zip(left, right, (source, explanation), strict=True):
                    a = cd.similarity(x, own) - cd.similarity(x, other)
                    b = cd.similarity(y, other) - cd.similarity(y, own)
                    out.append((cd.choice(a + b), a > cd.EPS and b > cd.EPS))

    def totals(scores):
        return dict(wins=sum(s == 1 for s, _ in scores), ties=sum(s == 0.5 for s, _ in scores),
                    both_strict=sum(two for _, two in scores),
                    score=mean(s for s, _ in scores) if scores else None)

    return dict(planned=same_round, skipped=skipped, observed=len(source),
                source=totals(source), explanation=totals(explanation))


def _peers(data, keep):
    graph = mf._neighbors({p: data[p] for p in sorted(keep)})
    return {p: xs for p, xs in graph.items() if xs}


def _encode(data, encode):
    rows, strings = _material(data)
    targets = {p: cd.clean(d["later"]) for p, d in data.items()}
    strings.update(t for t in targets.values() if t)
    raw = encode(sorted(strings)) if strings else {}
    require(set(raw) == strings, "Local vectors do not match inputs")
    vectors = {t: cd.norm(tuple(map(float, v))) for t, v in raw.items()}
    require(len({len(v) for v in vectors.values() if v is not None}) <= 1, "Vector dimensions differ")

    def pooled(group):
        fields = [vectors[t] for t in group]
        if any(v is None for v in fields):
            return None
        if len(fields) == 1:
            return fields[0]
        return cd.norm(tuple(map(sum, zip(*fields, strict=True))))

    prepared = {
        key: {mode: (pooled(left), pooled(right)) for mode, (left, right) in record.items()}
        for key, record in rows.items()
    }
    return prepared, {p: dict(target=vectors.get(t)) for p, t in targets.items()}


def compare(data, keep, encode):
    """Take a pre-specified subset. Rebuild peers before testing each leave-one-person-out case."""
    require(isinstance(keep, (set, frozenset)) and keep and keep <= data.keys(),
            "Unknown study subset")
    mr.screen(data)
    peers = _peers(data, keep)
    result = dict(eligible=len(keep), matched=len(peers), pairs=sum(map(len, peers.values())) // 2,
                  posthoc=True, semantic_grade=False, arms={})
    if not peers:
        return result
    rows, vectors = _encode({p: data[p] for p in sorted(peers)}, encode)
    for arm in ARMS:
        output = {}
        for mode in ("both", "one", "one_no_longer", "start", "middle", "end"):
            output[mode] = _comparison(rows, vectors, peers, arm, mode)
        # Reuse prepared, normalized vectors. Outcomes and target text never decide eligibility.
        changes = []
        for p in sorted(peers):
            trimmed = _peers(data, keep - {p})
            test = _comparison(rows, vectors, trimmed, arm, "both")
            if test["difference"] is not None:
                changes.append(test["difference"])
        output["delete_one"] = dict(available=len(changes), low=min(changes, default=None),
                                   high=max(changes, default=None))
        output["exchange"] = _exchange(rows, vectors, peers, arm)
        result["arms"][arm] = output
    return result


def _disjoint_sets(peers):
    """All largest sets of non-overlapping edges for this small study.

    The search is exponential. Count the solutions before enumerating any.
    Never choose one by text, outcome or performance.
    """
    from functools import lru_cache

    require(len(peers) <= 16, "Exact pairing audit supports at most 16 people with peers")
    graph = {p: frozenset(others) for p, others in peers.items()}
    require(all(p not in others and all(p in graph.get(q, ()) for q in others)
                for p, others in graph.items()), "Expected reciprocal peer choices")

    def branches(pool):
        p = min(pool)
        rest = pool - {p}
        yield (), rest
        for q in sorted(rest & graph[p]):
            yield ((p, q),), rest - {q}

    @lru_cache(None)
    def optimum(pool):
        if not pool:
            return 0, 1
        best = total = 0
        for pair, rest in branches(pool):
            width, count = optimum(rest)
            width += len(pair)
            if width > best:
                best, total = width, 0
            if width == best:
                total += count
        return best, total

    def visit(pool):
        if not pool:
            yield ()
            return
        for pair, rest in branches(pool):
            if len(pair) + optimum(rest)[0] == optimum(pool)[0]:
                for tail in visit(rest):
                    yield pair + tail

    pool = frozenset(graph)
    size, count = optimum(pool)
    require(count <= 10000, "Too many optimal pairings for this exact audit")
    return tuple(visit(pool)) if size else ()


def disjoint(data, keep, encode):
    """Post-seal sensitivity only. Each person belongs to at most one pair in a set."""
    from statistics import median

    require(isinstance(keep, (set, frozenset)) and keep and keep <= data.keys(),
            "Unknown study subset")
    mr.screen(data)
    peers = _peers(data, keep)
    matchings = _disjoint_sets(peers)
    result = dict(eligible=len(keep), matched=len(peers), pairs_per_set=len(matchings[0]) if matchings else 0,
                  sets=len(matchings), posthoc=True, semantic_grade=False, arms={})
    if not matchings:
        return result
    rows, vectors = _encode({p: data[p] for p in sorted(peers)}, encode)
    edges = sorted(set().union(*matchings))
    for arm in ARMS:
        # Because nobody repeats within a matching, weighting edge means by
        # contributing people gives the same result as averaging by person.
        scores = {(p, q): _comparison(rows, vectors, {p: [q], q: [p]}, arm, "both") for p, q in edges}
        people, positions, skipped, diffs = [], [], [], []
        for matching in matchings:
            available = [scores[e] for e in matching if scores[e]["people"]]
            n = sum(v["people"] for v in available)
            people.append(n)
            positions.append(sum(scores[e]["positions"] for e in matching))
            skipped.append(sum(scores[e]["skipped"] for e in matching))
            if n:
                delta = sum(v["difference"] * v["people"] for v in available) / n
                diffs.append(0.0 if abs(delta) <= 1e-12 else delta)
        result["arms"][arm] = dict(
            people_range=[min(people), max(people)], positions_range=[min(positions), max(positions)],
            skipped_range=[min(skipped), max(skipped)], scored=len(diffs), missing=len(matchings) - len(diffs),
            low=min(diffs, default=None), median=median(diffs) if diffs else None,
            high=max(diffs, default=None), lower=sum(v < 0 for v in diffs),
            tied=diffs.count(0.0), higher=sum(v > 0 for v in diffs))
    return result
