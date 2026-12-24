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


def _citation_rows(data, width):
    """Keep the full cohort's vocabulary fixed across arms, periods and matched subsets."""
    words = md.vocabulary(data,width)
    result = {}
    for p,d in data.items():
        old = set(d["older_refs"])
        recent = set(words[p])-old
        require(old and old<=words[p].keys() and recent, "Expected two nonempty quote periods")
        rows = {}
        for arm,i in product(ARMS,REPEATS):
            item = d["answers"]["Q3",arm,i]
            require(item["state"] in md.STATES,"Unknown explanation state")
            if item["state"]!="answered":
                rows[arm,i] = None
                continue
            refs = set(item["refs"])
            require(all(ref in words[p] for ref in refs if ref.startswith("V")), "Unknown quote")
            flags = md.detail_flags(d,words[p],item,width)
            rows[arm,i] = {"refs":refs, "early":(refs&old, flags["old_only_cited"]),
                           "recent":(refs&recent, flags["new_only_cited"])}
        result[p] = rows
    return result


def _paths(rows, before, after, period, pairs):
    groups = ("neither","added","dropped","same","different","unpaired")
    table = {g:Counter() for g in groups}
    for cases in rows.values():
        contributed = set()
        gains = set()
        for i,j in pairs:
            a,b = cases[before,i],cases[after,j]
            left,x = a[period] if a else (set(),False)
            right,y = b[period] if b else (set(),False)
            if not a or not b:
                group = "unpaired"
            elif left and right:
                group = "same" if left==right else "different"
            elif left or right:
                group = "added" if right else "dropped"
            else:
                group = "neither"
            bucket = table[group]
            contributed.add(group)
            bucket.update(positions=1,before_hits=int(x),after_hits=int(y))
            if group=="unpaired":
                continue  # Track available hits for the total, never as a switch.
            bucket.update(gains=int(y and not x),losses=int(x and not y))
            if y and not x:
                gains.add(group)
            if group=="same" and a["refs"]==b["refs"]:
                bucket.update(identical_refs=1,identical_before=int(x),identical_after=int(y))
        for group in contributed:
            table[group]["people"] += 1
        for group in gains:
            table[group]["people_gaining"] += 1
    result = {}
    for group,c in table.items():
        keys = ["positions","people","before_hits","after_hits"]
        if group!="unpaired":
            keys += ["gains","losses","people_gaining"]
            require(c["after_hits"]-c["before_hits"]==c["gains"]-c["losses"],
                    "Period hits do not match paired changes")
        if group=="same":
            keys += ["identical_refs","identical_before","identical_after"]
        result[group] = {k:c[k] for k in keys}
    require(sum(g["positions"] for g in result.values())==len(rows)*len(pairs),
            "Not all citation comparisons were classified")
    return result


def citation_paths(data, width=3, *, all_rounds=False):
    """Separate changes in cited fields from literal detail on common fields.

    This is a descriptive partition of verified Q3 responses. No source is assigned
    at random. All cross-round pairings reuse responses from the same person.
    """
    require(data and type(width) is int and width in (2,3,4) and type(all_rounds) is bool,
            "Use a verified memory dataset, a supported width and a Boolean pairing option")
    rows = _citation_rows(data,width)
    pairs = tuple(product(REPEATS,repeat=2)) if all_rounds else tuple((i,i) for i in REPEATS)
    result = {a+"-minus-"+b:{side:_paths(rows,b,a,side,pairs) for side in ("early","recent")}
              for a,b in PAIRS}
    return dict(people=len(rows),width=width,all_rounds=all_rounds,
                comparisons_per_person=len(pairs),paired=result)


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
