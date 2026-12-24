#!/usr/bin/env python3
"""Append-only local memory snapshots. Recompute from one archive, never from a simulation."""
import argparse
import json
from pathlib import Path
import secrets

import authentic_user as au
import decision_protocol as dp
from frequency import subject_check
from interview_brief import plain
import personal_memory as pm
from validation_workflow import digest, new_dir, require


ROOT = Path(__file__).resolve().parents[1]
LEGACY_FORMAT = "memory-history-v1"
FORMAT = "memory-history-v2"


def sources(archive, industry, cutoff):
    """One dated field per locator. Identical quotes at one instant share a locator."""
    require(industry in au.INDUSTRIES, "Select one industry")
    rows = au.records_from(archive, au.date_value(cutoff), industry)
    surveys, feedback = [], []
    seen = set()
    for row in rows:
        date = row["date"]
        if row["kind"] == "survey":
            surveys.append(dict(ref=f"S{len(surveys)+1:03d}", date=date, score=row["score"]))
        elif pm.cp.meaningful(row["text"]) and (date,row["text"]) not in seen:
            feedback.append(dict(ref=f"V{len(feedback)+1:03d}", date=date, text=row["text"]))
            seen.add((date,row["text"]))
    return surveys, feedback, rows


def snapshot(archive, industry, boundaries, *, format_version=FORMAT):
    require(format_version in (LEGACY_FORMAT, FORMAT), "Unknown memory format")
    require(isinstance(boundaries, list) and boundaries, "Missing cutoffs")
    times = [au.date_value(b) for b in boundaries]
    require(times == sorted(set(times)), "Cutoffs must strictly increase")
    points = [t.isoformat() for t in times]
    surveys, quotes, records = sources(archive, industry, points[-1])
    memory = pm.index(surveys, quotes, neutral=format_version==FORMAT)
    # Commit to the records used at each previous cutoff, not just their counts or dates.
    history = [{"before":t, "visible_sha256":digest([r for r in records if r["date"] < t])}
               for t in points]
    start = points[-2] if len(points)>1 else None
    def added(item):
        return start is None or item["date"] >= start

    previous, fresh = {}, {}
    for e in memory["episodes"]:
        side = fresh if added(e) else previous
        for k in e["topics"]:
            side.setdefault(k, []).append(e["ref"])
    delta = dict(added_scores=[s["ref"] for s in surveys if added(s)],
                 added_quotes=[q["ref"] for q in quotes if added(q)],
                 earlier_only=sorted(previous.keys()-fresh.keys()),
                 seen_again=sorted(previous.keys() & fresh.keys()),
                 first_seen=sorted(fresh.keys()-previous.keys()))
    return {"format":format_version, "industry":industry, "synthetic":archive.get("synthetic") is True,
            "history":history, "index":memory, "delta":delta}, surveys, quotes


def markdown(data, surveys, quotes):
    def dt(s):
        return au.date_value(s).isoformat(sep=" ").removesuffix("+08:00")
    def join(keys):
        return "、".join(pm.TOPICS[k] for k in keys) or "无匹配"
    history, delta, index = data["history"], data["delta"], data["index"]
    end = dt(history[-1]["before"])
    title = "合成演示" if data["synthetic"] else "本机受限资料"
    lines = ["# 个人记忆核对 · "+title, "",
             au.INDUSTRIES[data["industry"]]+"，截至北京时间 "+end+" 之前。原话和调查分开编号。"
             "同刻不代表同一件事。编号只用于本份记录，不可作为访谈中的 F 编号。", ""]
    if len(history) > 1:
        lines.extend(["## 本次发生了什么变化", "",
                      "从 "+dt(history[-2]["before"])+" 起，新增 "
                      +str(len(delta["added_scores"]))+" 条调查记录和 "+str(len(delta["added_quotes"]))+" 条原话。", "",
                      "- 较早和新增文字都提及　"+join(delta["seen_again"]),
                      "- 仅较早提及　"+join(delta["earlier_only"]),
                      "- 本次首次匹配　"+join(delta["first_seen"]), "",
                      "仅按字词检索。没再提到的要求继续保留，不能认定已放弃。重复措辞不作独立证据。", ""])
    lines.extend(["## 调查记录", ""])
    scores = {r["ref"]:r["score"] for r in surveys}
    for t in index["surveys"]:
        values = ["{}　{}".format(k, "缺分" if scores[k] is None else str(scores[k])+" 分") for k in t["refs"]]
        label = dp.DIRECTIONS[t["grade"]] if t["grade"] else "同刻冲突或缺分"
        lines.append("- "+dt(t["date"])+"　"+"、".join(values)+"　"+label)
    if not surveys:
        lines.append("没有可见调查。")
    step = {"up":"升档","down":"降档","same":"同档","unresolved":"无法比较"}[index["last_step"]]
    lines.extend(["", "全窗口最后两个调查时点"+step+"。这项比较不能证明本人改口。", "",
                  "## 保留当时的原话和限制", ""])
    texts = {r["ref"]:r["text"] for r in quotes}
    for e in index["episodes"]:
        mark = "新增" if len(history)>1 and e["ref"] in delta["added_quotes"] else "记录"
        lines.extend(["- "+mark+"　"+dt(e["date"])+"　"+pm.hint(e), "  - "+plain(texts[e["ref"]])])
    if not quotes:
        lines.append("无可核实原话，无法补写立场。")
    pairs = [(k,v) for k,v in index["topics"].items() if v["earlier"] and v["recent"]]
    if pairs:
        lines.extend(["", "## 哪些话题值得前后对照", "",
                      "以下比较较早文字和最后可见时点的文字。整句中的核查线索可能只适用于其中一部分。", ""])
        for k,v in pairs:
            lines.append("- "+pm.TOPICS[k]+"　"+"、".join(v["earlier"])+" → "+"、".join(v["recent"])
                         +"　"+pm.PATHS[v["check"]]+"。")
    lines.extend(["", "## 先听本人回忆，再核对不同解释", "",
                  "请回忆当时做选择的过程。哪些条件影响了你当时的判断？", ""])
    if len({e["date"] for e in index["episodes"]})>1:
        lines.extend([pm.CONTEXTS[pm.context_check(index)], ""])
    probes = pm.probes_for(index)
    for key, refs in pm.triggered(index["episodes"], probes).items():
        lines.append("- 〔"+"、".join(refs)+"〕"+probes[key][1])
    lines.extend(["", "以上只提供原话定位和追问。是否改变立场、原因和之后的选择都待核实。"])
    return "\n".join(lines)+"\n"


