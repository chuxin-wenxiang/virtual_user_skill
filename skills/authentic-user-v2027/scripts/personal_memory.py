#!/usr/bin/env python3
"""Rebuild one person's evidence index from dated source rows. Never learn from model answers."""
from collections import defaultdict
import re
import unicodedata

import attitude_baseline as ab
import authentic_user as au
import claim_protocol as cp
import experience_update as eu
import source_registry as sr
from validation_workflow import require


METHOD = "personal-memory-v1"
NEUTRAL_METHOD = "personal-memory-v2"
TOPICS = dict(price="费用", network="网络", pickup_return="取还车", service="服务",
              cleanliness="清洁", questionnaire="问卷", refund="退款退订", compensation="赔付",
              deposit="押金", invoice="发票", confirmation="确认出票", credit_stay="信用住",
              battery="电量")
EXTRA = {
    "time": ("时间", r"等候|等待|准时|排队|分钟|小时|延误|迟到|延迟|及时|时效|晚点|时间"),
    "journey": ("行程", r"行程|中转|接驳|站点|位置|路线|距离|接机|送机|步行|目的地"),
    "change": ("更改", r"退改|变更|改签|改期|取消|改票|改订单"),
    "room": ("入住", r"入住|房间|房型|隔音|床垫|退房|噪音|前台|安静"),
    "vehicle": ("车辆", r"车况|油量|轮胎|车型|座椅|车辆|车内|里程"),
    "rules": ("条款", r"告知|说明|展示|描述|写明|条款|规则|明细|透明|公示"),
}
TOPICS.update({k: v[0] for k, v in EXTRA.items()})
EXPECT = re.compile(r"以为|本来|原本|说好|明明|承诺|约定|预期|没想到|宣传|标明|标注|写的|却|不符|超出")
CONTROL = re.compile(r"不得不|只能|没办法|没得选|无法|不允许|限制|不让|不能|没法|必须|来不及|赶时间|被迫")
STABILITY = re.compile(r"一向|一贯|一直|以前也|每次|总是|经常|又遇到|再次|偶尔|这一次|仅这次|第一次|临时|碰巧")
DENIAL = re.compile(r"不(?!错)|没|未|无|从来没|并非|除非|只是|只有|仅限|但|除了|反而|否则|也许|暂时")
UNFINISHED = re.compile(r"(?:还没|没有|未曾|尚未|未能|并未|并没有|没|未|不).{0,6}(?:解决|处理|到账|修复|退还|退回)|(?:解决|处理)不了")
PREFERENCE = re.compile(r"(?:我|本人)(?:现在|这次|更|最|一直|还是|仍然|只){0,3}(?:在意|关心|看重|选择|优先|希望|想要|宁愿|宁可|愿意)")
CUES = {
    "speaker":"区分说话人", "conditional_or_reported":"假设或转述待核",
    "resolution":"核实处理进度", "unfinished":"核实是否仍未处理",
    "before_after_wording":"一句中的前后自述待核", "possible_revision":"核实有无改口",
    "limit":"保留否定和例外", "choice":"核实本人取舍", "expectation":"核实预期与实际",
    "constraint":"核实当时可选项", "recurrence":"核实发生范围",
}
# Triggered probes, never weights, model outputs, tags, or diagnostic scores.
LEGACY_PROBES = {
    "speaker": ("他人意见与本人选择分开。", "当时分别是谁提出了什么要求？如果独自决定，会怎样选？"),
    "expectation": ("只有事前标准与实际结果都明示才谈落差。", "当时原先预期怎样？实际怎样？换个标准还会有同样感受吗？"),
    "constraint": ("受限选择不能写成自愿偏好。", "当时有哪些可行选择？如果限制解除，哪些选择会改变？"),
    "resolution": ("事情处理与评价恢复分开。", "后来事情有何进展？进展前后，你各自怎样评价？"),
    "unfinished": ("先核对办理状态，不能预设已解决。", "你最后一次确认时，事情进行到哪一步？哪些还不确定？"),
    "recurrence": ("区分一次情境与反复出现的条件。", "还有哪次是在类似条件下？有没有相反的经历？"),
    "before_after_wording": ("区分同一条件下改口与对象切换。", "前后说的是同一个条件吗？什么情况下你仍会按以前的标准选？"),
    "possible_revision": ("先核对是否为本人当下改口。", "这次和上一次分别是怎样取舍的？适用的场景是否相同？"),
    "choice": ("用真实取舍核对态度与行动的差别。", "最近一次实际怎么选的？有没有一次说得相似、选择却不同？"),
}
# Keep old response files byte-reproducible, including their questions.
PROBES = {
    "speaker": ("他人意见与本人选择分开。", "当时有哪些人参与？你自己是怎么考虑的？"),
    "expectation": ("事前标准与实际结果都明示才谈落差。", "事前有没有具体预期？当时实际发生了什么？"),
    "constraint": ("受限选择不能写成自愿偏好。", "当时有哪些可行选择？如果条件不同，你会怎样考虑？"),
    "recurrence": ("区分一次情境与反复出现的条件。", "还有没有类似或不同的经历？当时的条件怎样？"),
    "choice": ("分开核实本人取舍与实际行动。", "当时是怎么考虑的？后来有没有实际作出选择？"),
    **{key:(instruction,question) for key,(_,instruction,question) in eu.PROBES.items()},
}
CUES.update({key:probe[0] for key,probe in eu.PROBES.items()})


