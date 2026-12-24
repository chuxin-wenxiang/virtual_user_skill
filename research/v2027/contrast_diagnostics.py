"""Descriptive, offline-only diagnostics for a sealed evidence contrast.

Inputs are local study files. This module does not generate responses, identify
people, supply a human score, or modify the original study or the model cache.
"""
from collections import Counter, defaultdict
import argparse
import hashlib
from itertools import product
import json
from math import isfinite, sqrt
from pathlib import Path
from statistics import mean

import evidence_trial as et
from evidence_trial import ARMS, PAIRS, REPS, CHOICES, au, vw, digest, require
import pair_backtest as pb
import source_registry as sr
import topic_backtest as tb
import transition_metrics as tm


METHOD = "contrast-diagnostics-v1"
EPS = 1e-6
REPEATS = tuple(range(1, REPS + 1))
CONTROLS = ("latest", "mode", "always_promoter")
HISTORIES = ("all_tags", "all_quotes", "recent_quotes")
METHODS = ARMS + HISTORIES
ATTITUDE_CONTRASTS = PAIRS + tuple(product(ARMS, CONTROLS))


def dataset(key, raw, saved, targets, prompts):
    """Make missingness explicit, verify the entire paired grid, and drop unneeded data."""
    et.check_seal(key, raw, saved)
    require(not et.design(key), "Use update_diagnostics for the time comparison")
    people = sorted(key["controls"])
    require(people and set(targets) == set(people)
            and all(t["direction"] in CHOICES and isinstance(t["text"], str) for t in targets.values()),
            "Invalid or incomplete targets")
    require(set(prompts) == set(saved["states"]), "Unmatched prompts")
    views, records, cells = {}, defaultdict(dict), set()
    supplied = {r["slot"]: r["answer"] for r in raw["responses"]}
    for row in key["rows"]:
        person, arm, q, rep, slot = (row[k] for k in ("person", "arm", "question", "repeat", "slot"))
        cell = (person, q, arm, rep)
        require(cell not in cells, "Duplicate study position")
        cells.add(cell)
        prompt = prompts[slot]
        require(vw.text_digest(prompt) == row["prompt_sha256"], "Prompt changed")
        view = json.loads(prompt.rsplit("\n", 1)[1])
        require(et.request(view, q) == prompt, "Question or prompt changed")
        if (person, arm) in views:
            require(view == views[person, arm], "History changed across repeats")
        views[person, arm] = view
        state = saved["states"][slot]
        answer = supplied[slot] if state == "answered" else None
        records[person][q, arm, rep] = {
            "state": state, "direction": answer["direction"] if answer else None,
            "reason": answer["reason"] if answer else "", "refs": answer["refs"] if answer else []}
    require(cells == set(product(people, et.QUESTIONS, ARMS, REPEATS)), "Incomplete paired grid")
    data = {}
    for person in people:
        a, b, c = (views[person, arm] for arm in ARMS)
        require(set(a) == {"industry", "tag_times"} and
                set(b) == set(c) == set(a) | {"surveys", "feedback"} and
                b == dict(a, surveys=c["surveys"],
                          feedback=[{"ref": v["ref"], "date": v["date"]} for v in c["feedback"]])
                and c["industry"] == a["industry"] and c["tag_times"] == a["tag_times"],
                "Unmatched history projections")
        trail = [et.ab.segment(v["scores"][0]) if len(v["scores"]) == 1 else "unknown" for v in c["surveys"]]
        changes = any(x in CHOICES and y in CHOICES and x != y for x, y in zip(trail, trail[1:]))
        ctrl = key["controls"][person]
        require(trail and ctrl["latest"] == trail[-1], "Inconsistent last-known category")
        watch = (trail[-1] in ("passive", "detractor")) or changes
        data[person] = {
            **ctrl, "industry": c["industry"], "truth": targets[person]["direction"],
            "later": targets[person]["text"], "watch": watch, "history": c,
            "answers": records[person]}
    return data


