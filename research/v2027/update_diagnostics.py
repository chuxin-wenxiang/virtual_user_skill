"""Aggregate sealed time contrasts locally. No grading, model API or study edits."""
from collections import Counter, defaultdict
from itertools import product
from pathlib import Path
from statistics import mean
import argparse
import hashlib
import json
import unicodedata

import contrast_diagnostics as cd
import evidence_trial as et
from evidence_trial import au, vw, require, digest, REPS, CHOICES
import history_update as hu
from history_update import ARMS, PAIRS
import paired_coverage as pc
import question_formats as qf
import transition_metrics as tm


METHOD = "update-diagnostics-v1"
REPEATS = tuple(range(1, REPS + 1))
CONTROLS = ("previous", "latest", "mode", "always_promoter")
SOURCES = ("older_quotes", "new_quotes", "all_quotes")
CITED = tuple("cited_"+arm for arm in ARMS)
MATCH_PAIRS = PAIRS + tuple(zip(CITED,ARMS,strict=True)) + (
    ("new_quotes","older_quotes"), ("full","all_quotes"), ("full","new_quotes"))


def canonical_text(text):
    return "".join(unicodedata.normalize("NFKC",cd.clean(text)).casefold().split())


def dataset(key,raw,saved,targets,prompts):
    """Project each sealed participant exactly once. Do not return this object to a caller's log."""
    require(et.design(key)==hu.DESIGN, "A survey update trial is required")
    pc._grid(key,raw,saved)
    qf.freeze(key,prompts)
    require(set(key["controls"])==set(targets) and
            all(t["direction"] in CHOICES and isinstance(t["text"],str) and et.cp.meaningful(t["text"])
                for t in targets.values()), "Invalid target set")
    views=defaultdict(dict)
    records=defaultdict(dict)
    answers={r["slot"]:r["answer"] for r in raw["responses"]}
    for row in key["rows"]:
        p,arm,q,i,slot=(row[k] for k in ("person","arm","question","repeat","slot"))
        prompt=prompts[slot]
        v=json.loads(prompt.rsplit("\n",1)[1])
        require(prompt==et.request(v,q,hu.DESIGN) and views[p].setdefault(arm,v)==v,
                "Views differ across questions or repetitions")
        require(row["refs"]==[r["ref"] for k in ("tag_times","surveys","feedback") for r in v[k]],
                "Wrong evidence catalog")
        state=saved["states"][slot]
        a=answers[slot] if state=="answered" else {"direction":None,"refs":[],"reason":""}
        records[p][q,arm,i]=dict(a,state=state)
    data={}
    for p,ctrl in sorted(key["controls"].items()):
        hu.check(views[p])
        a,b,c=[views[p][arm] for arm in ARMS]
        history=[et.ab.segment(t["scores"][0]) for t in c["surveys"]]
        counts=Counter(history)
        mode=next(h for h in reversed(history) if counts[h]==max(counts.values()))
        require(ctrl==dict(previous=history[-2],latest=history[-1],mode=mode), "Baseline history differs")
        later=targets[p]["text"]
        previous={v["ref"] for v in a["feedback"]}
        repeated=any(canonical_text(v["text"])==canonical_text(later) for v in c["feedback"])
        data[p]={**ctrl,"always_promoter":"promoter","industry":c["industry"],"truth":targets[p]["direction"],
                 "later":later,"repeated":repeated,"history":c,"older_refs":previous,
                 "answers":records[p],"shift":tm.move(ctrl["previous"],ctrl["latest"])}
    return data


def predictions(d,method):
    if method in CONTROLS:
        return [d[method]]*REPS
    return [d["answers"]["Q2",method,i]["direction"] for i in REPEATS]