def probes_for(data):
    return PROBES if data["method"] == NEUTRAL_METHOD else LEGACY_PROBES


CONTEXTS = {
    "similar":"两端有相似用词。核对同一具体条件下的取舍是否相反，或只是描述结果不同。",
    "different":"前后提及不同环节。先查情境或可选项是否变了，不能把换场景当成改口。",
    "unsure":"缺少可直接比较的具体情境。先保留有依据的局部条件，不概括稳定倾向。",
}
REVIEW = ("记忆索引只供查找。分句不得用索引、其他原话或心理机制给未选字段补证。"
          "检查选择是否受限制，预期、结果与评价是否各有原文，单次表述是否被写成稳定特质。")


def cues(text, *, neutral=True):
    """High recall flags. A match is not a finding about a speaker, sentiment or intent."""
    result = eu.neutral_signals(text) if neutral else eu.signals(text)
    if not neutral and UNFINISHED.search(text):
        result = [x for x in result if x != "resolution"]
        result.append("unfinished")
    for key, rule in (("limit", DENIAL), ("choice", PREFERENCE), ("expectation", EXPECT),
                      ("constraint", CONTROL), ("recurrence", STABILITY)):
        if neutral and key == "choice" and any(k in result for k in (
                "speaker","conditional_or_reported","continuity_check","comparison_check")):
            continue
        if rule.search(text):
            result.append(key)
    return result


def literal(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold())


PATHS = {
    "new":"新增话题，先核实原来如何考虑", "older":"旧条件，等待确认是否沿用",
    "echo":"措辞重复，不增加独立支持", "speaker":"先分清谁在作选择",
    "boundary":"先核对例外、假设和发生条件", "process":"核对进展与评价是否同步",
    "compare":"核实前后选择与条件是否相同", "revision":"核实是否在相同条件下改口", "parallel":"两端都有提及，核对取舍是否相同",
}


def trace(items):
    """Route a topic to a check. No old preference can be erased by this routing."""
    old = [e["ref"] for e in items if not e["recent"]]
    new = [e for e in items if e["recent"]]
    checks = {k for e in items for k in e["check"]}
    if not new:
        route = "older"
    elif not old:
        route = "new"
    elif all(e["repeat_of"] in old for e in new):
        route = "echo"
    elif "speaker" in checks:
        route = "speaker"
    elif checks & {"unfinished","resolution","progress_check"}:
        route = "process"
    elif checks & {"conditional_or_reported","continuity_check"}:
        route = "boundary"
    elif any("comparison_check" in e["check"] for e in new):
        route = "compare"
    elif any("before_after_wording" in e["check"] for e in new):
        route = "revision"
    elif checks & {"limit","constraint"}:
        route = "boundary"
    else:
        route = "parallel"
    return {"earlier":old, "recent":[e["ref"] for e in new], "check":route,
            "distinct_wording_dates":len({e["date"] for e in items if not e["repeat_of"]})}


