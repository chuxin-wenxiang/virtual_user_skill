#!/usr/bin/env python3
"""Compare two visible windows without inventing a new statement or predicting a score."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import secrets
import unicodedata

import attitude_baseline as ab
import authentic_user as au
import claim_protocol as cp
import clause_review as clauses
import decision_protocol as dp
import source_registry as sr
from validation_workflow import digest, new_dir, require


ROOT = Path(__file__).resolve().parents[1]
METHOD = "experience-update-v1"
NEUTRAL_METHOD = "experience-update-v2"
DETAIL = ("先在本人原话中核对对象、具体环节和限制。保留一个能区别同标签用户的条件，"
          "保留否定和例外，不用泛称替代它。只谈当时能证实的范围。"
          "如果新要求来自同伴或商家，不替本人改变取舍。问题已处理不证明态度反转。"
          "新旧条件冲突时，核对是否同一人在相同情境下明确改变，证据不足时保留分歧。")
UPDATE = ("先核对较早与最近一次同业调查是否同档。缺分、冲突或材料有截取时，不推断连续趋势。"
          "分别考虑是否延续、是否有相反的个人依据。新近一次分数、抱怨或问题解决都不能单独证明本人改口。"
          "分数与原话同一时点时，只能并列。陈述前后差异要引用两端依据，给出估计时标明不确定。")
REVIEW = ("复查每句有没有丢失能区分个人的对象、环节、取舍、否定或限定条件。"
          "变更判断须核对前后证据，区分本人表述、他人意见、事情进展和评分变化。"
          "只有新表述时不能补写旧立场。没有明确承诺时不能推出下次行为。")


def guidance(scope):
    require(scope in ("priority", "attitude"), "Choose an update question")
    return DETAIL if scope == "priority" else UPDATE


# Indicators for a human reader, not semantic labels. Whole-string boundaries
# avoid turning a fragment of a quoted or negated statement into a new preference.
OTHER = re.compile(r"朋友|同伴|同行|同事|家人|妻子|丈夫|孩子|父母|别人|对方|客服说|店家说|商家说|据说|听说|转述|室友|搭档|同学|对象说|爱人|老婆|老公|爸妈|妈妈|爸爸|女儿|儿子")
LIMIT = re.compile(r"假如|如果|要是|可能|未必|假设|并非|未曾|不确定|不代表|没有改|没改|不曾|说错|说反|更正|听说|[？?]|[“”「」]")
STATUS = re.compile(r"已(?:经)?(?:解决|处理|到账|修复|退回|退还)|恢复正常|处理好了|问题解决了|补发了")
CHANGE = re.compile(r"(?:我|我本人|本人)(?:以前|之前|过去|原先|原来)(?:更|最|只)?(?:在意|关心|关注|看重|喜欢|选择|选|要|考虑|重视|优先)"
                    r"[^；。！？，,\n]{1,70}[，,](?:我|我本人|本人)?(?:但|不过)?(?:现在|如今|这次)"
                    r"(?:我|本人)?(?:改为|转为|改成|更|最|只|优先|不再)(?:在意|关心|关注|看重|喜欢|选择|选|要|考虑|重视|优先)?"
                    r"[^；。！？，,\n]{1,70}[。！!]?")
CHANGE_WORDS = re.compile(r"改了主意|改变了想法|改口|改为|现在(?:更|最|只|不再)|如今(?:更|最|不再)|不再考虑|转而|变得更")
HEADERS = re.compile(r"(?:性价比|商家服务|车辆状况|取还便捷性|补充说明|评价内容)\s*[:：]")
GENERIC = ("我的", "用户", "这次", "可能", "希望", "比较", "感觉", "认为", "整体", "体验",
           "很好", "服务", "质量", "态度", "问题", "满意", "需要", "下次", "推荐", "评价")


def signals(text):
    """Frozen for the original short-question study and alpha.24–26 replay."""
    clean = text.strip()
    cues = []
    if OTHER.search(clean):
        cues.append("speaker")
    if LIMIT.search(clean):
        cues.append("conditional_or_reported")
    if STATUS.search(clean):
        cues.append("resolution")
    if CHANGE.fullmatch(clean) and not cues:
        cues.append("before_after_wording")
    elif CHANGE_WORDS.search(clean):
        cues.append("possible_revision")
    return cues


# These route the next question only. Even a definite-sounding match cannot
# establish completion, non-completion, who decided, or a preference shift.
PROCESS = re.compile(r"到[账帐]|办妥|办好|退回|解决|处理|修复|退还|恢复正常|补发|受理|办结|办完|退款成功|退款中")
CONTINUITY = re.compile(r"(?:没(?:有)?|未曾?|并非|不曾|并不|从未|不(?:会|想|打算)?)(?:再|真[的正])?改(?:过|了|变了?)?(?:主意|想法|看法|口|偏好|选择|立场)"
                        r"|(?:想法|看法|主意|偏好|立场)(?:一直)?(?:没(?:有)?|未|不)(?:改)?变"
                        r"|(?:仍然|依然|照旧|还是|依旧)(?:更|最|只)?(?:在意|看重|关心|选择|优先|喜欢)")
INDIRECT = re.compile(r"假使|即使|转告|据称|也许|并不是|不算|不等于|不是说|还没决定|有人说|有人觉得"
                      r"""|[他她]们?(?:说|觉得|认为|表示|告诉我)|对我说|和我说|跟我说|据[^，。！？\n]{1,12}所说|[『』‘’"']""")