def changes(data,first,reference):
    """Avoid counting a newly answered position as a changed classification."""
    counts=Counter(dict.fromkeys(("planned","both","first_only","reference_only","neither","gain",
                                   "loss","both_gain","both_loss","switched","towards_new","away_from_new",
                                   "prior_to_new","new_to_prior","paired_first_hits","paired_reference_hits"),0))
    for d in data.values():
        y=d["truth"]
        for new,base in zip(predictions(d,first),predictions(d,reference),strict=True):
            counts["planned"]+=1
            group=pc._group(new in CHOICES,base in CHOICES)
            counts[group]+=1
            counts["gain"]+=new==y and base!=y
            counts["loss"]+=new!=y and base==y
            if group!="both":
                continue
            counts["paired_first_hits"]+=new==y
            counts["paired_reference_hits"]+=base==y
            counts["both_gain"]+=new==y and base!=y
            counts["both_loss"]+=new!=y and base==y
            if new==base:
                continue
            counts["switched"]+=1
            counts["towards_new"]+=new==d["latest"]
            counts["away_from_new"]+=base==d["latest"]
            counts["prior_to_new"]+=base==d["previous"] and new==d["latest"]
            counts["new_to_prior"]+=new==d["previous"] and base==d["latest"]
    require(counts["planned"]==sum(counts[g] for g in pc.GROUPS)==len(data)*REPS,
            "Unpaired change counts")
    counts["shared_difference_pp"]=round(100*(counts["both_gain"]-counts["both_loss"])/counts["both"],4) if counts["both"] else None
    return dict(counts)


def attitude(data):
    if not data:
        return None
    panels,vectors={},{}
    for method in ARMS+CONTROLS:
        rows=[(d["latest"],d["truth"],predictions(d,method)) for d in data.values()]
        info=tm.paired(rows)
        info["matches_previous"]=sum(p==d["previous"] for d in data.values() for p in predictions(d,method))
        info["matches_latest"]=sum(p==d["latest"] for d in data.values() for p in predictions(d,method))
        panels[method]=info
        vectors[method]={p:predictions(d,method).count(d["truth"])/REPS for p,d in data.items()}
    paired=et.contrast(vectors,PAIRS+tuple(product(ARMS,CONTROLS)))
    comparison={}
    for first,ref in PAIRS:
        name=first+"-minus-"+ref
        comparison[name]=c=changes(data,first,ref)
        require(c["gain"]-c["loss"]==panels[first]["correct"]-panels[ref]["correct"],
                "Inconsistent gains and losses")
    return {"people":len(data),"arms":panels,"paired":paired,"changes":comparison}


def subsets(data):
    result={"all":data}
    for name in ("same","up","down"):
        result["visible_"+name]={p:v for p,v in data.items() if v["shift"]==name}
    result["visible_changed"]={p:v for p,v in data.items() if v["shift"]!="same"}
    for name,changed in (("target_changed",True),("target_stable",False)):
        result[name]={p:v for p,v in data.items() if (v["latest"]!=v["truth"])==changed}
    result["no_repeated_target"]={p:v for p,v in data.items() if not v["repeated"]}
    return result


def visible_outcomes(data):
    out={}
    for shift in ("up","down","same"):
        rows=[v for v in data.values() if v["shift"]==shift]
        out[shift]={"people":len(rows),"kept_latest":sum(v["truth"]==v["latest"] for v in rows),
                    "back_to_previous":sum(shift!="same" and v["truth"]==v["previous"] for v in rows),
                    "other":sum(v["truth"] not in (v["previous"],v["latest"]) for v in rows)}
    return out


def citations(data,question):
    result={}
    for arm in ARMS:
        counts=Counter(dict.fromkeys(("planned","answered","new_survey","previous_survey","both_surveys",
                                      "older_quote","new_quote","both_quotes","any_quote","tag","no_quote",
                                      "new_survey_and_quote","quote_only"),0))
        for d in data.values():
            history=d["history"]
            previous,newest=[v["ref"] for v in history["surveys"][-2:]]
            current={v["ref"] for v in history["feedback"]}-d["older_refs"]
            for i in REPEATS:
                counts["planned"]+=1
                ans=d["answers"][question,arm,i]
                if ans["state"]!="answered":
                    continue
                refs=set(ans["refs"])
                old,new=bool(d["older_refs"] & refs), bool(current & refs)
                counts["answered"]+=1
                counts["new_survey"]+=newest in refs
                counts["previous_survey"]+=previous in refs
                counts["both_surveys"]+={newest,previous}<=refs
                counts["older_quote"]+=old
                counts["new_quote"]+=new
                counts["both_quotes"]+=old and new
                counts["any_quote"]+=old or new
                counts["tag"]+=any(ref.startswith("T") for ref in refs)
                counts["no_quote"]+=not (old or new)
                counts["new_survey_and_quote"]+=newest in refs and new
                counts["quote_only"]+=all(ref.startswith("V") for ref in refs)
        require(counts["new_quote"]==0 or arm=="full","Cited future wording")
        require(counts["new_survey"]==0 or arm!="earlier","Cited future score")
        require(counts["any_quote"]+counts["no_quote"]==counts["answered"],"Uncounted citations")
        result[arm]=dict(counts)
    return result


