"""Local display checks for an already reviewed, scoped interview.

These annotations never add a reference, verify an opinion, change a verdict,
or reach outside the selected evidence. All time comparisons use absolute time.
"""
import re
import unicodedata

import attitude_baseline as ab
import authentic_user as au
import clause_review as clauses
import decision_protocol as dp
import source_registry as sr

VERSION = "interview-context-v1"
PRIORITY = """从本人的原话保留一个能区分同类经历的具体细节，例如发生在哪一步、受什么限制或如何取舍。没有这样的原话，保留待核实问题。不把行业、标签、文风或重复用词当作个人特征。"""
FORECAST = """只把可见历史当作过去。未来反馈、时间和附分都未知，不写成看过后续内容。只陈述自己逐句引到的调查时点，不由几笔分数推断全部或多数。不要按同日给调查配对文字反馈。
把早于、同一时点、严格晚于最近有分调查的原话分开。相同时间不是后来表态。主张后来改变要核对本人原先和后来的具体立场、对象和情境。单有较新的文字或分数变化不能证明改口。"""
REVIEW = """对照该分句的实际字段。未见的目标反馈不能当历史事实。区分调查和反馈附分。逐句清点调查时点，不能借全窗统计给缺少引用的理由补证。只有同一时点的文字不能说明后来改口。若本人确实表述改变，核对比较对象、前后顺序、原话和相反线索。没有明确表态时，保留变化未知。"""

# Warnings on narrow, literal statements only. Do not auto-reject based on keywords.
_COUNT = re.compile(r'(?<![第0-9一二三四五六七八九十百千万两])'
                    r'([1-9][0-9]{0,3}|[二三四五六七八九]十[一二三四五六七八九]?|十[一二三四五六七八九]?|[一二三四五六七八九两])'
                    r'\s*(?:个|次|条)\s*(?:(?:不同|独立)的?)?(?:同业)?(?:NPS\s*)?'
                    r'(?:调查|问卷|评分时点|评分(?!标准|规则|说明))', re.I)
_ALL = re.compile(r'(?:调查|问卷|调查时点).{0,9}(?:均为|全为|都是|均是|全部为|一直是)|'
                  r'(?:全部|所有|每次|每一次)(?:同业)?(?:调查|问卷)')
_SUBSET = re.compile(r'所引|列出|所列|已列|本句引用|这[两三四五六七八九十0-9]|'
                     r'(?:多次|几次|部分|多份|某些|几份|某次)(?:同业)?(?:调查|问卷)')
_MAJORITY = re.compile(r'(?<![0-9])(9\s*[-–—至到~]\s*10|7\s*[-–—至到~]\s*8|0\s*[-–—至到~]\s*6|'
                       r'不推荐|推荐|观望|promoter|passive|detractor)\s*(?:分|类|者|档)?\s*(?:占多数|过半)', re.I)
_TARGET = re.compile(r'(?:留出|隐藏|待预测)(?:的)?[\u4e00-\u9fff]{0,6}?(?:反馈|调查|评分|问卷)'
                     r'[^，；。！？]{0,16}?(?:时点附近|关联|对应|多次评分|调查时点|给出|均[为有呈]|呈现|为主|'
                     r'表达|已经|语气|集中于|重合|[是为][0-9]|附分[是为])')
_UNKNOWN = re.compile(r'不确定|无法确认|未能?确认|尚未|未(?:直接|明确|曾|能)?(?:给出|提供|显示|披露|看到|见到)|不能确认|不明|'
                      r'未知|无法确定|假如|如果|是否|可能会|假设')
_WORDS = "零一二三四五六七八九"


def number(token):
    token = token.replace("两", "二")
    if token.isascii():
        return int(token)
    if token.startswith("十"):
        return 10 + (_WORDS.index(token[1]) if len(token) == 2 else 0)
    if len(token) > 1:
        return 10*_WORDS.index(token[0]) + (_WORDS.index(token[2]) if len(token) > 2 else 0)
    return _WORDS.index(token)