REVISIT = re.compile(r"改变了?(?:主意|想法|偏好|看法)|改了?(?:主意|口)"
                     r"|(?:改成|改为|现在|如今|转而)(?:更|最|只|先|不再)?(?:在意|关心|看重|喜欢|选择|考虑|重视|优先)")
# Short label, instruction for the model, open question for a human interview.
PROBES = {
    "progress_check": ("核实办理对象和进度", "先核实实际进度，不能据此推出结果或评价。",
                       "说的是哪件事？最后一次确认时进展到哪一步？还有哪些不确定？"),
    "continuity_check": ("核实原有考虑适用的范围", "保留否定和原有条件，不据此概括长期偏好。",
                         "当时是怎么考虑的？这些考虑现在还适用吗？"),
    "comparison_check": ("核对前后考虑和情境", "比较两端说法的对象和情境，保留仍适用的条件。",
                         "当时和现在各考虑什么？说的是同一件事吗？条件有无不同？"),
}


def neutral_signals(text):
    clean = unicodedata.normalize("NFKC", text).strip()
    cues = []
    if OTHER.search(clean):
        cues.append("speaker")
    # "没改主意" needs a scope check, not a request to explain a change.
    rest = CONTINUITY.sub(" ", clean)
    indirect_question = re.search(r"是否|会不会|能否",clean) and not CHANGE.fullmatch(clean)
    if LIMIT.search(rest) or INDIRECT.search(clean) or indirect_question:
        cues.append("conditional_or_reported")
    if not cues:
        if rest != clean:
            cues.append("continuity_check")
        elif CHANGE.fullmatch(clean) or REVISIT.search(clean):
            cues.append("comparison_check")
    if PROCESS.search(clean):
        cues.append("progress_check")
    return cues


def signals_for(text, version):
    if version in au.NEUTRAL_PROBE_VERSIONS:
        return neutral_signals(text)
    return signals(text)


def fragments(text, width=3):
    """Literal windows only. Never cross punctuation, fields or template boundaries."""
    require(type(width) is int and 2 <= width <= 8, "Invalid fragment size")
    normalized = HEADERS.sub(" ", unicodedata.normalize("NFKC", text).casefold())
    return {part[i:i+width] for part in re.findall(r"[\u4e00-\u9fff]+|[a-z]+", normalized)
            for i in range(len(part)-width+1)
            if len(set(part[i:i+width])) > 1 and not any(w in part[i:i+width] for w in GENERIC)}