def index(surveys, quotes, *, partial=False, neutral=True):
    """Use only dated survey scores and quoted text. Never join feedback to a survey."""
    refs = set()
    def stamp(row):
        ref = row["ref"]
        require(isinstance(ref, str) and re.fullmatch("[FSV][0-9]{3,}", ref)
                and ref not in refs, "Expected unique catalogue references")
        refs.add(ref)
        return au.date_value(row["date"]).isoformat()

    votes = defaultdict(list)
    for row in surveys:
        day = stamp(row)
        score = row["score"]
        require(score is None or type(score) is int and 0 <= score <= 10, "Invalid survey score")
        votes[day].append(row)
    trail = []
    for day, group in sorted(votes.items()):
        scores = sorted({row["score"] for row in group if row["score"] is not None})
        known = len(scores) == 1 and all(row["score"] is not None for row in group)
        trail.append({"date":day, "refs":[r["ref"] for r in group],
                      "state":"known" if known else "conflict" if len(scores)>1 else "missing",
                      "grade":ab.segment(scores[0]) if known else None})
    path = "unresolved"
    if not partial and len(trail) >= 2 and all(t["grade"] for t in trail[-2:]):
        first, last = (r["grade"] for r in trail[-2:])
        order = ("detractor", "passive", "promoter")
        path = "same" if first == last else "up" if order.index(first)<order.index(last) else "down"

    text_rows = []
    for row in quotes:
        day = stamp(row)
        if cp.meaningful(row["text"]):
            text_rows.append((day, row["ref"], row["text"]))
    wording, episodes, topics = {}, [], defaultdict(list)
    latest = max((d for d,_,_ in text_rows), default=None)
    for day, ref, text in sorted(text_rows):
        value = literal(text)
        # Shared subject matter is not agreement. Never count a copied phrase as an independent vote.
        names = sr.topics(text) | {k for k,(_,rule) in EXTRA.items() if re.search(rule,text)}
        item = {"ref":ref, "date":day, "recent":day==latest, "repeat_of":wording.get(value),
                "topics":sorted(names), "check":cues(text,neutral=neutral)}
        wording.setdefault(value, ref)
        episodes.append(item)
        for name in names:
            topics[name].append(item)
    links = {k:trace(items) for k, items in sorted(topics.items())}
    return {"method":NEUTRAL_METHOD if neutral else METHOD, "partial":partial, "surveys":trail, "last_step":path,
            "episodes":episodes, "topics":links, "attitude_change_confirmed":False}


def from_bundle(bundle):
    """Do not reach into a profile, even if a more recent record exists there."""
    evidence = bundle["evidence"]
    sector = ab.target_industry(evidence, bundle.get("industry_filter"))
    if sector is None:
        return None
    catalogue = {(x["evidence_id"], x["field"]):x["ref"] for x in sr.catalogue(evidence)["fields"]
                 if x["ref"].startswith("F")}
    surveys, quotes = [], []
    complete = bundle["selection"]["visible_records_available"] == len(evidence)
    for r in evidence:
        if r["industry"] != sector:
            continue
        if r["kind"] == "survey":
            if r["score"] is None:
                complete = False
                continue
            surveys.append(dict(date=r["date"], score=r["score"], ref=catalogue[r["id"],"score"]))
        elif (r["id"],"text") in catalogue:
            quotes.append(dict(date=r["date"], text=r["text"], ref=catalogue[r["id"],"text"]))
    return index(surveys, quotes, partial=not complete,
                 neutral=bundle.get("skill_version",au.VERSION) in au.NEUTRAL_PROBE_VERSIONS)


