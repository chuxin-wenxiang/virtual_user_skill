"""Local paired analysis of a sealed memory study. No inference requests, repairs or external I/O."""
from collections import Counter, defaultdict
from itertools import product
from statistics import mean
import argparse
import json
from pathlib import Path

import contrast_diagnostics as cd
import evidence_trial as et
from evidence_trial import REPS, CHOICES, au, digest, vw, require
import memory_trial as mt
from memory_trial import ARMS, PAIRS
import paired_coverage as pc
import question_formats as qf
import transition_metrics as tm
import update_diagnostics as ud


METHOD = "memory-diagnostics-v1"
REPEATS = tuple(range(1,REPS+1))
CONTROLS = ud.CONTROLS
STATES = ("answered","abstained","invalid","missing")


def dataset(key, raw, saved, targets, prompts):
    """Private in-memory rows. A missing answer occupies its assigned position."""
    require(et.design(key)==mt.DESIGN, "Only the identical-history memory study is supported")
    pc._grid(key,raw,saved)
    qf.freeze(key,prompts)
    require(set(key["controls"])==set(targets) and
            all(t["direction"] in CHOICES and et.cp.meaningful(t["text"]) for t in targets.values()),
            "Incomplete outcome data")
    histories = defaultdict(dict)
    responses = {r["slot"]:r["answer"] for r in raw["responses"]}
    by_person = defaultdict(dict)
    for row in key["rows"]:
        p,arm,q,i,slot = (row[k] for k in ("person","arm","question","repeat","slot"))
        view = json.loads(prompts[slot].rsplit("\n",1)[-1])
        require(histories[p].setdefault(arm,view)==view and
                row["refs"]==[x["ref"] for name in ("tag_times","surveys","feedback") for x in view[name]],
                "Different history or reference catalogue")
        state = saved["states"][slot]
        answer = responses[slot] if state=="answered" else dict(direction=None,reason="",refs=[])
        by_person[p][q,arm,i] = dict(answer,state=state)

    data = {}
    for p,controls in sorted(key["controls"].items()):
        view = mt.check(histories[p])
        grades = [et.ab.segment(s["scores"][0]) for s in view["surveys"]]
        mode = max(reversed(grades),key=grades.count)
        require(controls==dict(previous=grades[-2],latest=grades[-1],mode=mode),
                "Control values do not match the visible history")
        last = au.date_value(view["surveys"][-1]["date"])
        older = {q["ref"] for q in view["feedback"] if au.date_value(q["date"])<last}
        later = targets[p]["text"]
        repeated = any(ud.canonical_text(e["text"])==ud.canonical_text(later) for e in view["feedback"])
        memory = mt.memory.from_view(view)
        data[p] = dict(**controls,always_promoter="promoter",industry=view["industry"],history=view,
                       truth=targets[p]["direction"],later=later,older_refs=older,repeated=repeated,
                       shift=tm.move(grades[-2],grades[-1]),answers=by_person[p],
                       specific_probes=bool(mt.memory.triggered(memory["episodes"])),
                       context=mt.memory.context_check(memory))
    return data


def attitude(data):
    if not data:
        return None
    panels, vectors = {}, {}
    for method in ARMS+CONTROLS:
        rows = [(d["latest"],d["truth"],ud.predictions(d,method)) for d in data.values()]
        panel = tm.paired(rows)
        panel["matches_latest"] = sum(y==last for last,_,answers in rows for y in answers)
        panel["matches_previous"] = sum(y==d["previous"] for d in data.values()
                                        for y in ud.predictions(d,method))
        if method in ARMS:
            counts = Counter(d["answers"]["Q2",method,i]["state"] for d in data.values() for i in REPEATS)
            require(panel["classified"]==counts["answered"],"Unpaired response state")
            panel["states"] = {k:counts[k] for k in STATES}
        panels[method] = panel
        vectors[method] = {p:ud.predictions(d,method).count(d["truth"])/REPS for p,d in data.items()}
    differences = et.contrast(vectors, PAIRS+tuple(product(ARMS,CONTROLS)))
    changes = {}
    for first,reference in PAIRS:
        change = ud.changes(data,first,reference)
        require(change["gain"]-change["loss"]==panels[first]["correct"]-panels[reference]["correct"],
                "Switch counts and accuracy disagree")
        changes[first+"-minus-"+reference] = change
    return dict(people=len(data),arms=panels,paired=differences,changes=changes)