def reviewed_details(bundle, wire, links):
    """Count literal details in the exact cited clauses. No other quote can supply one."""
    version = bundle.get("skill_version",au.VERSION)
    ev = bundle["evidence"]
    industry = bundle.get("industry_filter")
    sector = ab.target_industry(ev, industry)
    rows = {r["id"]: r for r in ev}
    book = sr.lookup(ev)
    visible = [au.date_value(r["date"]) for r in ev if r["industry"] == sector and
               r["kind"] == "verbatim" and cp.meaningful(r.get("text"))]
    latest = max(visible, default=None)
    atoms = dp.units(ev, wire, bundle["capability"]["level"], industry)
    report = []
    for a, link in zip(atoms, links, strict=True):
        require(link["delivered_path"] == a["path"] and link["kind"] == a["kind"],
                "Mismatch between judgement and reviewed position")
        if a["kind"] not in ("topic_hypothesis", "conditional_forecast", "attitude_estimate"):
            continue
        if link.get("support") == "lead_only":
            continue
        allowed = {source["ref"] for source in a["anchors"]} & set(link["reviewed_refs"])
        parts = clauses.clauses(a["text"])
        records = []
        for i,(part,clause) in enumerate(zip(parts, link["clauses"], strict=True)):
            refs = clause["source_refs"]
            require(clause["clause_index"] == i and set(refs) <= allowed, "Unbound reviewed clause")
            if clause["role"] == "historical_claim" or (a["kind"]=="attitude_estimate" and i):
                continue
            items = []
            for ref in refs:
                field = book[ref]
                if field.get("field") != "text":
                    continue
                row = rows[field["evidence_id"]]
                if row["industry"] != sector or row["kind"] != "verbatim":
                    continue
                text = field["value"]
                items.append({"ref": ref, "latest_visible_quote": au.date_value(row["date"]) == latest,
                              "literal_overlap": bool(fragments(part) & fragments(text)), "cues": signals_for(text, version)})
            if items:
                records.append({"clause": i, "quotes": items})
        if records:
            report.append({"kind": a["kind"], "path": a["path"], "clauses": records})
    method = NEUTRAL_METHOD if version in au.NEUTRAL_PROBE_VERSIONS else METHOD
    return {"method": method, "reviewed": report, "semantic_change_verified": False,
            "truncated": bundle["selection"]["visible_records_available"] > len(ev)}


def interview_notes(update):
    notes = []
    for entry in update["reviewed"]:
        name = {"topic_hypothesis":"关注点", "conditional_forecast":"条件反应",
                "attitude_estimate":"类别估计"}[entry["kind"]]
        if entry["kind"] != "attitude_estimate":
            name += " " + str(entry["path"][1]+1)
        for part in entry["clauses"]:
            quotes = part["quotes"]
            refs = "、".join(item["ref"] for item in quotes)
            mark = f'{name} · 第 {part["clause"]+1} 分句〔{refs}〕'
            text = []
            if entry["kind"] == "topic_hypothesis" and not any(v["literal_overlap"] for v in quotes):
                text.append("判断与引文未匹配到连续三字的非通用片段。可能是转述，请核对原有条件有没有遗漏。")
            if not any(v["latest_visible_quote"] for v in quotes):
                text.append("所引文字早于摘录中最近的同业原话。可追问现在是否仍适用。")
            cues = {c for v in quotes for c in v["cues"]}
            if "speaker" in cues:
                text.append("引文提及他人，先问清这个条件对谁重要。")
            if "conditional_or_reported" in cues:
                text.append("核实是否含假设、转述、纠正或例外。")
            if "resolution" in cues:
                text.append("核实处理结果是否真的改变了本人的选择。")
            if cues & {"before_after_wording", "possible_revision"}:
                text.append("请分别说出当时与现在的考虑，以及改变发生的情境。")
            text.extend(prompt[1] for key,prompt in PROBES.items() if key in cues)
            if text:
                notes.append(mark+"　"+"".join(text))
    if notes:
        notes.append("以上仅提示复查。连续字词不能判定原意，未引用的原话不补作本句依据。")
    return notes


def periods(archive, industry, split, cutoff):
    """Partition eligible records at the inclusive split. Always exclude the cutoff and beyond."""
    require(isinstance(industry,str) and industry in au.INDUSTRIES, "Choose one supported industry")
    start, end = map(au.date_value, (split,cutoff))
    require(start < end, "The update boundary must precede the cutoff")
    records = au.records_from(archive, end, industry)
    return tuple([r for r in records if (au.date_value(r["date"]) < start) == early]
                 for early in (True, False))


def _grade(group):
    scores = sorted({r["score"] for r in group if r["score"] is not None})
    unknown = any(r["score"] is None for r in group)
    state = ("empty" if not group else "conflict" if len(scores)>1 else "missing" if unknown else "known")
    return {"date": group[0]["date"] if group else None, "scores": scores, "state": state,
            "category": ab.segment(scores[0]) if state=="known" else None}