def details(data,width):
    """Count exact fragments in cited feedback only, not semantic matches or human grades."""
    fragments=hu.update.fragments
    sector=defaultdict(Counter)
    tags=set()
    words={}
    for p,d in data.items():
        words[p]={r["ref"]:fragments(r["text"],width) for r in d["history"]["feedback"]}
        for t in d["history"]["tag_times"]:
            tags.update(fragments(t["tag"],width))
        sector[d["industry"]].update(set().union(*words[p].values()))
    labels=("planned","answered","cited_quote","has_specific_source","has_specific_cited_source",
            "any_overlap","cited_specific","old_specific","new_only_cited","new_only_uncited",
            "new_only_anywhere","new_only_available","later_has_new_only","new_only_cited_also_later")
    stats={a:Counter(dict.fromkeys(labels,0)) for a in ARMS}
    by_arm={a:{} for a in ARMS}
    for p,d in data.items():
        others={s for s,n in sector[d["industry"]].items() if n>1}
        old=set().union(*(words[p][r] for r in d["older_refs"]))
        clean={ref:parts-others-tags for ref,parts in words[p].items()}
        all_words=set().union(*clean.values())
        novel=all_words-old
        future=fragments(d["later"],width)
        for arm,counts in stats.items():
            successes=0
            for i in REPEATS:
                item=d["answers"]["Q3",arm,i]
                reason=fragments(item["reason"],width)
                cited=words[p].keys()&set(item["refs"])
                raw=set().union(*(words[p][ref] for ref in cited))
                specific=set().union(*(clean[ref] for ref in cited))
                allowed=set().union(*(clean[ref] for ref in (words[p].keys() if arm=="full" else d["older_refs"])))
                hit=reason & specific
                counts["planned"]+=1
                counts["answered"]+=item["state"]=="answered"
                counts["cited_quote"]+=bool(cited)
                counts["has_specific_source"]+=bool(allowed)
                counts["has_specific_cited_source"]+=bool(specific)
                counts["any_overlap"]+=bool(reason & raw)
                counts["cited_specific"]+=bool(hit)
                counts["old_specific"]+=bool(hit & old)
                counts["new_only_cited"]+=bool(hit & novel)
                counts["new_only_uncited"]+=bool(reason & novel) and not bool(hit & novel)
                counts["new_only_anywhere"]+=bool(reason & novel)
                counts["new_only_available"]+=bool(novel)
                counts["later_has_new_only"]+=bool(novel & future)
                counts["new_only_cited_also_later"]+=bool(hit & novel & future)
                successes+=bool(hit)
            by_arm[arm][p]=successes/REPS
    for arm,c in stats.items():
        require(c["new_only_cited"]==0 or arm=="full","Early answer credited with later evidence")
        require(c["new_only_cited"]+c["new_only_uncited"]==c["new_only_anywhere"],"Detail count mismatch")
        c["people_with_any"]=sum(v>0 for v in by_arm[arm].values())
        c["people_all_repeats"]=sum(v==1 for v in by_arm[arm].values())
    return {"width":width,"arms":{k:dict(v) for k,v in stats.items()},
            "industries_without_peers":sum(n==1 for n in Counter(d["industry"] for d in data.values()).values()),
            "paired":et.contrast(by_arm,PAIRS)}


def streams(data):
    result={}
    for p,d in data.items():
        words={q["ref"]:cd.clean(q["text"]) for q in d["history"]["feedback"]}
        old=d["older_refs"]
        groups={"older_quotes":[t for r,t in words.items() if r in old],
                "new_quotes":[t for r,t in words.items() if r not in old],
                "all_quotes":list(words.values())}
        values={name:[g for _ in REPEATS] for name,g in groups.items()}
        for arm in ARMS:
            ans=[d["answers"]["Q3",arm,i] for i in REPEATS]
            values[arm]=[[cd.clean(a["reason"])] for a in ans]
            values["cited_"+arm]=[[t for ref,t in words.items() if ref in a["refs"]] for a in ans]
        result[p]={"target":cd.clean(d["later"]),"streams":values}
    return result


