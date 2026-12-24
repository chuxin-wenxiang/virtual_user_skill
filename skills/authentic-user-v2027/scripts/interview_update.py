#!/usr/bin/env python3
"""Compare two independently prepared, reviewed snapshots. Never feed one answer into the other."""
import argparse
import json
from pathlib import Path

import authentic_user as au
import clause_review as cr
import decision_protocol as dp
import experience_update as eu
import interview_repeat as repeat
from interview_brief import plain
import source_registry as sr
from validation_workflow import new_dir, require


LEGACY_VERSION = "guided-time-comparison-v1"
VERSION = "guided-time-comparison-v2"


def key(row):
    # E and F numbers are local to one report. Also retain the source location.
    return row["source_field"],row["source_record_sha256"]


def check_inputs(before,after):
    """Check the windows using only verified reports. Require complete nested selected evidence."""
    a,b=before["evidence"],after["evidence"]
    for run in (before,after):
        bundle=run["evidence"]
        au.validate_bundle(bundle)
        require(run["status"]=="verified" and bundle["skill_version"] in au.UPDATE_VERSIONS and
                run["run"]["scope"] in ("priority","attitude") and bundle["industry_filter"] and
                bundle["cutoff_exclusive"],"Require two finished current interviews in one industry with cutoffs")
        require(bundle["selection"]["visible_records_available"]==len(bundle["evidence"]),
                "Truncated evidence. Use the complete local history report instead")
    attrs=("skill_version","subject_alias","industry_filter","question","source_tier")
    require(all(a[k]==b[k] for k in attrs) and before["run"]["scope"]==after["run"]["scope"] and
            all(a["selection"][k]==b["selection"][k] for k in ("method","max_records","max_evidence_chars")),
            "Different subject, industry, question, source or protocol")
    split,end=map(au.date_value,(a["cutoff_exclusive"],b["cutoff_exclusive"]))
    require(split<end,"Use strictly increasing cutoff times")
    old={key(r) for r in a["evidence"]}
    historical={key(r) for r in b["evidence"] if au.date_value(r["date"])<split}
    require(old==historical,"Older evidence changed or was removed. Do not attribute the difference to an update")
    added=[r for r in b["evidence"] if au.date_value(r["date"])>=split]
    require(added and all(au.date_value(r["date"])<end for r in added),"No eligible new records")
    return split,added


def round_view(run,split):
    bundle=run["evidence"]
    summary=repeat.extract(run)
    item=summary["delivered"]
    out={"bundle_sha256":bundle["bundle_sha256"],"audit_sha256":summary["audit_sha256"],
         "cutoff":bundle["cutoff_exclusive"],"first_status":summary["first_status"],
         "delivered":None,"cited":[]}
    used=set()
    if item is None:
        return out,used
    scope=run["run"]["scope"]
    group=repeat.GROUPS[scope]
    link=next(v for v in run["review-audit"]["reviewed_sources"] if v["delivered_path"][0]==group)
    fields=sr.lookup(bundle["evidence"])
    rows={row["id"]:row for row in bundle["evidence"]}
    out["delivered"]={k:item[k] for k in ("original_position","text","direction")}
    parts=cr.clauses(item["text"])
    for i,(part,clause) in enumerate(zip(parts,link["clauses"],strict=True)):
        require(clause["clause_index"]==i,"Clause index changed")
        if (scope=="attitude" and i>0) or clause["role"]=="historical_claim":
            continue
        for ref in clause["source_refs"]:
            f=fields[ref]
            if f.get("field") not in ("score","text","tags"):
                continue
            r=rows[f["evidence_id"]]
            field=f["field"]
            if field=="score" and r["kind"]!="survey":
                continue
            used.add((key(r),field))
            out["cited"].append({"clause":i+1,"ref":ref,"date":r["date"],"field":field,
                                 "value":f["value"],"new":au.date_value(r["date"])>=split,
                                 "cues":eu.signals_for(f["value"],bundle["skill_version"]) if field=="text" else []})
    return out,used