def attendance(data, question):
    blocks = [tuple(v["answers"][question, arm, rep]["state"] for arm in ARMS)
              for v in data.values() for rep in REPEATS]
    return {"blocks": len(blocks), "all_three_returned": sum("missing" not in b for b in blocks),
            "all_three_answered": sum(b.count("answered") == 3 for b in blocks),
            "states": {a: dict(Counter(b[i] for b in blocks)) for i, a in enumerate(ARMS)}}


def attitude(data):
    """Person-paired, including abstentions. No inference if a class is absent."""
    if not data:
        return {"people": 0}
    methods, vectors = {}, {}
    for arm in ARMS + CONTROLS:
        rows, scores = [], {}
        for person, v in sorted(data.items()):
            if arm in ARMS:
                attempts = [v["answers"]["Q2", arm, rep]["direction"] for rep in REPEATS]
            else:
                attempts = ["promoter" if arm == "always_promoter" else v[arm]] * REPS
            rows.append((v["latest"], v["truth"], attempts))
            scores[person] = attempts.count(v["truth"]) / REPS
        methods[arm] = tm.paired(rows)
        if arm in CONTROLS:
            for field in ("compared_repeats", "unanimous", "unanimous_wrong"):
                methods[arm][field] = None
        vectors[arm] = scores
    paired = et.contrast(vectors, ATTITUDE_CONTRASTS)
    shifts = methods["latest"]["changed_people"]
    return {"people": len(data), "changed_people": shifts, "sparse_change": shifts < 5,
            "methods": methods, "paired": paired}


def clean(s):
    return tb.clean(s).strip()


def source_texts(data):
    streams = {}
    for p, v in sorted(data.items()):
        history = v["history"]
        recent = max(item["date"] for item in history["feedback"])
        fixed = {
            "all_tags": [clean(item["tag"]) for item in history["tag_times"]
                         for _ in range(item["timestamps"])],
            "all_quotes": [clean(item["text"]) for item in history["feedback"]],
            "recent_quotes": [clean(item["text"]) for item in history["feedback"] if item["date"] == recent]}
        texts = {k: [values for _ in REPEATS] for k, values in fixed.items()}
        for arm in ARMS:
            texts[arm] = [[clean(v["answers"]["Q3",arm,rep]["reason"])] for rep in REPEATS]
        streams[p] = {"target": clean(v["later"]), "streams": texts}
    return streams


def topics(streams):
    """OR overlap with a fixed topic lexicon. A hit cannot establish supported reasoning."""
    target = {p: sr.topics(s["target"]) for p, s in streams.items()}
    out = {}
    for method in METHODS:
        seen = hit = possible = 0
        for person, s in streams.items():
            for group in s["streams"][method]:
                selected = set().union(*(sr.topics(t) for t in group))
                seen += bool(selected)
                hit += bool(selected & target[person])
                possible += len(selected)
        out[method] = {"positions": len(streams)*REPS, "overlap": hit, "topic_detected": seen,
                       "mean_topics": possible/(len(streams)*REPS)}
    return {"topic_count": len(sr.TOPICS), "people_with_target_topic": sum(map(bool, target.values())),
            "methods": out}


def pairing(data, seed, same_class=True):
    groups = defaultdict(list)
    for person, v in data.items():
        groups[v["industry"], v["truth"] if same_class else ""].append(person)
    pairs, peers = [], {}
    for _, ids in sorted(groups.items()):
        ids.sort(key=lambda person: digest([seed, "pair", person]))
        pairs.extend(zip(ids[::2], ids[1::2]))
        for p in ids:
            peers[p] = [other for other in ids if other != p]
    return pairs, peers


def norm(values):
    require(values and all(isfinite(v) for v in values), "Invalid embedding")
    size = sqrt(sum(x*x for x in values))
    return tuple(x / size for x in values) if size else None


def similarity(v, w):
    return None if v is None or w is None else sum(a*b for a,b in zip(v,w,strict=True))