def from_view(view):
    """Research view with one score per survey timestamp, no source identifiers."""
    votes = []
    for r in view["surveys"]:
        require(len(r["scores"]) == 1, "Need a single visible survey score")
        votes.append({"date":r["date"], "score":r["scores"][0], "ref":r["ref"]})
    # Freeze the study arms to the alpha.25 protocol, even in later readers.
    return index(votes, view["feedback"], neutral=False)


def triggered(episodes, probes=None):
    if probes is None:
        probes = LEGACY_PROBES | PROBES
    return {k:[e["ref"] for e in episodes if k in e["check"]]
            for k in probes if any(k in e["check"] for e in episodes)}


def hint(item):
    words = [TOPICS[k] for k in item["topics"]] + [CUES[k] for k in item["check"]]
    if item["repeat_of"]:
        words.append("措辞重复于"+item["repeat_of"])
    return item["ref"] + ("（"+"，".join(words)+"）" if words else "（读原句）")


def context_check(data):
    """Locate comparable language. A shared keyword alone cannot establish a shared situation."""
    if not data or data["partial"]:
        return "unsure"
    group = data["topics"].values()
    if any(t["earlier"] and t["recent"] and t["check"]!="echo" for t in group):
        return "similar"
    if any(t["earlier"] for t in group) and any(t["recent"] for t in group):
        if not any(t["earlier"] and t["recent"] for t in group):
            return "different"
    return "unsure"


PERIOD_REVIEW = ("逐句核对较早条件和后来表态各自的原文。近期没再提、换了对象或只说办完，"
                 "都不支持撤销旧条件。用同一次调查的文字解释该次分数后，不得再把它当成之后的新经历。"
                 "声称最近几次调查怎样，须由该分句所引调查评分逐期支持，附分和标签不能补缺。")


def period_guide(data, scope):
    """Route to competing evidence periods without ranking people or inventing a change."""
    require(scope in ("priority", "attitude"), "Unknown memory scope")
    if not data or not data["episodes"]:
        return "缺少同业原话。保留未知，不能用评分、标签或办理状态补出本人立场。"
    lines = ["先分别核对旧条件和新陈述，再作答。先前说过的限制不会因后来没提就失效。"
             "只引用确实支持本句的字段，不能为了覆盖两期强行拼接。"]
    if data["partial"] or not data["surveys"]:
        lines.append("调查或摘录不全，无法定位新增经历。")
    else:
        last = data["surveys"][-1]["date"]
        for label, matches in (
            ("早于末次调查", lambda d: d < last),
            ("与末次调查同时", lambda d: d == last),
            ("记录时间在末次调查之后", lambda d: d > last),
        ):
            refs = [e["ref"] for e in data["episodes"] if matches(e["date"])]
            if refs:
                lines.append(label+"　"+"、".join(refs))
        lines.append("档案时间只用于排序。同刻原话不算后来的证据。须另查来源的独立时间和当时可见性。")
    lines.append("用实际选中的调查评分支撑次数和最近时点。引用放在编号字段。超过引用上限时缩小概括范围。")
    if scope == "priority":
        lines.append("先定位最直接回答问题的那句本人原话，再写一个具体条件。不能把时间更近、反复出现"
                     "或一句话容易解释，单独当成更重要的依据。两个条件各有支持且无法排序时说清各自情境。")
        lines.append("核对换成同分同标签的另一个人后，哪一条具体限制就不再成立。"
                     "没有可区分的细节时不替本人排序。")
    else:
        lines.append("分别核实过去的原话、之后实际发生的事、当时能见到的本人新说法。"
                     "只有进度时先问后来怎么评价，只有新评分时先问原来的要求是否还适用。")
        lines.append("沿用上次档位只是一种历史对照。缺少同一对象、相似情境下的本人新表态，"
                     "不能据此断定态度延续或逆转。")
    return "\n".join(lines)