def detail_review(old,added,delivered):
    """Local cue only. New relative to this person's earlier words, without a peer comparison."""
    if delivered["delivered"] is None:
        return {"state":"no_judgment","matches":[]}
    excluded=set()
    for row in [*old,*added]:
        if row["kind"]=="survey":
            for tag in row["tags"]:
                excluded.update(eu.fragments(tag))
    for row in old:
        if row["kind"]=="verbatim":
            excluded.update(eu.fragments(row["text"]))
    available=[eu.fragments(r["text"])-excluded for r in added if r["kind"]=="verbatim"]
    parts=cr.clauses(delivered["delivered"]["text"])
    matched=[]
    direct=False
    relevant=False
    for entry in delivered["cited"]:
        if not entry["new"] or entry["field"]!="text":
            continue
        direct=True
        words=eu.fragments(entry["value"])-excluded
        relevant=relevant or bool(words)
        i=entry["clause"]
        if words & eu.fragments(parts[i-1]):
            matched.append({"ref":entry["ref"],"clause":i})
    if not any(available):
        state="no_new_fragment"
    elif not direct:
        state="not_cited"
    elif not relevant:
        state="other_new_quote"
    elif not matched:
        state="check_paraphrase"
    else:
        state="linked"
    return {"state":state,"matches":matched}


def attitude_review(old,added,delivered):
    """Separate observed survey changes and evidence cited in the *estimate* itself."""
    path=eu._path(old,added)
    result={"history":path,"alignment":"unresolved","both_scores_cited":False}
    if path["net_change"]=="unresolved":
        return result
    first=path["base"]
    last=path["added"][-1]
    cited={(v["date"],v["value"]) for v in delivered["cited"] if v["field"]=="score"}
    result["both_scores_cited"]=all((r["date"],r["scores"][0]) in cited for r in (first,last))
    item=delivered["delivered"]
    if not item:
        result["alignment"]="no_estimate"
    elif item["direction"]==last["category"]:
        result["alignment"]="latest" if first["category"]!=last["category"] else "both"
    elif item["direction"]==first["category"]:
        result["alignment"]="previous"
    else:
        result["alignment"]="other"
    return result


def compare(before,after):
    split,added=check_inputs(before,after)
    a,x=round_view(before,split)
    b,y=round_view(after,split)
    old=before["evidence"]
    both=a["delivered"] is not None and b["delivered"] is not None
    scope=before["run"]["scope"]
    fresh={key(r) for r in added}
    dates={au.date_value(row["date"]) for row in added if row["kind"]=="survey"}
    old_text={r["text"].strip() for r in old["evidence"] if r["kind"]=="verbatim"}
    quotes=[r for r in added if r["kind"]=="verbatim"]
    protocol=VERSION if old["skill_version"] in au.NEUTRAL_PROBE_VERSIONS else LEGACY_VERSION
    return {"protocol":protocol,"scope":scope,"question":old["question"],"industry":old["industry_filter"],
            "rounds":[a,b],"new_survey_times":len(dates),"new_quote_records":len(quotes),
            "detail":detail_review(old["evidence"],added,b) if scope=="priority" else None,
            "attitude":attitude_review(old["evidence"],added,b) if scope=="attitude" else None,
            "repeated_from_before":sum(r["text"].strip() in old_text for r in quotes),
            "shared_cited_fields":len(x&y),"prior_fields_not_recited":len(x-y),
            "previously_visible_fields_first_cited":sum(k not in fresh for k,f in y-x),
            "newly_observed_fields_cited":sum(k in fresh for k,f in y),
            "cited_new_quote":any(f=="text" and k in fresh for k,f in y),
            "cited_new_survey_score":any(f=="score" and k in fresh for k,f in y),
            "same_wording":a["delivered"]["text"]==b["delivered"]["text"] if both else None,
            "same_direction":a["delivered"]["direction"]==b["delivered"]["direction"]
                             if both and scope=="attitude" else None,
            "independent_runs_verified":False,"personal_change_verified":False,"model_calls":0}


