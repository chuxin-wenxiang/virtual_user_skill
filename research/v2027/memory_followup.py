"""Exploratory checks after a memory trial. Operates on a verified, opened md.dataset only.

No model calls, file access, individual results, or changes to primary scoring.
"""
from collections import Counter, defaultdict
from itertools import combinations, product
from statistics import mean

import memory_diagnostics as md
from memory_diagnostics import ARMS, PAIRS, REPEATS, cd, require


def disposition(f):
    """Classify period-specific hits. A hit shared across dates never breaks a tie."""
    if f["both_cited"]:
        return "both"
    if f["old_only_cited"]:
        return "early"
    if f["new_only_cited"]:
        return "recent"
    return "shared" if f["shared_cited"] else "none"


def _comparison(flags, first, second, pairs):
    """Count switches only where both explanations were returned and valid."""
    counts = Counter()
    transitions = Counter()
    per_person = []
    for rows in flags.values():
        diffs = []
        for i,j in pairs:
            before, after = rows[first,i], rows[second,j]
            counts["planned"] += 1
            if before is None or after is None:
                counts["unpaired"] += 1
                continue
            counts["answered"] += 1
            transitions[disposition(before)+"_to_"+disposition(after)] += 1
            for feature in ("any_cited","old_only_cited","new_only_cited","both_cited"):
                delta = int(after[feature])-int(before[feature])
                if delta:
                    counts[feature+("_gain" if delta>0 else "_loss")] += 1
            diffs.append(int(after["any_cited"])-int(before["any_cited"]))
            swap = (before["old_only_cited"] and not before["new_only_cited"] and
                    after["new_only_cited"] and not after["old_only_cited"])
            reverse = (before["new_only_cited"] and not before["old_only_cited"] and
                       after["old_only_cited"] and not after["new_only_cited"])
            counts["early_recent_switches"] += int(swap or reverse)
        if diffs:
            per_person.append(mean(diffs))
    require(sum(transitions.values())==counts["answered"]==counts["planned"]-counts["unpaired"] and
            counts["early_recent_switches"]==transitions["early_to_recent"]+transitions["recent_to_early"],
            "Unaccounted period switches")
    n = counts["answered"]
    return {"planned":counts["planned"], "answered":n, "unpaired":counts["unpaired"],
            "people":len(per_person), "transitions":dict(transitions), "switches":counts["early_recent_switches"],
            "switch_rate":counts["early_recent_switches"]/n if n else None,
            "any_change":mean(per_person) if per_person else None,
            "change_counts":{key:{k:counts[key+"_"+k] for k in ("gain","loss")}
                             for key in ("any_cited","old_only_cited","new_only_cited","both_cited")}}


def turnover(data, width=3):
    """Compare paired rotations and the three unordered pairs of repeats within each arm."""
    require(data and type(width) is int and width in (2,3,4),"Expected an opened memory trial")
    words = md.vocabulary(data,width)
    flags = {}
    for p,d in data.items():
        out = {}
        for arm,i in product(ARMS, REPEATS):
            answer = d["answers"]["Q3",arm,i]
            require(answer["state"] in md.STATES,"Unknown explanation state")
            out[arm,i] = (md.detail_flags(d,words[p],answer,width)
                          if answer["state"]=="answered" else None)
        flags[p] = out
    within = tuple(combinations(REPEATS,2))
    matched = tuple((i,i) for i in REPEATS)
    return {"width":width, "people":len(data),
            "within":{arm:_comparison(flags,arm,arm,within) for arm in ARMS},
            "paired":{a+"-minus-"+b:_comparison(flags,b,a,matched) for a,b in PAIRS}}


def _neighbors(data):
    signatures = {}
    for person,d in data.items():
        history = d["history"]
        score, = history["surveys"][-1]["scores"]
        require(type(score) is int and 0<=score<=10, "Unknown latest score")
        signatures[person] = (history["industry"],score,{t["tag"] for t in history["tag_times"]})
    peers = defaultdict(list)
    for p,q in combinations(sorted(data),2):
        s,x,tags = signatures[p]
        sector,y,others = signatures[q]
        if sector==s and x==y and tags & others:
            peers[p].append(q)
            peers[q].append(p)
    return peers


def retrieval(data, encode):
    """Same industry, same visible score and a common label. Equal weight per eligible person."""
    original = _neighbors(data)
    vectors = cd.vectorize(md.streams(data),encode)
    result = {}
    for remove,prefix in ((False,"all_"),(True,"without_repeats_")):
        keep = {p for p in original if not remove or not data[p]["repeated"]}
        peers = {p:[q for q in original[p] if q in keep] for p in sorted(keep)}
        peers = {p:v for p,v in peers.items() if v}
        for target in ("older_quotes","new_quotes","all_quotes","later"):
            standards = {p:vectors[p]["target"] if target=="later" else vectors[p]["streams"][target][0]
                         for p in peers}
            methods = {}
            for arm in ARMS:
                scores = []
                missing = 0
                for p,others in peers.items():
                    comparisons = []
                    for vector,q in product(vectors[p]["streams"][arm],others):
                        own = cd.similarity(vector,standards[p])
                        other = cd.similarity(vector,standards[q])
                        absent = own is None or other is None
                        missing += int(absent)
                        comparisons.append(cd.choice(None if absent else own-other))
                    scores.append(mean(comparisons))
                methods[arm] = {"people":len(scores),"pairs":sum(map(len,peers.values()))//2,
                                "missing":missing,"score":mean(scores) if scores else None}
            result[prefix+target] = methods
    return result


def analyze(data, encode=None):
    """Use only after checking the study, source packet, receipt seal, and local outcomes."""
    return {"exploratory":True, "people":len(data), "service_calls":0,
            "turnover":{str(w):turnover(data,w) for w in (2,3,4)},
            "peers":retrieval(data,encode) if encode else None}
