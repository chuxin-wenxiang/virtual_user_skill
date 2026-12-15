#!/usr/bin/env python3
"""Prepare and audit offline reason-to-feedback discrimination tasks. Never sends data."""
import argparse
from collections import Counter
from pathlib import Path
import re
import secrets
from statistics import mean

import comparison as data
from comparison import au, vw, require, digest


OPTIONS = ("a", "b", "both", "neither", "unclear")
DECK_SCHEMA = "reason-choice-v2"
PACKETS = 8


def sample():
    texts = ["晚上马路声音大，睡不好。", "这次浴室地面太滑了。"]
    cues = ["可能在意夜间交通噪声。", "可能优先看洗浴间防滑。"]
    rows = []
    for i, text in enumerate(texts):
        records = {name: [{"strict": True, "reasons": [cues[(i+k) % 2]]} for _ in range(2)]
                   for k, name in enumerate(data.ARMS)}
        rows.append(dict(token=digest(["synthetic", i]), industry="domestic_hotel",
                         category="passive", target=text, arms=records, usable=True))
    return rows, digest(rows)


def split(keys, links, fields, seed):
    """Bisect a bipartite multigraph, balancing the total and each endpoint to within one.

    Each task is a node. Pair neighbours at each endpoint, leaving one free
    when the degree is odd. Alternating paths and even cycles are two-colourable.
    """
    neighbors = {k: [] for k in keys}
    for field in fields:
        groups = {}
        for k in sorted(keys, key=lambda k: digest([seed, field, k])):
            groups.setdefault(links[k][field], []).append(k)
        for group in groups.values():
            for a, b in zip(group[::2], group[1::2]):
                neighbors[a].append(b)
                neighbors[b].append(a)
    bins = ([], [])
    seen = {}
    for first in sorted(keys, key=lambda k: digest([seed, "root", k])):
        if first in seen:
            continue
        component = ([], [])
        pending = [(first, 0)]
        while pending:
            key, color = pending.pop()
            if key in seen:
                require(seen[key] == color, "Invalid packet split")
                continue
            seen[key] = color
            component[color].append(key)
            pending.extend((other, 1-color) for other in neighbors[key])
        weight = (len(component[0])-len(component[1])) * (len(bins[0])-len(bins[1]))
        flip = int(weight > 0) if weight else int(digest([seed, "flip", first]), 16) % 2
        for i, group in enumerate(component):
            bins[i ^ flip].extend(group)
    return bins


def layout(links, salt):
    active = [k for k, v in links.items() if not v["skip"]]
    layers = [active]
    while len(layers) < PACKETS:
        layers = [child for i, group in enumerate(layers)
                  for child in split(group, links, ("pair", "arm"), [salt, len(layers), i])]
    for number, keys in enumerate(layers):
        require(len({links[k]["pair"] for k in keys}) == len(keys), "Pair repeated in packet")
        for k in keys:
            links[k]["packet"] = number
    for correct, keys in zip("ab", split(active, links, ("packet", "arm"), [salt, "side"])):
        for k in keys:
            links[k]["correct"] = correct


def build(rows, source, salt, synthetic=False):
    """One question per matched pair per packet. Empty candidates keep their place in the denominator."""
    require(isinstance(salt, str) and re.fullmatch("[0-9a-f]{64}", salt), "Invalid private shuffle salt")
    pairs, counts = data.pair(rows)
    require(pairs, "No matched pairs")
    tasks = [[] for _ in range(PACKETS)]
    links = {}
    for number, group in enumerate(pairs):
        code = digest([salt, source, number])
        order = [(side, name, rep) for side in range(2) for name in data.ARMS for rep in range(2)]
        for slot in order:
            side, name, rep = slot
            row = group[side]
            answer = row["arms"][name][rep]
            cid = digest([code, slot, "task"])[:24]
            require(cid not in links, "Task collision")
            first = answer["reasons"][0] if answer["reasons"] else ""
            tied = data.same_target(*group)
            skip = "absent" if not first else "same_target" if tied else ""
            links[cid] = dict(pair=number, side=side, arm=name, repeat=rep,
                              strict=answer["strict"], skip=skip)
    layout(links, salt)
    for cid, item in links.items():
        if item["skip"]:
            continue
        group = pairs[item["pair"]]
        side = item["side"]
        first = group[side]["arms"][item["arm"]][item["repeat"]]["reasons"][0]
        left = side ^ int(item["correct"] == "b")
        tasks[item["packet"]].append(dict(id=cid, reason=first, a=group[left]["target"],
                                          b=group[1-left]["target"]))
    packets = []
    for i, batch in enumerate(tasks):
        if not batch:
            continue
        batch.sort(key=lambda item: item["id"])
        packets.append({"schema": DECK_SCHEMA, "packet": i, "synthetic": synthetic, "tasks": batch})
    require(packets, "No candidate to review")
    key = {"schema": DECK_SCHEMA, "source_sha256": source, "salt": salt, "counts": counts,
           "synthetic": synthetic, "links": links,
           "packets": {str(p["packet"]):digest(p) for p in packets}}
    return key, packets