def markdown(report):
    def clock(raw):
        return au.date_value(raw).isoformat(sep=" ").removesuffix("+08:00")
    name="首个保留的关注点" if report["scope"]=="priority" else "评价类别估计"
    lines=["# 两次模拟访谈的证据变化","",plain(report["question"]),"",
           f'同业范围为{au.INDUSTRIES[report["industry"]]}。按北京时间，截止时点本身不计入该轮。'
           f'新增 {report["new_survey_times"]} 个调查时点和 {report["new_quote_records"]} 条反馈，'
           f'其中 {report["repeated_from_before"]} 条与旧反馈措辞相同。',"",
           "只比较"+name+"。所列依据限于实际审核引用的相关分句，类别估计只看首句。"
           "同刻记录不能自动拼为一件事。两轮编号分别查阅。"]
    for n,item in enumerate(report["rounds"],1):
        lines.extend(["",f'## 第 {n} 轮 · {clock(item["cutoff"])} 前',"",
                      "原首条状态为"+repeat.STATES[item["first_status"]]+"。",""])
        entry=item["delivered"]
        if not entry:
            lines.append("该轮没有可比较的保留判断。")
            continue
        if entry["original_position"]!=1:
            lines.append(f'这是递补的第 {entry["original_position"]} 条候选。')
        lines.append("AI 低置信推断　"+plain(entry["text"]))
        if not item["cited"]:
            lines.append("本判断没有可列出的原话、调查分数或标签。")
        seen=set()
        for v in item["cited"]:
            if v["ref"] in seen:
                continue
            seen.add(v["ref"])
            positions="、".join(str(x["clause"]) for x in item["cited"] if x["ref"]==v["ref"])
            period="新增" if v["new"] else "早期"
            value=v["value"]
            label={"text":"反馈","score":"调查分数","tags":"调查标签"}[v["field"]]
            shown="、".join(value) if isinstance(value,list) else str(value)
            lines.append(f'- 第 {positions} 分句〔{v["ref"]}〕　{period}{label}　{clock(v["date"])}　'+plain(shown))
            if "speaker" in v["cues"]:
                lines.append("  - 核实本人、同行者和服务方分别说了什么。")
            if "resolution" in v["cues"]:
                lines.append("  - 核实事情处理后，本人的选择依据是否真的改变。")
            if "conditional_or_reported" in v["cues"]:
                lines.append("  - 留意否定、假设、转述或引语。")
            lines.extend("  - "+eu.PROBES[key][2] for key in v["cues"] if key in eu.PROBES)
    lines.extend(["","## 哪些依据变了",""])
    if report["same_wording"] is None:
        lines.append("至少一轮缺少可比判断。不能判为维持或改变。")
    else:
        if report["scope"]=="attitude":
            lines.append("两轮估计类别"+("相同。" if report["same_direction"] else "不同。"))
        else:
            lines.append("两轮判断的措辞"+("相同。" if report["same_wording"] else "不同。文字差异也可能只是改写。"))
        lines.append(f'两轮共用 {report["shared_cited_fields"]} 个来源字段。'
                     f'第二轮未再引用 {report["prior_fields_not_recited"]} 个旧字段，'
                     f'新引用 {report["previously_visible_fields_first_cited"]} 个早已可见的字段，'
                     f'引用 {report["newly_observed_fields_cited"]} 个新增字段。')
        if report["newly_observed_fields_cited"]==0:
            lines.append("没有直接引用新增字段。不能把措辞或类别的变化归因于新经历。")
        elif not report["cited_new_quote"]:
            lines.append("没有引用新增原话。新调查不能单独证明本人改口。")
        else:
            lines.append("判断引用了新增原话。请核对是否同一人、同一对象和相同限制，保留否定与例外。")
    if report["detail"]:
        check=report["detail"]
        guide={"linked":"有新片段出现在所引分句，仍需核实谁说了什么、是否有适用条件。",
               "check_paraphrase":"引到了含新片段的原话，分句中没找到相同片段。可能是准确意译，请核实对象、否定和条件。",
               "other_new_quote":"判断引用了新增原话，但带有新片段的是另一条记录。不能把未引记录补作本句证据。",
               "not_cited":"有新的文字片段，判断没有直接引用新增原话。先核实新记录是否与本人和本题有关。",
               "no_new_fragment":"没有可辨的新片段，不能据此判定本人态度未变。",
               "no_judgment":"第二轮没有可用于核查的个人判断。"}
        lines.extend(["","## 新原话里的条件是否进入判断","",guide[check["state"]]])
        for match in check["matches"]:
            lines.append(f'- 第二轮第 {match["clause"]} 分句与〔{match["ref"]}〕有相同的新片段。')
        lines.extend(["","只核对本人较早原话和标签中未出现的连续三字片段，剔除部分通用词。"
                      "没有比较其他人，不能把新措辞当成独有偏好。"])
    if report["attitude"]:
        check=report["attitude"]
        path=check["history"]
        lines.extend(["","## 调查与第二轮估计分开核对",""])
        if check["alignment"]=="unresolved":
            lines.append("缺少连续可比的调查时点，不判断估计跟随哪一次调查。")
        else:
            first=path["base"]
            last=path["added"][-1]
            for label,r in (("第一轮末次调查",first),("第二轮末次调查",last)):
                lines.append(f'- {label}　{clock(r["date"])}　{r["scores"][0]} 分（{dp.DIRECTIONS[r["category"]]}）')
            name={"no_estimate":"没有可交付估计，不能按未变化处理","latest":"与新增后的末次调查同档",
                  "previous":"与较早的末次调查同档","both":"和两端调查同档","other":"与两端调查都不同档"}
            lines.extend(["",f'已知调查跨档 {path["category_crossings"]} 次。第二轮{ name[check["alignment"]] }。'])
            if check["alignment"]!="no_estimate" and not check["both_scores_cited"]:
                lines.append("估计首句没有同时引用两端分数。报告中的历史对照不补作该句依据。")
            if path["category_crossings"]:
                lines.append("优先核实这次变化是否只发生在一个场景，哪些条件再出现时会保持或改变原选择。不能据此预报下一次变档。")
    question=("两次经历中各有哪些选择？谁参与了决定？当时各自考虑了什么？有没有相似或不同的情况？"
              if report["protocol"]==VERSION else "两次选择时各遇到什么限制？是谁提出这个要求？当时哪个条件最重要，有没有相反的例子？")
    lines.extend(["","## 建议先听本人回忆","",question,"",
                  "这份对照不能验证生成相互独立，也不能证明本人立场或行为改变。"])
    return "\n".join(lines)+"\n"