def _path(old, added):
    def groups(rows):
        dates = defaultdict(list)
        for row in rows:
            if row["kind"]=="survey":
                dates[au.date_value(row["date"])].append(row)
        return [_grade(dates[t]) for t in sorted(dates)]
    a,b = groups(old),groups(added)
    first = a[-1] if a else _grade([])
    last = b[-1] if b else _grade([])
    steps = [first, *b]
    if not a or not b or any(v["state"]!="known" for v in steps):
        change = "unresolved"
    elif first["category"] != last["category"]:
        change = "up" if first["scores"][0] < last["scores"][0] else "down"
    else:
        change = "same_score" if first["scores"]==last["scores"] else "within_category"
    return {"base":first, "added":b, "net_change":change,
            "category_crossings":sum(x["category"]!=y["category"] for x,y in zip(steps,steps[1:])
                                      if x["category"] and y["category"])}


def compare(archive, industry, split, cutoff, *, skill_version=au.VERSION):
    require(skill_version in au.UPDATE_VERSIONS, "Unsupported update version")
    method = NEUTRAL_METHOD if skill_version in au.NEUTRAL_PROBE_VERSIONS else METHOD
    a,b = periods(archive,industry,split,cutoff)
    prior=set()
    quotes=[]
    for period,rows in (("earlier",a),("added",b)):
        for row in rows:
            if row["kind"]!="verbatim" or not cp.meaningful(row.get("text")):
                continue
            phrase = unicodedata.normalize("NFKC",row["text"]).strip()
            quotes.append({"ref":f'V{len(quotes)+1:03d}', "date":row["date"],"period":period,
                           "text":row["text"],"repeat":phrase in prior,"cues":signals_for(row["text"],skill_version)})
            prior.add(phrase)
    return {"method":method,"skill":skill_version,"synthetic":archive.get("synthetic") is True,
            "industry":industry,"split":au.date_value(split).isoformat(),"cutoff":au.date_value(cutoff).isoformat(),
            "source_window_sha256":digest([a,b]),"survey_update":_path(a,b),"quotes":quotes,
            "explicit_opinion_change_verified":False,"model_calls":0}


def markdown(data):
    from interview_brief import plain
    change=data["survey_update"]
    def stamp(value):
        return au.date_value(value).isoformat(sep=" ").removesuffix("+08:00")
    def grade(row):
        if row["state"]=="empty":
            return "没有调查时点"
        when=stamp(row["date"])
        if row["state"]!="known":
            return when+"　"+("分数冲突" if row["state"]=="conflict" else "含缺分记录")
        return when+f'　{row["scores"][0]} 分（{dp.DIRECTIONS[row["category"]]}）'
    title="合成演示" if data["synthetic"] else "本机受限资料"
    lines=[f"# 新增经历与态度核对 · {title}", "",
           f'范围为{au.INDUSTRIES[data["industry"]]}。按北京时间，以 {stamp(data["split"])} 为新增起点，'
           f'不含 {stamp(data["cutoff"])} 及以后的记录。', "",
           "## 调查分数怎样变了", "", "- 起点前最近一次　"+grade(change["base"])]
    lines.extend("- 窗口内新增调查　"+grade(row) for row in change["added"])
    label={"up":"升档","down":"降档","same_score":"两端同分","within_category":"同档变分",
           "unresolved":"缺少可比的连续记录，暂不判断"}[change["net_change"]]
    lines.extend(["",f'两端比较为{label}。可比较的相邻时点中跨档 {change["category_crossings"]} 次。'
                  "反馈附分不再计票。分数不能解释变动原因。"])
    hints={"speaker":"核实是谁的经历或要求","conditional_or_reported":"核实假设、转述、否定或例外",
           "resolution":"区分事情解决与偏好改变","before_after_wording":"核对本人前后比较的对象与条件",
           "possible_revision":"核对说话人和前后立场"}
    hints.update({key:probe[0] for key,probe in PROBES.items()})
    for p,name in (("earlier","较早原话"),("added","新增原话")):
        lines.extend(["","## "+name,""])
        items=[q for q in data["quotes"] if q["period"]==p]
        if not items:
            lines.append("该时段未找到可用原话，不能补写当时的立场。")
        for item in items:
            notes=[hints[c] for c in item["cues"]]
            if item["repeat"]:
                notes.append("有相同措辞，不能当作独立的新理由")
            lines.append(f'- **{item["ref"]}**　{stamp(item["date"])}　'+plain(item["text"]))
            if notes:
                lines.append("  - "+"。".join(notes)+"。")
    if data["method"]==NEUTRAL_METHOD:
        prompts=["1. 能讲讲这两段时间各自的经历吗？当时有哪些选择？",
                 "2. 当时谁在做决定？有没有其他人的要求或临时限制？",
                 "3. 如果再选一次，哪些条件仍然适用？有没有不同的地方？"]
    else:
        prompts=["1. 请回忆这两段时间各自的一个具体场景，当时实际遇到什么限制？",
                 "2. 两次考虑的是同一件事吗？谁提出了这个要求？有没有当时适用、现在不适用的条件？",
                 "3. 如果需要重新选择，哪一步会让你改变主意？有没有一次恰好相反？"]
    lines.extend(["","## 研究员可向本人核实","",*prompts,"",
                  "保留原话中的否定、对象和例外。词面提示只供核对，未自动认定本人改口或预测下次评分。"
                  "同时点的调查和原话不能据此拼为同一事件。原话编号仅供本报告使用。"])
    return "\n".join(lines)+"\n"