def guidance(data, scope, *, behavior, limited=False, detail=False):
    """Citation locators and checks only. No scores, baseline answer or user strings in policy."""
    require(scope in ("priority", "attitude") and type(behavior) is bool and type(limited) is bool, "Unknown memory task")
    if data is None:
        return "多行业未分开，不能合并成一段个人经历。"
    lines = ["个人记忆索引只定位原始字段。只引用实际支持本句的原始编号。话题相同不代表立场相同。"]
    if data["partial"]:
        lines.append("摘录或分数不完整，不能推断连续性、最近变化或完整频次。")
    votes = data["surveys"]
    if votes:
        lines.append("可见调查由早到晚，同一时点用加号连接。"+
                     " → ".join("+".join(e["refs"]) for e in votes))
    for recent, label in ((False,"较早原话"), (True,"最后可见原话")):
        group = [hint(e) for e in data["episodes"] if e["recent"]==recent]
        if group:
            lines.append(label+"　"+"、".join(group))
    if any(not e["recent"] for e in data["episodes"]):
        for k, pair in data["topics"].items():
            if pair["earlier"] and pair["recent"]:
                lines.append(TOPICS[k]+"　"+"、".join(pair["earlier"])+" → "+
                             "、".join(pair["recent"])+"　"+PATHS[pair["check"]]+"。")
        if votes and not data["partial"] and data["last_step"] in ("up","down"):
            lines.append("末两次可见调查跨档。核实哪项具体条件仍在、哪项只发生一次。不可把同刻原话当成后来表态。")
    if limited:
        lines.append("当前只有有限证据。只核对历史原话里的对象、限制和例外。允许有据的条件反应，"
                     "禁止填关注点假设或下次类别估计。hypotheses 留空，prediction 必须为 null。")
    elif detail and scope == "priority":
        lines.append("先核对一项具体取舍。旧条件与新情境并存时，只谈本题适用的一项。保留反例，不靠照抄字词显示个人差异。")
    elif scope == "priority":
        lines.append("先比较两端。找到一句只适合此人的具体条件，把原文中最有区别的短语嵌入假设，"
                     "保留否定。新说法若只补充场景，保留仍适用的旧条件。改口有直接依据才替换。")
    else:
        lines.append("分开判断评分跨档和本人改口。比较新档延续、回到早期档以及材料不足，"
                     "找出最能区分它们的本人依据。只对能区分的部分下判断，不能靠出现先后补因果。")
    if behavior:
        lines.append("以下只作反证检查，不输出心理标签。想一想条件不变或解除时，哪种解释仍成立。"
                     "人物、条件或时点不同就缩小结论，不能用机制补写原文。")
        lines.append(CONTEXTS[context_check(data)])
        probes = probes_for(data)
        for k, refs in triggered(data["episodes"], probes).items():
            lines.append("、".join(refs)+"　"+probes[k][0])
        if limited:
            lines.append("只把相反解释用于核实已有条件。原话没说的反应留作未知。")
        elif scope == "attitude":
            if data["last_step"] in ("up","down"):
                lines.append("若能从两端区分一次例外与持续改变，按仍适用的条件估计。"
                             "不能仅因跨档就放弃判断，也不能只因最近就选它。")
            lines.append("分别核对新档是否有延续条件、反向证据是否已出现。"
                         "不确定与完全无依据要分开，允许低置信估计的题有支持才估计。")
        else:
            lines.append("把反例当作核对，不扩写第二个理由。找不到特定条件就保留未知。")
    return "\n".join(lines)