def run(first,second,output,*,verify):
    a,b=map(repeat.directory,(first,second))
    require(not a.is_relative_to(b) and not b.is_relative_to(a),"Use two separate interview directories")
    dest=repeat.separate(output,[a,b])
    result=compare(repeat.verified(a),repeat.verified(b))
    files={"comparison.json":au.canonical(result)+"\n","comparison.md":markdown(result)}
    if not verify:
        new_dir(dest)
        for name,text in files.items():
            au.write_new(dest/name,text)
    require(dest.is_dir() and not dest.stat().st_mode & 0o077 and
            set(p.name for p in dest.iterdir())==set(files),"Expected only private comparison files")
    for name,text in files.items():
        p=dest/name
        require(not p.is_symlink() and p.is_file() and p.read_bytes()==text.encode(),"Comparison changed")
    return {"verified":True,"scope":result["scope"],"model_calls":0,"read":"comparison.md"}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("compare","verify"))
    for flag in ("first","second","dir"):
        parser.add_argument("--"+flag,type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        print(json.dumps(run(args.first,args.second,args.dir,verify=args.action=="verify")))
    except (ValueError,OSError,KeyError,TypeError,IndexError,AttributeError,dp.ProtocolError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check private interview inputs")


if __name__=="__main__":
    main()
