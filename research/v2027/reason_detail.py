"""Post-seal diagnostics on existing answers only. No generation or target-based extraction."""
from statistics import mean, median
import re

import memory_retention as mt
from memory_diagnostics import ARMS, REPEATS, cd, require


def _grams(s):
    # No fabricated bigrams across punctuation or whitespace.
    return {w[i:i+2] for w in re.findall(r"[a-zA-Z0-9\u4e00-\u9fff]+", s.casefold())
            for i in range(len(w)-1)}


def fragments(answer, quotes):
    """Diagnostic units, never returned to a participant or substituted for a prediction."""
    parts = [v.strip() for v in re.findall(r"[^。！？；\n]+[。！？；]*", answer) if v.strip()]
    require(quotes and parts, "Missing quoted field or explanation")
    source = set().union(*map(_grams,quotes))
    best = max(parts, key=lambda s:len(_grams(s)&source))
    return dict(original=[answer], cited=quotes, first=[parts[0]], last=[parts[-1]], overlap=[best])


def _score(data, peers, vectors, arm, multiple, omit=None):
    scores = {}
    count = matches = skipped = 0
    for p,others in sorted(peers.items()):
        if p==omit:
            continue
        per_person = []
        for j,repeat in enumerate(REPEATS):
            answer = data[p]["answers"]["Q3",arm,repeat]
            body, quotes = mt._views(data[p]["history"],answer)
            if not quotes or not body:
                continue
            if multiple and len(re.findall(r"[^。！？；\n]+",body))<2:
                continue
            v = {k:group[j] for k,group in vectors[p]["streams"].items() if k.startswith(arm+"_")}
            n = 0
            for q in others:
                if q==omit or p==q:
                    continue
                own,other = vectors[p]["target"],vectors[q]["target"]
                if None in (own,other,*v.values()):
                    skipped += 1
                    continue
                per_person.append({k[len(arm)+1:]:cd.choice(cd.similarity(z,own)-cd.similarity(z,other))
                                   for k,z in v.items()})
                n += 1
            count += int(n>0)
            matches += n
        if per_person:
            scores[p] = {k:mean(row[k] for row in per_person) for k in per_person[0]}
    result = dict(people=len(scores),positions=count,comparisons=matches,skipped=skipped)
    if scores:
        rows = list(scores.values())
        result["rate"] = {k:mean(s[k] for s in rows) for k in rows[0]}
        result["relative_to_original"] = {}
        for k in ("first","last","overlap","cited"):
            diffs = [s[k]-s["original"] for s in rows]
            result["relative_to_original"][k] = dict(difference=mean(diffs),
                 higher=sum(x>1e-12 for x in diffs), lower=sum(x< -1e-12 for x in diffs),
                 tied=sum(abs(x)<=1e-12 for x in diffs))
    return result


def _pairing_ranges(data, peers, vectors, arm):
    """Recompute first minus original over every largest pairing, with no person reused."""
    pairings = mt._disjoint_sets(peers)
    edges = {}
    deltas = []
    for pairs in pairings:
        weighted = 0.0
        people = 0
        for left,right in pairs:
            if (left,right) not in edges:
                sub = {left:[right], right:[left]}
                edges[left,right] = _score(data, sub, vectors, arm, False)
            edge = edges[left,right]
            if edge["people"]:
                weighted += edge["people"]*edge["relative_to_original"]["first"]["difference"]
                people += edge["people"]
        if people:
            diff = weighted/people
            deltas.append(diff if abs(diff)>1e-12 else 0.0)
    return dict(sets=len(pairings), pairs=len(pairings[0]) if pairings else 0,
                missing=len(pairings)-len(deltas), lower=sum(v<0 for v in deltas),
                tied=deltas.count(0.0), higher=sum(v>0 for v in deltas),
                low=min(deltas,default=None), high=max(deltas,default=None),
                median=median(deltas) if deltas else None)


def analyze(data, keep, encode, *, disjoint=False):
    """Same people, references and trials in each row. No fitted parameters or replacement answers."""
    require(isinstance(keep,(set,frozenset)) and keep and keep<=data.keys(),"Bad study subset")
    mt.mr.screen(data)
    peers = mt._peers(data,keep)
    output = dict(eligible=len(keep),matched=len(peers),pairs=sum(map(len,peers.values()))//2,
                  posthoc=True,semantic_grade=False,new_responses=0,arms={})
    if not peers:
        return output
    streams = {}
    sizes = {a:[] for a in ARMS}
    for p in sorted(peers):
        d = data[p]
        groups = {}
        for arm in ARMS:
            for i in REPEATS:
                item = d["answers"]["Q3",arm,i]
                body,quotes = mt._views(d["history"],item)
                units = fragments(body,quotes) if body and quotes else {}
                if units:
                    sizes[arm].append({key:sum(map(len,parts))for key,parts in units.items()})
                for key in ("original","cited","first","last","overlap"):
                    groups.setdefault(arm+"_"+key,[]).append(units.get(key,[]))
        streams[p] = dict(target=cd.clean(d["later"]),streams=groups)
    vec = cd.vectorize(streams,encode)
    for arm in ARMS:
        main = _score(data,peers,vec,arm,False)
        many = _score(data,peers,vec,arm,True)
        shifts = []
        for removed in sorted(peers):
            other = _score(data,peers,vec,arm,False,omit=removed)
            if other["people"]:
                shifts.append(other["relative_to_original"]["first"]["difference"])
        lengths = {k:median(r[k] for r in sizes[arm]) for k in sizes[arm][0]} if sizes[arm] else {}
        output["arms"][arm] = dict(paired=main,multi_sentence=many,median_characters=lengths,
                                    first_leave_one_out=[min(shifts),max(shifts)] if shifts else [])
        if disjoint:
            output["arms"][arm]["disjoint_first"] = _pairing_ranges(data,peers,vec,arm)
    return output