def reviewed(bundle, update):
    """Use the accepted clause links, never the broader pre-generation topic index."""
    book = sr.lookup(bundle["evidence"])
    checks, coverage = [], []
    # Dates from the selected, same-industry excerpt only determine whether two
    # periods are available. No unreviewed field is appended to the citations.
    index_data = from_bundle(bundle)
    method = NEUTRAL_METHOD if bundle.get("skill_version",au.VERSION) in au.NEUTRAL_PROBE_VERSIONS else METHOD
    probes = PROBES if method == NEUTRAL_METHOD else LEGACY_PROBES
    episodes = {e["ref"]:e for e in index_data["episodes"]} if index_data else {}
    two_periods = any(not e["recent"] for e in episodes.values())
    for unit in update["reviewed"]:
        for part in unit["clauses"]:
            sides = {"earlier":[], "recent":[]}
            overlap = {"earlier":False, "recent":False}
            for source in part["quotes"]:
                ref = source["ref"]
                require(ref in episodes and episodes[ref]["recent"] is source["latest_visible_quote"],
                        "Reviewed quote and selected industry or period disagree")
                side = "recent" if episodes[ref]["recent"] else "earlier"
                sides[side].append(ref)
                overlap[side] |= source["literal_overlap"]
                field = book[ref]
                require(field["field"]=="text", "Only a reviewed quotation can supply a probe")
                keys = episodes[ref]["check"]
                checks.append({"path":unit["path"], "clause":part["clause"], "ref":ref,
                               "checks":[key for key in probes if key in keys],
                               "earlier":not source["latest_visible_quote"]})
            if two_periods and sides["recent"]:
                repeated = all(episodes[r]["repeat_of"] and not episodes[episodes[r]["repeat_of"]]["recent"]
                               for r in sides["recent"])
                coverage.append({"path":unit["path"], "clause":part["clause"], **sides,
                                 "literal_overlap":overlap, "repeated_recent":repeated})
    return {"method":method, "reviewed":checks, "period_checks":coverage,
            "verified_change":False, "writes_to_profile":0}


def period_notes(audit):
    """Question only the scope of a cited clause. Missing literal overlap may be paraphrase."""
    groups = defaultdict(list)
    for check in audit["period_checks"]:
        group, *pos = check["path"]
        name = {"hypotheses":"关注点", "reactions":"条件反应", "prediction":"类别估计"}[group]
        if pos:
            name += " " + str(pos[0]+1)
        recent = "、".join(check["recent"])
        if check["earlier"]:
            origin = "较早〔"+"、".join(check["earlier"])+"〕与最近〔"+recent+"〕"
        else:
            origin = "仅引摘录中最近的原话〔"+recent+"〕"
        if check["repeated_recent"]:
            prompt = "最近引文与较早文字重复。请核实是否同一次经历，不增加独立支持。"
        elif not check["earlier"]:
            if audit["method"] == NEUTRAL_METHOD:
                prompt = "可问“以前做选择时考虑了什么？今天哪些条件仍适用？有没有不同？”"
            else:
                prompt = "可问“以前做选择时考虑了什么？今天哪些条件仍适用，哪些有变化？”"
        elif not all(check["literal_overlap"].values()):
            prompt = "至少一端未匹配到连续三字的非通用片段。请核对意译、否定和适用条件。"
        else:
            prompt = "请核实两次说的是谁的选择，条件是否可比，哪些仍适用。"
        groups[name,origin,prompt].append(str(check["clause"]+1))
    lines = [name+" · 第 "+"、".join(indices)+" 分句　"+origin+"。"+prompt
             for (name,origin,prompt),indices in groups.items()]
    if lines:
        lines.append("以上只比较各分句引用的同业原话在摘录中的时间。未提及不等于放弃，字面重合不能证明态度变化。")
    return lines


def notes(audit):
    lines = period_notes(audit)
    seen = set()
    for check in audit["reviewed"]:
        for key in check["checks"]:
            if (check["ref"],key) not in seen:
                seen.add((check["ref"],key))
                lines.append("〔"+check["ref"]+"〕"+probes_for(audit)[key][1])
    if lines:
        lines.insert(0,"先让本人自由回忆。以下只列实际引用触发的核实问题，不预设发生了转变。")
    return lines