def scope_flags(text, times, available=None, *, truncated=False):
    """times maps cited survey timestamps to distinct valid scores.

    The count of available timestamps may identify omitted scope. Uncited
    values never enter the calculation or supply support to a statement.
    """
    compact = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    flags = []
    if _TARGET.search(compact) and not _UNKNOWN.search(compact):
        flags.append("unknown_target")
    counts = [m for m in _COUNT.finditer(compact)
              if not (m[0].endswith("评分") and compact[:m.start()].endswith(("反馈附的", "反馈所附的", "反馈的附带")))]
    if any(number(m[1]) > len(times) for m in counts):
        flags.append("insufficient_timestamps")
    if (_ALL.search(compact) and (truncated or available is None or len(times) < available)
            and not _SUBSET.search(compact) and not counts):
        flags.append("incomplete_range")
    for match in _MAJORITY.finditer(compact):
        if compact[:match.start()].endswith(("并非", "并不是", "不能说", "无法确认", "不确定", "假如", "如果")):
            continue
        label = match[1].lower()
        category = next((c for c, zh in dp.DIRECTIONS.items() if label in (zh,c)), None)
        if not category:
            category = ab.segment(int(label[0]))
        if not times or None in times or any(len(scores) != 1 for scores in times.values()):
            flags.append("unknown_majority")
        elif 2*sum(ab.segment(next(iter(scores))) == category for scores in times.values()) <= len(times):
            flags.append("no_majority_in_citations")
    return list(dict.fromkeys(flags))


def time_group(reference, stamp):
    if reference is None or stamp is None:
        return "unresolved"
    return "earlier" if stamp < reference else "same" if stamp == reference else "later"


def time_counts(reference, stamps):
    out = dict.fromkeys(("earlier", "same", "later", "unresolved"), 0)
    for stamp in stamps:
        out[time_group(reference, stamp)] += 1
    return out


def context(bundle, wire, links):
    """Deliver scoped annotations bound to actual reviewed clauses, not candidate guesses."""
    evidence = bundle["evidence"]
    book = sr.lookup(evidence)
    rows = {r["id"]: r for r in evidence}
    sector = bundle.get("industry_filter")
    card = ab.card(evidence, sector)
    domain = card["industry"]
    selected = bundle["selection"]
    cut = selected["visible_records_available"] > len(evidence)
    missing_end = selected.get("context_audit", {}).get("latest_survey_context", {}).get("status") == "budget_excluded"
    reference = au.date_value(card["latest_date"]) if card["status"] == "available" and not missing_end else None

    def same_industry(row):
        return domain is not None and row.get("industry") == domain

    def instant(row):
        return au.date_value(row["date"]) if row.get("date") else None

    def record(ref):
        return rows[book[ref]["evidence_id"]]

    visible = [instant(row) for row in evidence if same_industry(row) and row["kind"] == "verbatim"
               and str(row.get("text") or "").strip()]
    total = len({instant(r) for r in evidence if r["kind"] == "survey" and same_industry(r)}) if domain else None
    components = []
    timing = None
    atoms = dp.units(evidence, wire, bundle["capability"]["level"], sector)
    for atom, link in zip(atoms, links, strict=True):
        dp.require(link["kind"] == atom["kind"] and link["delivered_path"] == atom["path"],
                   "Delivered component and citations differ")
        parts = clauses.clauses(atom["text"])
        marks = []
        for i, (part, clause) in enumerate(zip(parts, link["clauses"], strict=True)):
            refs = clause["source_refs"]
            dp.require(clause["clause_index"] == i and set(refs) <= set(link["reviewed_refs"])
                       and set(refs) <= {a["ref"] for a in atom["anchors"]},
                       "Mismatched reviewed clause")
            times = {}
            for ref in refs:
                row = record(ref)
                if book[ref]["field"] == "score" and row["kind"] == "survey" and same_industry(row):
                    stamp = instant(row)
                    if stamp is not None:
                        times.setdefault(stamp, set()).add(book[ref]["value"])
            flags = scope_flags(part, times, total, truncated=cut)
            if flags:
                marks.append({"clause": i, "cited_survey_times": len(times), "checks": flags})
        components.append({"path": atom["path"], "warnings": marks})
        if atom["kind"] == "attitude_estimate":
            cited = link["clauses"][0]["source_refs"]
            texts = [ref for ref in cited if book[ref]["field"] == "text"
                     and record(ref)["kind"] == "verbatim" and same_industry(record(ref))]
            stamps = {ref: instant(record(ref)) for ref in texts}
            timing = {"cited_by_estimate": time_counts(reference, stamps.values()),
                      "cited_text_timing": {ref: time_group(reference, stamp) for ref, stamp in stamps.items()},
                      "includes_origin": reference is not None and set(card["source_refs"]) <= set(cited)}
    return {"method": VERSION, "components": components, "selected_excerpt": cut,
            "reference_status": "latest_excluded" if missing_end else card["status"],
            "visible_feedback": time_counts(reference, visible), "estimate": timing,
            "explicit_opinion_change_verified": False, "semantic_accuracy_verified": False}