def citations(data, question):
    out = {}
    for arm in ARMS:
        names = (*STATES,"any_quote","both_quotes","older_quote","recent_quote","tag","both_surveys",
                 "recent_survey","recent_quote_and_survey","older_survey","no_quote")
        counts = Counter(dict.fromkeys(names,0))
        for d in data.values():
            earlier,latest = [s["ref"] for s in d["history"]["surveys"][-2:]]
            for i in REPEATS:
                item = d["answers"][question,arm,i]
                counts[item["state"]] += 1
                if item["state"]!="answered":
                    continue
                refs = set(item["refs"])
                quotes = {r for r in refs if r.startswith("V")}
                old,new = bool(quotes & d["older_refs"]),bool(quotes-d["older_refs"])
                counts.update(dict(any_quote=old or new,no_quote=not quotes,both_quotes=old and new,
                                   older_quote=old,recent_quote=new,tag=any(r.startswith("T") for r in refs),
                                   older_survey=earlier in refs,recent_survey=latest in refs,
                                   both_surveys={earlier,latest}<=refs,recent_quote_and_survey=new and latest in refs))
        require(counts["no_quote"]+counts["any_quote"]==counts["answered"] and
                sum(counts[k] for k in STATES)==len(data)*REPS, "Unaccounted response positions")
        out[arm] = dict(counts)
    return out


def vocabulary(data, width):
    """Build the comparison pool once. Filtering rows later must not make a phrase unique."""
    fragments = mt.memory.eu.fragments
    tags, ownership, words = set(), Counter(), {}
    for p,d in data.items():
        words[p] = {q["ref"]:fragments(q["text"],width) for q in d["history"]["feedback"]}
        ownership.update(set().union(*words[p].values()))
        for t in d["history"]["tag_times"]:
            tags.update(fragments(t["tag"],width))
    banned = tags | {s for s,n in ownership.items() if n>1}
    return {p:{r:s-banned for r,s in phrases.items()} for p,phrases in words.items()}


def detail_flags(d, words, item, width):
    """Literal fragments must occur in cited text. Shared wording is not new information."""
    fragments = mt.memory.eu.fragments
    old = set().union(*(words[r] for r in d["older_refs"]))
    recent = set().union(*(s for r,s in words.items() if r not in d["older_refs"]))
    reason = fragments(item["reason"],width)
    cited = set().union(*(words[r] for r in set(item["refs"]) & words.keys()))
    exact = cited & reason
    old_hit = bool(exact & (old-recent))
    new_hit = bool(exact & (recent-old))
    return dict(available=bool(old|recent),old_available=bool(old-recent),new_available=bool(recent-old),
                any_cited=bool(exact),old_only_cited=old_hit,new_only_cited=new_hit,
                both_cited=old_hit and new_hit,shared_cited=bool(exact & old & recent),
                uncited_only=bool(reason & (old|recent)) and not exact,
                in_later=bool(exact & fragments(d["later"],width)),
                recent_in_later=bool(exact & (recent-old) & fragments(d["later"],width)),
                any_overlap=any(fragments(q["text"],width) & reason
                                for q in d["history"]["feedback"] if q["ref"] in item["refs"]))


def details(data, width=3, *, pool=None):
    if not data:
        return None
    words = vocabulary(pool if pool is not None else data,width)
    signals = ("any_cited","old_only_cited","new_only_cited","both_cited")
    vectors = {key:{arm:{} for arm in ARMS} for key in signals}
    out = {}
    for arm in ARMS:
        counts = Counter()
        for p,d in data.items():
            positions = [d["answers"]["Q3",arm,i] for i in REPEATS]
            flags = [detail_flags(d,words[p],a,width) for a in positions]
            counts.update(a["state"] for a in positions)
            for f in flags:
                counts.update(f)
            for key in signals:
                vectors[key][arm][p] = mean(int(f[key]) for f in flags)
        for state in STATES:
            counts.setdefault(state,0)
        require(counts["both_cited"]<=min(counts["new_only_cited"],counts["old_only_cited"])
                and counts["any_cited"]<=counts["any_overlap"]<=counts["answered"], "Impossible citation coverage")
        rates = vectors["any_cited"][arm]
        out[arm] = dict(counts,planned=len(data)*REPS,people_with_any=sum(x>0 for x in rates.values()),
                        people_all_repeats=sum(x==1 for x in rates.values()))
    return dict(people=len(data),vocabulary_people=len(words),width=width,arms=out,
                paired={k:et.contrast(v,PAIRS) for k,v in vectors.items()})


def streams(data):
    result = {}
    for p,d in data.items():
        words = {q["ref"]:cd.clean(q["text"]) for q in d["history"]["feedback"]}
        older = d["older_refs"]
        origin = {"older_quotes":[v for r,v in words.items() if r in older],
                  "new_quotes":[v for r,v in words.items() if r not in older],
                  "all_quotes":list(words.values())}
        values = {name:[group for _ in REPEATS] for name,group in origin.items()}
        for arm in ARMS:
            answers = [d["answers"]["Q3",arm,i] for i in REPEATS]
            values[arm] = [[cd.clean(a["reason"])] for a in answers]
            values["cited_"+arm] = [[s for ref,s in words.items() if ref in a["refs"]] for a in answers]
        result[p] = {"target":cd.clean(d["later"]),"streams":values}
    return result