def render(pack):
    template = Path(__file__).with_name("review.html").read_text(encoding="utf-8")
    marker = "@@CHOICE_DATA@@"
    require(template.count(marker) == 1, "Invalid review template")
    payload = au.canonical({"pack": pack, "commitment": digest(pack)}).replace("<", r"\u003c")
    return template.replace(marker, payload)


def filename(pack):
    return f"review-{pack['packet']+1:02d}.html"


def export(directory, rows, source, synthetic=False):
    key, packets = build(rows,source,secrets.token_hex(32),synthetic)
    root = vw.new_dir(directory)
    target = vw.new_dir(root/"reviewer")
    vw.save(root/"private-key.json",key)
    for pack in packets:
        au.write_new(target/filename(pack),render(pack))
    return status(key)


def status(key):
    return {**key["counts"], "positions":len(key["links"]), "packets":len(key["packets"]),
            "to_review":sum(not item["skip"] for item in key["links"].values()),
            "synthetic":key["synthetic"], "model_calls":0}


def verify(directory, rows, source, synthetic=False):
    root = Path(directory)
    folder = root/"reviewer"
    secret = root/"private-key.json"
    require(not root.is_symlink() and not folder.is_symlink() and not secret.is_symlink(), "Linked deck")
    saved = au.read_object(secret)
    key, packets = build(rows,source,saved["salt"],synthetic)
    require(au.canonical(key) == au.canonical(saved), "Input or private mapping changed")
    require({f.name for f in folder.iterdir()} == {filename(p) for p in packets}, "Unexpected reviewer files")
    for p in packets:
        path = folder/filename(p)
        require(path.is_file() and not path.is_symlink() and path.read_bytes() == render(p).encode(),
              "Changed review material")
    return key,packets


def validate(packets, sheets):
    require(isinstance(sheets,list) and len(sheets)==len(packets), "Incomplete set of rating files")
    lookup = {digest(p):p for p in packets}
    ratings, reviewers = {}, set()
    for sheet in sheets:
        require(isinstance(sheet,dict) and set(sheet)=={"deck_sha256","origin","reviewer_alias","ratings"}
              and isinstance(sheet["deck_sha256"],str) and sheet["deck_sha256"] in lookup,
              "Wrong or repeated packet")
        pack = lookup.pop(sheet["deck_sha256"])
        alias = sheet["reviewer_alias"]
        require(isinstance(alias,str) and re.fullmatch("[a-zA-Z0-9_-]{1,40}", alias),
              "Invalid reviewer alias")
        reviewers.add(alias)
        require(sheet["origin"]==("synthetic_test" if pack["synthetic"] else "human_self_report"),
              "Incorrect rating origin")
        values = sheet["ratings"]
        require(isinstance(values,list) and len(values)==len(pack["tasks"]), "Missing ratings")
        for task, row in zip(pack["tasks"],values):
            require(isinstance(row,dict) and set(row)=={"id","rating","reason"} and row["id"]==task["id"]
                  and row["id"] not in ratings and isinstance(row["rating"],str) and row["rating"] in OPTIONS
                  and isinstance(row["reason"],str)
                  and 0<len(row["reason"].strip()) and len(row["reason"])<=600, "Invalid or incomplete rating")
            ratings[row["id"]] = row["rating"]
    return ratings,reviewers


def seal(key,packets,scores,output):
    require(not scores.is_symlink() and scores.is_dir(), "Use a separate ratings directory")
    files = sorted(scores.glob("*.json"))
    require(all(x.is_file() and not x.is_symlink() for x in files), "Linked ratings")
    sheets = [au.read_object(path) for path in files]
    ratings,aliases = validate(packets,sheets)
    vw.save(output,{"key_sha256":digest(key), "sheets":sheets, "sheets_sha256":digest(sheets)})
    return {"ratings":len(ratings), "declared_aliases":len(aliases), "identity_verified":False}


def load_seal(key,packets,record):
    require(set(record)=={"key_sha256","sheets","sheets_sha256"} and record["key_sha256"]==digest(key)
          and digest(record["sheets"])==record["sheets_sha256"], "Wrong or changed sealed ratings")
    return validate(packets,record["sheets"])