def vectorize(streams, encode):
    # One deterministic, sorted batch. Only strings that are nonempty after cleaning.
    texts = {t for s in streams.values() for groups in s["streams"].values()
             for group in groups for t in group if t}
    texts.update(s["target"] for s in streams.values() if s["target"])
    raw = encode(sorted(texts)) if texts else {}
    require(set(raw) == texts, "Embedding inputs and results differ")
    vecs = {t: norm(tuple(map(float,v))) for t, v in raw.items()}
    require(len({len(v) for v in vecs.values() if v is not None}) <= 1, "Embedding shape differs")

    def combine(group):
        vectors = [vecs[t] for t in group if t and vecs[t] is not None]
        if not vectors:
            return None
        if len(vectors) == 1:
            return vectors[0]
        return norm(tuple(map(sum,zip(*vectors,strict=True))))

    return {p: {"target": vecs.get(s["target"]),
                "streams": {k: [combine(group) for group in groups] for k, groups in s["streams"].items()}}
            for p,s in streams.items()}


def choice(delta):
    return 0.5 if delta is None or abs(delta) <= EPS else float(delta > 0)


def match(vectors, pairs, peers, *, methods=METHODS, comparisons=None):
    """Direct comparisons, whole-pair exchange and joint successes have distinct denominators."""
    require(set(vectors)==set(peers), "Missing peer list")
    used = [p for pair in pairs for p in pair]
    require(all(len(pair)==2 for pair in pairs) and len(used)==len(set(used)) and
            set(used)<=set(vectors) and all(b in peers[a] and a in peers[b] for a,b in pairs),
            "Invalid or repeated member in pairing")
    for p,others in peers.items():
        require(p not in others and len(others)==len(set(others)) and
                all(q in peers and p in peers[q] for q in others), "Asymmetric peer list")
    out, effects, joint_effects = {}, {}, {}
    require(methods and len(set(methods)) == len(methods) and
            all(all(k in v["streams"] and len(v["streams"][k]) == REPS for k in methods)
                for v in vectors.values()), "Incomplete paired streams")
    for method in methods:
        cache = {}
        def margin(x,y,i):
            if (x,y,i) not in cache:
                v = vectors[x]["streams"][method][i]
                own, other = (similarity(v, vectors[p]["target"]) for p in (x,y))
                cache[x,y,i] = None if own is None or other is None else own-other
            return cache[x,y,i]

        wins = ties = losses = missing = swapped_missing = both = both_available = 0
        swap_wins = swap_ties = both_lose = 0
        score, swap, joint = [], [], []
        for a,b in pairs:
            first = [margin(a,b,i) for i in range(REPS)]
            second = [margin(b,a,i) for i in range(REPS)]
            decisions = [choice(d) for d in first+second]
            wins += decisions.count(1)
            losses += decisions.count(0)
            ties += decisions.count(0.5)
            missing += sum(v is None for v in first+second)
            score.append(mean(decisions))
            swapped = []
            strictly_both = 0
            for x,y in zip(first,second,strict=True):
                if x is None or y is None:
                    swapped_missing += 1
                    swapped.append(0.5)
                else:
                    result = choice(x+y)
                    swapped.append(result)
                    swap_wins += result == 1
                    swap_ties += result == 0.5
                    both_available += 1
                    strictly_both += x > EPS and y > EPS
                    both_lose += x < -EPS and y < -EPS
            both += strictly_both
            joint.append(strictly_both/REPS)
            swap.append(mean(swapped))
        eligible = [mean([mean(choice(margin(p,other,i)) for i in range(REPS)) for other in others])
                    for p,others in peers.items() if others]
        n = len(pairs)*REPS
        require(n == both_available + swapped_missing and wins+ties+losses == 2*n
                and both<=swap_wins and swap_wins+swap_ties+both_lose<=both_available,
                "Pair totals differ")
        out[method] = {"person_repeat_wins": wins, "ties_including_missing": ties,
                       "person_repeat_losses": losses, "missing_comparisons": missing,
                       "score": mean(score) if score else None, "descriptive_ci95_pct": et.interval(score),
                       "swap_score": mean(swap) if swap else None, "swap_missing": swapped_missing,
                       "swap_strict_wins": swap_wins, "swap_observed_ties": swap_ties,
                       "swap_wins_without_two_winners": swap_wins-both, "both_strict_losses": both_lose,
                       "pair_repeats": n, "both_strict_wins": both, "both_observed": both_available,
                       "both_win_planned_rate": mean(joint) if joint else None,
                       "all_peer_people": len(eligible), "all_peer_score": mean(eligible) if eligible else None}
        effects[method] = dict(enumerate(score))
        joint_effects[method] = dict(enumerate(joint))
    contrasts = PAIRS + tuple(("text", b) for b in HISTORIES) if comparisons is None else comparisons
    require(all(a in effects and b in effects for a,b in contrasts), "Unknown comparison method")
    return {"pairs": len(pairs), "unpaired_people": len(vectors)-2*len(pairs), "methods": out,
            "paired": et.contrast(effects, contrasts) if pairs else None,
            "both_win_paired": et.contrast(joint_effects, contrasts) if pairs else None}