def matching(data, seed, encode):
    """Hold pair membership fixed when checking sensitivity to repeated target text."""
    vectors = cd.vectorize(streams(data),encode)
    cited = tuple("cited_"+a for a in ARMS)
    methods = ARMS+ud.SOURCES+cited
    comparisons = PAIRS+tuple(zip(cited,ARMS,strict=True))+(("behavior","all_quotes"),)
    results = {}
    for label in ("same_grade","same_industry","same_visible_grade"):
        group = data
        if label=="same_visible_grade":
            group = {p:dict(d,truth=d["latest"]) for p,d in data.items()}
        pairs,peers = cd.pairing(group,seed,label!="same_industry")
        for remove,suffix in ((False,""),(True,"_without_repeats")):
            usable = {p for p,d in data.items() if not remove or not d["repeated"]}
            kept = [(a,b) for a,b in pairs if a in usable and b in usable]
            groups = {p:[q for q in peers[p] if q in usable] for p in sorted(usable)}
            result = cd.match({p:vectors[p] for p in sorted(usable)},kept,groups,
                              methods=methods,comparisons=comparisons)
            result.update(excluded_people=len(data)-len(usable),removed_pairs=len(pairs)-len(kept))
            results[label+suffix] = result
    return results


def analyze(key,raw,saved,targets,prompts,seed,encode=None):
    data = dataset(key,raw,saved,targets,prompts)
    base = et.summarize(key,raw,saved,targets,None)
    groups = ud.subsets(data)
    groups["with_probe"] = {p:d for p,d in data.items() if d["specific_probes"]}
    groups["without_probe"] = {p:d for p,d in data.items() if not d["specific_probes"]}
    groups["comparable_words"] = {p:d for p,d in data.items() if d["context"]=="similar"}
    accuracy = {k:attitude(v) for k,v in groups.items()}
    primary = details(data)
    refs = {q:citations(data,q) for q in et.QUESTIONS}
    for arm in ARMS:
        for q in et.QUESTIONS:
            require(refs[q][arm]["answered"]==base[q]["arms"][arm]["states"]["answered"],
                    "Incomplete citation analysis")
        require(accuracy["all"]["arms"][arm]["correct"]==base["Q2"]["arms"][arm]["correct"] and
                primary["arms"][arm]["answered"]==refs["Q3"][arm]["answered"],
                "Mismatched position counts")
    require(all(accuracy["all"]["paired"][k]==v for k,v in base["Q2"]["paired"].items()),
            "A paired contrast disagrees with the sealed report")
    return dict(method=METHOD,synthetic=key["synthetic"],manifest_sha256=digest(key),
                seal_sha256=digest(saved),targets_sha256=digest(targets),people=len(data),
                planned=len(key["rows"]),missing=list(saved["states"].values()).count("missing"),
                independent_semantic_review=False,service_calls=0,
                Q2=accuracy,visible=ud.visible_outcomes(data),citations=refs,
                format=qf.format_audit(key,raw,saved),cues=qf.review_cues(key,raw,saved),
                detail=primary,width_checks={str(w):details(data,w) for w in (2,4)},
                detail_subgroups={k:details(v,pool=data) for k,v in groups.items() if k!="all"},
                common=pc.describe(key,raw,saved),matching=matching(data,seed,encode) if encode else None)


def run(args):
    require(args.model_phases_ended, "Close all model work before opening held-out scores")
    folder = et.private(args.dir)
    path = folder/"answers-seal.private.json"
    for p in (args.spec,args.responses,path):
        et.checked_file(p)
    spec,raw,saved = map(au.read_object,(args.spec,args.responses,path))
    key = et.verify(folder,spec,args.profiles_dir,False)
    require(et.design(key)==mt.DESIGN and digest(key)==args.manifest_sha256
            and digest(saved)==args.seal_sha256,"Check both original study commitments")
    et.check_seal(key,raw,saved)
    prompts = et.read_prompts(folder,key)
    cd.verify_source_packet(folder,key,raw,saved,prompts)
    targets = et.outcomes(key,spec,args.profiles_dir,raw,saved)
    encode = None
    require(bool(args.encoder)==bool(args.encoder_sha256),"Supply the frozen encoder and digest together")
    if args.encoder:
        encode,_ = cd.offline_encoder(args.encoder,args.encoder_sha256)
    result = analyze(key,raw,saved,targets,prompts,spec["seed"],encode)
    result["encoder_sha256"] = args.encoder_sha256
    vw.save(folder/"memory-diagnostics.private.json",result)
    return {"people":result["people"],"missing":result["missing"],"service_calls":0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dir","spec","profiles-dir","responses"):
        parser.add_argument("--"+name,type=Path,required=True)
    for name in ("manifest-sha256","seal-sha256"):
        parser.add_argument("--"+name,required=True)
    parser.add_argument("--model-phases-ended",action="store_true")
    parser.add_argument("--encoder",type=Path)
    parser.add_argument("--encoder-sha256")
    try:
        print(json.dumps(run(parser.parse_args(argv))))
        return 0
    except (OSError,TypeError,KeyError,ValueError,IndexError,AttributeError,ImportError,RuntimeError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check local files and environment")


if __name__=="__main__":
    raise SystemExit(main())