def evaluate(key,ratings,strict=False):
    """Keep all pairs. A, B are directional. The other three outcomes remain distinct."""
    scores = {name: [[] for _ in range(key["counts"]["pairs"])] for name in data.ARMS}
    groups = {name: [[[None,None] for _ in range(2)] for _ in scores[name]] for name in data.ARMS}
    counts = {name:Counter() for name in data.ARMS}
    for token,info in key["links"].items():
        arm = info["arm"]
        status = info["skip"]
        if strict and not info["strict"]:
            status = "invalid"
        if not status:
            choice = ratings[token]
            status = ("own" if choice==info["correct"] else "other") if choice in ("a","b") else choice
        repeats = groups[arm][info["pair"]][info["side"]]
        require(repeats[info["repeat"]] is None, "Duplicate repeat")
        repeats[info["repeat"]] = status if status in ("own","other") else "unresolved"
        value = {"own":1.0,"other":0.0}.get(status,0.5)
        scores[arm][info["pair"]].append(value)
        counts[arm][status]+=1
    out = {}
    for name in data.ARMS:
        require(all(len(x)==4 for x in scores[name]), "Unbalanced pair")
        score = mean(mean(x) for x in scores[name])
        c = counts[name]
        n = sum(c.values())
        out[name] = {"positions":n, "counts":dict(c), "score":score,
                     "zero_if_missing":score-.5*(c["invalid"]+c["absent"])/n,
                     "own_fraction":c["own"]/n}
    left,right = data.ARMS
    out["difference"] = out[left]["score"] - out[right]["score"]
    out["difference_zero_if_missing"] = out[left]["zero_if_missing"] - out[right]["zero_if_missing"]
    deltas = [mean(a)-mean(b) for a,b in zip(scores[left],scores[right])]
    out["pair_wins_ties_losses"] = [sum(x>0 for x in deltas),deltas.count(0),sum(x<0 for x in deltas)]
    out["repeated_choices"],_ = data.paired_repeats(groups[left],groups[right])
    return out


def compare(first, second):
    (a,ra),(b,rb)=first,second
    require(ra.isdisjoint(rb) and a and a.keys()==b.keys(), "Require separate reviewer aliases on identical tasks")
    matrix={k:Counter(dict.fromkeys(OPTIONS,0)) for k in OPTIONS}
    disagree=[]
    for token,x in a.items():
        matrix[x][b[token]]+=1
        if x!=b[token]:
            disagree.append(token)
    n=len(a)
    expected=sum(sum(matrix[k].values())*sum(matrix[j][k] for j in OPTIONS) for k in OPTIONS)
    observed=n-len(disagree)
    kappa=(observed*n-expected)/(n*n-expected) if expected!=n*n else None
    return {"tasks":n,"agreement":observed/n,"cohen_kappa":kappa,"matrix":matrix,
            "disagreement_ids":sorted(disagree),"reviewer_identity_or_independence_verified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("export","verify","seal","report","compare"))
    parser.add_argument("--deck",required=True,type=Path)
    source=parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--cohort",action="append",type=Path)
    source.add_argument("--synthetic",action="store_true")
    for name in ("scores","sealed","second","output"):
        parser.add_argument("--"+name,type=Path)
    args=parser.parse_args()
    needed={"export":set(),"verify":set(),"seal":{"scores","output"},
            "report":{"sealed","output"},"compare":{"sealed","second","output"}}[args.action]
    if {k for k in ("scores","sealed","second","output") if getattr(args,k)}!=needed:
        parser.error("Check the files required by this action")
    try:
        material=sample() if args.synthetic else data.assemble(args.cohort)
        reviewer=(args.deck/"reviewer").resolve()
        for cohort in args.cohort or []:
            for path in (args.deck,args.scores,args.output,args.sealed,args.second):
                if path:
                    require(not path.resolve().is_relative_to(cohort.resolve())
                            and not cohort.resolve().is_relative_to(path.resolve()),
                            "Keep review materials separate from original data")
        for path in (args.output,args.scores,args.sealed,args.second):
            if path:
                require(not path.resolve().is_relative_to(reviewer), "Keep results outside the reviewer directory")
        if args.action=="export":
            result=export(args.deck,*material,args.synthetic)
        else:
            key,packets=verify(args.deck,*material,args.synthetic)
            result=status(key)
            if args.action=="seal":
                result.update(seal(key,packets,args.scores,args.output))
            if args.action in ("report","compare"):
                saved=au.read_object(args.sealed)
                first=load_seal(key,packets,saved)
                record={**result,"independent_human_verified":False,"sealed_sha256":digest(saved)}
                if args.action=="report":
                    record.update(raw=evaluate(key,first[0]), strict=evaluate(key,first[0],True))
                else:
                    other=au.read_object(args.second)
                    record.update(second_sha256=digest(other),
                                  comparison=compare(first,load_seal(key,packets,other)))
                vw.save(args.output,record)
                result.update(private_report_written=True)
        print(au.canonical(result))
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError):
        parser.error("Cannot validate private inputs, task files or ratings. No scores inferred.")


if __name__=="__main__":
    main()