def diagnostics(key, raw, saved, targets, prompts, seed, encode=None):
    data = dataset(key,raw,saved,targets,prompts)
    descriptive = {"method": METHOD, "synthetic": key["synthetic"], "people": len(data),
                   "manifest_sha256": digest(key), "seal_sha256": digest(saved),
                   "target_sha256": digest(targets), "model_service_calls": 0, "human_ratings": False,
                   "blocks": {q: attendance(data,q) for q in et.QUESTIONS},
                   "Q2": {"all": attitude(data),
                          **{name: attitude({p:v for p,v in data.items() if v["watch"] == watch})
                             for name,watch in (("watch",True),("ordinary",False))}}}
    streams = source_texts(data)
    descriptive["topic_overlap"] = topics(streams)
    if encode is not None:
        vectors = vectorize(streams,encode)
        descriptive["pair_seed_sha256"] = digest(seed)
        descriptive["Q3_similarity"] = {
            k:match(vectors,*pairing(data,seed,same))
            for k,same in (("same_industry_class",True),("same_industry",False))}
    return descriptive


def verify_source_packet(folder, key, raw, saved, prompts):
    """Do not open targets until the prior source packet is present and intact."""
    path, page = et.packet_paths(folder,True)
    et.checked_file(path)
    meta=au.read_object(path)
    body, mapping=et.source_deck(key,raw,saved,prompts,meta.get("salt"))
    require(meta == mapping and not page.parent.is_symlink() and set(page.parent.iterdir()) == {page},
            "Changed or incomplete source review packet")
    et.checked_file(page)
    require(page.read_bytes() == et.render(body).encode(), "Source review page changed")


def offline_encoder(model, expected):
    require(isinstance(expected,str) and len(expected)==64 and digest(pb.model_digest(model))==expected,
            "Local encoder does not match the frozen digest")
    return pb.encoder(model)


def run(args):
    require(args.model_phases_ended, "End all model phases before diagnosis")
    folder = et.private(args.dir)
    saved_path = folder/"answers-seal.private.json"
    for path in (args.spec,args.responses,saved_path):
        et.checked_file(path)
    spec,raw,saved = map(au.read_object,(args.spec,args.responses,saved_path))
    key = et.verify(folder,spec,args.profiles_dir,False)
    require(digest(key)==args.manifest_sha256 and digest(saved)==args.seal_sha256, "Wrong manifest or seal")
    et.check_seal(key,raw,saved)
    prompts = et.read_prompts(folder,key)
    verify_source_packet(folder,key,raw,saved,prompts)
    require(bool(args.encoder)==bool(args.encoder_sha256), "Specify the approved local weights and digest together")
    fn,versions = offline_encoder(args.encoder,args.encoder_sha256) if args.encoder else (None,None)
    targets = et.outcomes(key,spec,args.profiles_dir,raw,saved)
    result = diagnostics(key,raw,saved,targets,prompts,spec["seed"],fn)
    result.update(versions=versions,encoder_sha256=args.encoder_sha256,
                  diagnostic_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    vw.save(folder/"diagnostics.private.json",result)
    return {k:result[k] for k in ("people","model_service_calls","human_ratings","synthetic")}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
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
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check sealed study files and the local encoder")


if __name__=="__main__":
    main()