def run(action, dest, root, buyer_id, industry, split, cutoff):
    from frequency import subject_check
    require(action in ("build","verify"), "Choose build or verify")
    dest=Path(dest).expanduser()
    require(not dest.is_symlink(), "Linked report directory")
    archive,_=au.load_archive(root,buyer_id)
    data=compare(archive,industry,split,cutoff)
    binding=dest/"subject-check.json"
    if action=="build":
        dest=new_dir(dest)
        au.write_new(binding,au.canonical(subject_check(buyer_id,secrets.token_hex(16)))+"\n")
    require(dest.is_dir() and not dest.stat().st_mode & 0o077, "Use a private directory")
    require(binding.is_file() and not binding.is_symlink(), "Missing subject binding")
    require({p.name for p in dest.iterdir()}==({"subject-check.json"} if action=="build" else
            {"subject-check.json","update.json","update.md"}),"Report files changed")
    token=au.read_object(binding)
    require(token==subject_check(buyer_id,token.get("salt")),"Different local subject")
    if action=="verify":
        previous=dest/"update.json"
        require(not previous.is_symlink() and previous.is_file(),"Missing or linked update file")
        stored=au.read_object(previous)
        if ((stored.get("method")==METHOD and stored.get("skill") in ("2027.0.0-alpha.24","2027.0.0-alpha.25","2027.0.0-alpha.26"))
                or (stored.get("method")==NEUTRAL_METHOD and stored.get("skill") in ("2027.0.0-alpha.27", "2027.0.0-alpha.28"))):
            data=compare(archive,industry,split,cutoff,skill_version=stored["skill"])
    for name,body in (("update.json",au.canonical(data)+"\n"),("update.md",markdown(data))):
        path=dest/name
        if action=="build":
            au.write_new(path,body)
        require(not path.is_symlink() and path.is_file() and path.read_bytes()==body.encode(),
                "Report or visible history changed")
    return {"verified":True,"synthetic":data["synthetic"],"model_calls":0,"read":"update.md"}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest="action",required=True)
    for action in ("demo","build","verify"):
        p=cmd.add_parser(action)
        p.add_argument("--dir",required=True,type=Path)
        if action!="demo":
            p.add_argument("--profiles-dir")
            p.add_argument("--buyer-id",required=True)
            p.add_argument("--industry",choices=sorted(au.INDUSTRIES),required=True)
            p.add_argument("--split",required=True)
            p.add_argument("--cutoff",required=True)
    a=parser.parse_args(argv)
    try:
        if a.action=="demo":
            args=(a.dir,ROOT/"examples/profiles","demo-rich","domestic_hotel","2025-09-25 10:00:00","2026-01-01")
            run("build",*args)
            info=run("verify",*args)
        else:
            info=run(a.action,a.dir,au.resolve_root(a.profiles_dir),a.buyer_id,a.industry,a.split,a.cutoff)
        print(json.dumps(info,ensure_ascii=False))
        return 0
    except (ValueError,OSError,TypeError,KeyError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else "Check local inputs and directory")


if __name__=="__main__":
    raise SystemExit(main())