MESSAGES = {
    "insufficient_timestamps": "分句所引调查时点不足以核实声称的次数",
    "incomplete_range": "仅凭所引分数难以核实全部时点，需核对是否有遗漏",
    "unknown_target": "目标反馈尚不可见，不能当作历史事实",
    "unknown_majority": "缺少可比较的调查时点，不能确认过半",
    "no_majority_in_citations": "按所引调查时点计算，所说档位未过半",
}


def host_rules(scope):
    return {"priority": PRIORITY, "attitude": FORECAST}.get(scope, "")


def priority_probe(links):
    """Check competing readings without disclosing a model's choices to the speaker."""
    eligible = [set(link["reviewed_text_refs"]) for link in links
                if link["kind"] == "topic_hypothesis" and link.get("support") == "quote_linked"]
    if not eligible:
        return None
    if len(eligible) == 1:
        return "先不提候选解释。可问“能讲讲当时哪一步影响了决定吗？有没有相似的经历，最后却选得不同？”"
    if set.intersection(*eligible):
        return ("两个关注点共用原话，不能当作两次独立表态。"
                "可问“当时决定选它的关键是什么？还有哪些事只是顺带提到？”")
    return ("两个关注点各有引文，先核实本人是否实际比较过。"
            "可问“当时需要在几件事之间取舍吗？如果有，最后是怎么选的？”")


def warnings(component):
    result = []
    for mark in component["warnings"]:
        label = f'分句 {mark["clause"] + 1} 引用了 {mark["cited_survey_times"]} 个同业调查时点'
        result.append(label + "，" + "，".join(MESSAGES[k] for k in mark["checks"]) + "。")
    return result


def time_notes(data):
    if data["reference_status"] != "available":
        return ["缺少可用的最近同业调查起点。不能判定原话相对于它的先后，也不能确认本人改口。"]
    def line(label, counts):
        return (f'{label}有 {counts["earlier"]} 条更早、{counts["same"]} 条同时、'
                f'{counts["later"]} 条更晚、{counts["unresolved"]} 条时间不明。')
    visible = data["visible_feedback"]
    notes = [line("相对选中记录中最近一次有分的同业调查，反馈原话", visible)]
    item = data["estimate"]
    if item:
        cited = item["cited_by_estimate"]
        notes.append(line("估计首句实际引用的同业原话", cited))
        labels = {"earlier":"较早", "same":"同一时点", "later":"严格更晚", "unresolved":"时间不明"}
        for when, name in labels.items():
            refs = [ref for ref, group in item["cited_text_timing"].items() if group == when]
            if refs:
                notes.append(name+"的原话见〔"+"、".join(refs)+"〕。")
        if not item["includes_origin"]:
            notes.append("首句未引用完整的调查起点。")
        if cited["later"]:
            notes.append("有更晚的引用。请核对说话人、对象和前后立场，确认本人是否确实表达了改变。")
            if not (cited["earlier"] or cited["same"]):
                notes.append("首句没有引用起点当时或更早的原话。先请本人回忆当时的考虑，不能用分数代填原立场。")
        elif visible["later"]:
            notes.append("有更晚的原话，但估计首句没有采用。不能自动补作它的依据。")
    if not visible["later"]:
        notes.append("所选材料没有更晚的原话。同时点记录不能说明后来改口，历史延续也可能出错。")
    notes.append("本人是否明确改口仍待核实。可问“当时怎样想的？现在有哪些相同或不同？”")
    return notes