def private_folder(directory):
    directory = Path(directory).expanduser()
    require(directory.is_dir() and not directory.is_symlink() and not directory.stat().st_mode & 0o077,
            "Use a private memory directory")
    files = list(directory.iterdir())
    require({p.name for p in files}=={"subject-check.json","memory.json","memory.md"} and
            all(not p.is_symlink() and p.is_file() and not p.stat().st_mode & 0o077 for p in files),
            "Changed memory files or permissions")
    return directory


def check(directory, archive, buyer_id, industry, cutoff=None):
    directory = private_folder(directory)
    identity = au.read_object(directory/"subject-check.json")
    require(identity == subject_check(buyer_id,identity.get("salt")), "Different local subject")
    saved = au.read_object(directory/"memory.json")
    require(saved.get("industry")==industry and saved.get("format") in (LEGACY_FORMAT, FORMAT), "Different industry or format")
    boundaries = [t["before"] for t in saved["history"]]
    expected, scores, quotes = snapshot(archive,industry,boundaries,format_version=saved["format"])
    if cutoff is not None:
        require(au.date_value(cutoff)==au.date_value(boundaries[-1]), "Unexpected final cutoff")
    for filename, body in (("memory.json",au.canonical(expected)+"\n"),
                           ("subject-check.json",au.canonical(identity)+"\n"),
                           ("memory.md",markdown(expected,scores,quotes))):
        require((directory/filename).read_bytes()==body.encode(), "Memory or earlier history changed")
    return expected


def run(action, directory, root, buyer_id, industry, cutoff, previous=None):
    require(action in ("build","advance","verify") and (action=="advance")==(previous is not None),
            "Only advance requires an earlier snapshot")
    archive, _ = au.load_archive(root,buyer_id)
    if action != "verify":
        require(not Path(directory).expanduser().is_symlink(), "Linked destination")
        earlier = check(previous,archive,buyer_id,industry) if previous is not None else None
        boundaries = [h["before"] for h in earlier["history"]] if earlier else []
        data, scores, quotes = snapshot(archive, industry, boundaries+[cutoff])
        if earlier:
            require(data["history"][:-1]==earlier["history"], "Earlier records changed")
        identity = subject_check(buyer_id,secrets.token_hex(16))
        require(len(au.canonical(data).encode()) < 8*1024*1024, "Memory exceeds file budget")
        directory = new_dir(directory)
        au.write_new(directory/"subject-check.json",au.canonical(identity)+"\n")
        au.write_new(directory/"memory.json",au.canonical(data)+"\n")
        au.write_new(directory/"memory.md",markdown(data,scores,quotes))
    data = check(directory,archive,buyer_id,industry,cutoff)
    return dict(verified=True, synthetic=data["synthetic"], snapshots=len(data["history"]),
                model_calls=0, read="memory.md")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="action", required=True)
    for action in ("demo","build","advance","verify"):
        p = cmd.add_parser(action)
        p.add_argument("--dir", type=Path, required=True)
        if action=="advance":
            p.add_argument("--previous", type=Path, required=True)
        if action!="demo":
            p.add_argument("--profiles-dir")
            p.add_argument("--buyer-id", required=True)
            p.add_argument("--industry", choices=sorted(au.INDUSTRIES), required=True)
            p.add_argument("--cutoff", required=True)
    a = parser.parse_args(argv)
    try:
        if a.action=="demo":
            require(not a.dir.is_symlink(), "Linked demo directory")
            base = new_dir(a.dir)
            args = (ROOT/"examples/profiles","demo-rich","domestic_hotel")
            run("build",base/"earlier",*args,"2025-09-25 10:00:00")
            status = run("advance",base/"updated",*args,"2026-01-01",base/"earlier")
            status["read"] = "updated/memory.md"
        else:
            status = run(a.action,a.dir,au.resolve_root(a.profiles_dir),a.buyer_id,
                         a.industry,a.cutoff,getattr(a,"previous",None))
        print(json.dumps(status,ensure_ascii=False))
        return 0
    except (ValueError,TypeError,KeyError,IndexError,OSError,AttributeError,OverflowError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check inputs and private snapshots")


if __name__=="__main__":
    raise SystemExit(main())