def matching(data,seed,encode):
    """Always retain preassigned pairs. Drop the whole pair in the no-repeat sensitivity check."""
    vectors=cd.vectorize(streams(data),encode)
    results={}
    for same,label in ((True,"same_grade"),(False,"same_industry")):
        pairs,peers=cd.pairing(data,seed,same)
        for remove,suffix in ((False,""),(True,"_without_repeats")):
            usable={p for p,d in data.items() if not remove or not d["repeated"]}
            kept=[(a,b) for a,b in pairs if a in usable and b in usable]
            v={p:vectors[p] for p in sorted(usable)}
            groups={p:[r for r in peers[p] if r in usable] for p in v}
            result=cd.match(v,kept,groups,methods=ARMS+SOURCES+CITED,comparisons=MATCH_PAIRS)
            result.update(excluded_people=len(data)-len(usable),removed_pairs=len(pairs)-len(kept))
            results[label+suffix]=result
    return results


def analyze(key,raw,saved,targets,prompts,seed,encode=None):
    data=dataset(key,raw,saved,targets,prompts)
    base=et.summarize(key,raw,saved,targets,None)
    grouped={k:attitude(v) for k,v in subsets(data).items()}
    for k,v in base["Q2"]["paired"].items():
        require(grouped["all"]["paired"][k]==v,"Paired results changed")
    for arm in ARMS+CONTROLS[:3]:
        require(grouped["all"]["arms"][arm]["correct"]==base["Q2"]["arms"][arm]["correct"],
                "Disagreement with sealed counts")
    return {"method":METHOD,"protocol":key["protocol"],"design":key["design"],"synthetic":key["synthetic"],
            "manifest_sha256":digest(key),"seal_sha256":digest(saved),"target_sha256":digest(targets),
            "people":len(data),"planned":len(key["rows"]),"model_service_calls":0,
            "ratings_supplied":False,"supported_theme_score":None,"semantic_verification":None,
            "targets":dict(Counter(d["truth"] for d in data.values())),
            "target_repeats":sum(d["repeated"] for d in data.values()),
            "outcomes_by_visible_shift":visible_outcomes(data),"Q2":grouped,"coverage":pc.describe(key,raw,saved),
            "grade_cues":qf.review_cues(key,raw,saved),"citations":{q:citations(data,q) for q in et.QUESTIONS},
            "literal_details":{str(n):details(data,n) for n in (3,2,4)},
            "matching":matching(data,seed,encode) if encode else None}


def run(args):
    require(args.model_phases_ended, "End all responses before analyzing")
    folder=et.private(args.dir)
    files=(args.spec,args.responses,folder/"answers-seal.private.json")
    for file in files:
        et.checked_file(file)
    spec,raw,saved=map(au.read_object,files)
    key=et.verify(folder,spec,args.profiles_dir,False)
    require(et.design(key)==hu.DESIGN and digest(key)==args.manifest_sha256
            and digest(saved)==args.seal_sha256, "Wrong design, study or seal")
    pc._grid(key,raw,saved)
    prompts=et.read_prompts(folder,key)
    cd.verify_source_packet(folder,key,raw,saved,prompts)
    require(bool(args.encoder)==bool(args.encoder_sha256),"Local weights and matching digest required together")
    fn,versions=cd.offline_encoder(args.encoder,args.encoder_sha256) if args.encoder else (None,None)
    targets=et.outcomes(key,spec,args.profiles_dir,raw,saved)
    result=analyze(key,raw,saved,targets,prompts,spec["seed"],fn)
    paths=[Path(__file__),*(Path(m.__file__) for m in (cd,pc,tm,qf,cd.pb,cd.tb))]
    result.update(versions=versions,encoder_sha256=args.encoder_sha256,
                  analysis_code={f.name:hashlib.sha256(f.read_bytes()).hexdigest() for f in paths})
    vw.save(folder/"update-diagnostics.private.json",result)
    return {k:result[k] for k in ("people","planned","ratings_supplied","model_service_calls")}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    for opt in ("dir","spec","profiles-dir","responses"):
        parser.add_argument("--"+opt,type=Path,required=True)
    for opt in ("manifest-sha256","seal-sha256"):
        parser.add_argument("--"+opt,required=True)
    parser.add_argument("--model-phases-ended",action="store_true",required=True)
    parser.add_argument("--encoder",type=Path)
    parser.add_argument("--encoder-sha256")
    args=parser.parse_args(argv)
    try:
        print(json.dumps(run(args)))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,ImportError,RuntimeError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check the sealed inputs and local weights")


if __name__=="__main__":
    main()
