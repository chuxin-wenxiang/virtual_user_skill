#!/usr/bin/env python3
"""Local evidence review between a survey and an exclusive cutoff. No model or network."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import secrets
import unicodedata

import authentic_user as au
from frequency import subject_check
from interview_brief import plain
import personal_memory as pm
from validation_workflow import digest, new_dir, require


ROOT = Path(__file__).resolve().parents[1]
FORMAT = "independent-history-v1"
EVENTS = {"refund_requested": "提出退款申请", "refund_completed": "退款流程办结",
          "service_contact": "客服接触", "change_requested": "提出改期申请",
          "ticket_issued": "出票", "check_in": "办理入住", "check_out": "办理离店",
          "vehicle_picked_up": "实际取车", "vehicle_returned": "实际还车"}
SOURCES = {"survey": "原问卷文字", "review": "交易评价", "message": "本人消息", "interview": "本人逐字答复",
           "followup_survey": "另一次问卷的本人填空"}
RULES = {
    "thin": "表述太短，先核实所指，勿推断本人取舍。",
    "person_only": "只能核到本人答复。没有对应订单，请先核实谈的是实际经历还是设想。",
    "earlier": "只保留旧条件，缺少可比较的后来原话。",
    "new_context": "新情境，缺少同一对象和条件的早期原话。先核对情境。",
    "repeated": "文字与先前相同，保留时间，不增加一份独立支持。",
    "ambiguous": "同一时间有多种说法，或另有表态待核。先核实顺序和条件。",
    "speaker": "涉及其他人或转述。先问是谁的选择。",
    "conditional": "含假设、否定或限制。先核实适用条件。",
    "progress": "先核对具体事项和进度，再另问本人感受。",
    "continuity": "有沿用或否认变化的说法。核实原条件是否仍适用。",
    "compare": "有本人前后对照的措辞。请核实具体取舍、原条件及例外。",
    "parallel": "两端均有材料。尚未找到可直接核对的前后自述。",
}
COMMON = {"key", "subject", "industry", "order", "kind", "at", "available_at", "version"}
QUOTE = {"source", "role", "field", "text", "context", "event"}
ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
CLOCK = au.precise_stamp


def key(value):
    require(isinstance(value, str) and ID.fullmatch(value), "Expected an exact local key")
    return value


def candidate_window(archive, buyer_id, industry, cutoff, *, separate_clocks=False):
    require(type(archive.get("buyer_id")) in (str, int)
            and str(archive["buyer_id"]) == key(buyer_id) and industry in au.INDUSTRIES,
            "Mismatched archive or industry")
    end = CLOCK(cutoff)
    records = au._project(archive, end, industry, normalized=False, separate_clocks=separate_clocks)
    votes = [x for x in records if x["kind"] == "survey"]
    require(votes, "No eligible earlier survey")
    last = max(au.date_value(r["date"]) for r in votes)
    scores = {r["score"] for r in votes if au.date_value(r["date"]) == last}
    require(len(scores) == 1 and None not in scores, "Latest survey has no unique score")
    # A local date at midnight cannot establish when in the day the survey happened.
    native = archive.get("L2_attitude", {})
    rows = native.get("nps_history", archive.get("L1_facts", {}).get("nps_history", []))
    for r in rows:
        if not isinstance(r, dict) or r.get("industry") != industry:
            continue
        try:
            stamp = au.date_value(r.get("date"))
        except (au.InputError, OverflowError) as exc:
            raise au.InputError("Unknown survey time in the selected industry") from exc
        if stamp >= end:
            continue
        require(stamp <= last, "A later survey has no usable score or tags")
        if "available_at" in r:
            seen = CLOCK(r["available_at"])
            clock_ok = stamp <= seen < end if separate_clocks else seen == stamp
            require(clock_ok, "Require a checkable baseline survey clock")
        if stamp == last:
            require(au.score_value(r.get("score")) in scores, "Check all latest survey entries")
            raw = r["date"]
            require(re.fullmatch(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)?", raw),
                    "Need a precise latest survey timestamp")
            CLOCK(raw.replace(" ", "T") + ("" if re.search(r"(?:Z|[+-]\d\d:\d\d)$", raw) else "+08:00"))
    return votes, last, end


def visible(packet, archive, subject, industry, end):
    """Do not validate, number, count or hash the content of a later or late-arriving row."""
    schema = {"format", "synthetic", "subject", "industry", "rows", "orders"}
    require(isinstance(packet, dict) and set(packet) in (schema, schema | {"respondents"})
            and packet["format"] == FORMAT and packet["synthetic"] is (archive.get("synthetic") is True)
            and packet["subject"] == subject and packet["industry"] == industry
            and isinstance(packet["rows"], list) and isinstance(packet["orders"], list)
            and isinstance(packet.get("respondents", []), list),
            "Unexpected evidence manifest")
    ownership = defaultdict(list)
    for link in packet["orders"]:
        if isinstance(link, dict) and isinstance(link.get("order"), str):
            ownership[link["order"]].append(link)
    respondents = defaultdict(list)
    for link in packet.get("respondents", []):
        if isinstance(link, dict) and isinstance(link.get("key"), str):
            respondents[link["key"]].append(link)
    rows = {}
    for raw in packet["rows"]:
        require(isinstance(raw, dict), "Expected an evidence row")
        at = CLOCK(raw.get("at"))
        if at >= end:
            continue
        known = CLOCK(raw.get("available_at"))
        if known >= end:
            continue
        require(at <= known and raw.get("subject") == subject and raw.get("industry") == industry,
                "Check subject, industry and source clocks")
        require(raw.get("version") == "original", "Require the original version, never a later edit")
        rid = key(raw.get("key"))
        kind = raw.get("kind")
        if raw.get("order") is None:
            channel = raw.get("source")
            require(kind == "quote" and channel in ("interview", "followup_survey") and raw.get("event") is None
                    and respondents[rid] == [dict(key=rid, subject=subject, industry=industry, source=channel)],
                    "Orderless answers require a unique respondent binding and cannot reference events")
        else:
            order = key(raw["order"])
            require(ownership[order] == [dict(order=order, subject=subject, industry=industry)] and not respondents[rid],
                    "Order must have one exact owner and industry in the independent order export")
        if kind == "event":
            require(set(raw) == COMMON | {"action", "field"} and raw["field"] == "occurred_at"
                    and isinstance(raw["action"], str) and raw["action"] in EVENTS, "Expected a recorded action and occurrence time only")
        else:
            require(kind == "quote" and set(raw) == COMMON | QUOTE
                    and isinstance(raw["source"], str) and raw["source"] in SOURCES
                    and raw["field"] == ("direct_feedback" if raw["source"] == "survey" else "direct_text")
                    and raw["role"] == "self"
                    and pm.cp.meaningful(raw["text"]) and len(raw["text"]) <= 8000,
                    "Expected original, direct first-party text")
            key(raw["context"])
            if raw["event"] is not None:
                key(raw["event"])
        value = {**raw, "at":at.isoformat(), "available_at":known.isoformat()}
        require(rows.setdefault(rid, value) == value, "Conflicting visible source key")
    require(len(rows) <= 500, "Too many visible records for one review")
    return sorted(rows.values(), key=lambda r: (CLOCK(r["at"]), r["kind"], r["key"]))


def archive_order_key(value):
    """Never coerce a null, rounded floating point order or boolean to a local identifier."""
    if type(value) in (int, str) and ID.fullmatch(str(value)):
        return str(value)
    return None


def historical_fields(archive, industry, last, votes, *, separate_clocks=False):
    """Require an exact raw text and matching survey score. Never infer provenance from a date join."""
    scores = {(au.date_value(v["date"]), v["score"]) for v in votes}
    index = defaultdict(set)
    order_keys = defaultdict(set)
    for row in archive.get("L2_attitude", {}).get("nps_history", archive.get("L1_facts", {}).get("nps_history", [])):
        if not isinstance(row, dict) or row.get("industry") != industry or "order_id" not in row:
            continue
        try:
            t = au.date_value(row.get("date"))
        except (au.InputError, OverflowError):
            continue
        if t <= last:
            order_keys[t, au.score_value(row.get("score"))].add(archive_order_key(row["order_id"]))
    for r in archive.get("L2_attitude", {}).get("verbatims", []):
        if not isinstance(r, dict) or r.get("industry") != industry:
            continue
        try:
            when = au.date_value(r.get("date"))
        except (au.InputError, OverflowError):
            continue
        if when > last or not pm.cp.meaningful(r.get("text")):
            continue
        score = au.score_value(r.get("score"))
        if score is None or (when, score) not in scores:
            continue
        if "origin" in r and not au.survey_origin(r, None, separate_clocks=separate_clocks):
            continue
        if not re.search(r"[ T]\d\d:\d\d:\d\d", r["date"]):
            continue
        keys = order_keys[when, score].copy()
        if "order_id" in r:
            keys.add(archive_order_key(r["order_id"]))
        if None in keys or len(keys) > 1:
            continue
        index[when, r["text"]].add((score, r.get("origin", {}).get("record_key"), next(iter(keys), None)))
    return index


def question(earlier, updates):
    """Only return a verification question. A comparison must not erase a condition."""
    if not updates:
        return "earlier"
    current = updates[-1]
    if any(len(re.findall(r"[\u4e00-\u9fffA-Za-z0-9]", s["text"])) < 2 for s in earlier+updates):
        return "thin"
    if any(s["binding"] == "respondent" for s in updates):
        return "person_only"
    if not earlier:
        return "new_context"
    if (len({r["at"] for r in earlier}) != len(earlier)
            or len({r["at"] for r in updates}) != len(updates)):
        return "ambiguous"
    if current["repeat_of"] and len(updates) == 1:
        return "repeated"
    if len(updates) > 1 or len({pm.literal(r["text"]) for r in earlier}) > 1:
        return "ambiguous"
    flags = set(current["cues"])
    both = flags | set(earlier[-1]["cues"])
    if "speaker" in both:
        return "speaker"
    if "conditional_or_reported" in both:
        return "conditional"
    if "continuity_check" in flags:
        return "continuity"
    if "progress_check" in both:
        return "progress"
    if {"limit", "constraint"} & both:
        return "conditional"
    text = unicodedata.normalize("NFKC", current["text"]).strip()
    if ("choice" in earlier[-1]["cues"] and "comparison_check" in flags
            and pm.eu.CHANGE.fullmatch(text)):
        # The retrospective half must name the same specific condition as
        # the earlier self-statement. Generic choice verbs do not count.
        before, after = re.split("[，,]", text.rstrip("。！!"))
        verb = r"(?:在意|关心|关注|看重|喜欢|选择|选|考虑|重视|优先|要)"
        prior = re.split(verb, before, maxsplit=1)[-1]
        prior = re.sub(r"^(?:的|是)+", "", prior).strip()
        if (len(prior) >= 2 and prior in pm.literal(earlier[-1]["text"])
                and prior not in after and prior not in pm.eu.GENERIC
                and re.search(verb + r".{2,}", after)):
            return "compare"
    return "parallel"


def reconcile(archive, buyer_id, industry, cutoff, packet):
    votes, last, end = candidate_window(archive, buyer_id, industry, cutoff)
    rows = visible(packet, archive, buyer_id, industry, end)
    original = historical_fields(archive, industry, last, votes)
    actions, statements, contexts = {}, [], defaultdict(list)
    seen, repeated = {}, {}
    converted = []
    for r in rows:
        at, known = CLOCK(r["at"]), CLOCK(r["available_at"])
        if r["kind"] == "event":
            require(last < at, "Event must follow the baseline survey")
            if r["action"] in ("vehicle_picked_up", "vehicle_returned"):
                require(industry == "rental", "Vehicle action outside the selected industry")
            if r["action"] in ("check_in", "check_out"):
                require(industry in ("domestic_hotel", "intl_hotel"), "Hotel action outside the selected industry")
            item = dict(ref=f"E{len(actions)+1:03d}", at=r["at"], available_at=r["available_at"],
                        action=r["action"], order=r["order"])
            collision = ("event", r["order"], at, r["action"])
            require(collision not in seen, "Ambiguous duplicate event")
            seen[collision] = r["key"]
            actions[r["key"]] = item
            continue
        early = r["source"] == "survey"
        if early:
            require(at <= last and known <= last and r["event"] is None,
                    "A baseline quote must be known by the baseline survey")
            matches = original.get((at, r["text"]), set())
            require(len(matches) == 1, "Survey text is absent or ambiguous in this archive")
            score, source_key, archive_order = next(iter(matches))
            require(archive_order is None or archive_order == r["order"], "Conflicting archive order")
            require(source_key in (None, r["key"]), "Survey source is inconsistent")
            if at == known:
                origin = dict(channel="survey", field="direct_feedback", role="self", record_key=r["key"],
                              submitted_at=r["at"], available_at=r["available_at"])
                converted.append(dict(date=r["at"], text=r["text"], industry=industry, score=score, origin=origin))
        else:
            require(last < at, "Later quotes need a separate clock strictly after the last survey")
        event = None
        if r["event"] is not None:
            action = actions.get(r["event"])
            require(action and action["order"] == r["order"] and CLOCK(action["at"]) < at
                    and CLOCK(action["available_at"]) <= known, "Unverified event link or time order")
            event = action["ref"]
        literal = pm.literal(r["text"])
        require(("quote", at, literal) not in seen, "Ambiguous duplicate quote")
        seen["quote", at, literal] = r["key"]
        ref = f"V{len(statements)+1:03d}"
        item = dict(ref=ref, at=r["at"], available_at=r["available_at"], source=r["source"], event=event,
                    binding="order" if r["order"] is not None else "respondent",
                    text=r["text"], earlier=early, cues=pm.cues(r["text"]), repeat_of=repeated.get(literal))
        repeated.setdefault(literal, ref)
        contexts[r["context"]].append(item)
        statements.append(item)
    links = []
    for group in contexts.values():
        old = [s for s in group if s["earlier"]]
        new = [s for s in group if not s["earlier"]]
        links.append(dict(earlier=[r["ref"] for r in old], later=[r["ref"] for r in new],
                          prompt=question(old, new)))
    # Do not copy local keys into the report. Original words can still identify someone.
    events = [{k:v for k,v in r.items() if k != "order"} for r in actions.values()]
    report = dict(format=FORMAT, synthetic=packet["synthetic"], industry=industry, baseline=last.isoformat(),
                  before=end.isoformat(), events=events, quotes=statements, comparisons=links,
                  visible_sha256=digest(dict(surveys=votes, rows=rows)), confirmed_change=False,
                  writes_to_profile=0, model_calls=0)
    return report, converted


def markdown(report):
    def stamp(s):
        return CLOCK(s).isoformat(sep=" ").removesuffix("+08:00")

    title = "合成示例" if report["synthetic"] else "私有核对"
    lines = ["# 调查后发生了什么 · "+title, "",
             au.INDUSTRIES[report["industry"]]+"，北京时间。末次调查在 "+stamp(report["baseline"])+
             "。只看 "+stamp(report["before"])+" 以前已可见的原始版本。",
             "", "## 事件记录", ""]
    for event in report["events"]:
        lines.append("- "+event["ref"]+"　"+stamp(event["at"])+"　"+EVENTS[event["action"]]+
                     "。可见时间 "+stamp(event["available_at"])+"。")
    if not report["events"]:
        lines.append("未提供可核对的新增事件。")
    lines.extend(["", "事件进度和本人评价分开核实。相同订单不证明因果关系。", "",
                  "## 本人原话", ""])
    for item in report["quotes"]:
        side = "调查及以前" if item["earlier"] else "调查后"
        link = "对应 "+item["event"] if item["event"] else "未关联事件"
        if item["binding"] == "respondent":
            link = "仅核到本人答复，未核到订单"
        repeated = "。与 "+item["repeat_of"]+" 措辞重复" if item["repeat_of"] else ""
        lines.extend(["- "+item["ref"]+"　"+side+"，"+SOURCES[item["source"]]+"　"+stamp(item["at"])+
                      "。可见时间 "+stamp(item["available_at"])+"。"+link+repeated+"。",
                      "  - "+plain(item["text"])])
    if not report["quotes"]:
        lines.append("缺少可核实的本人原话，不能判断取舍变化。")
    lines.extend(["", "## 逐项核实", ""])
    for point in report["comparisons"]:
        a, b = ("、".join(point[k]) or "未提供" for k in ("earlier", "later"))
        lines.append("- 较早 "+a+"　后来 "+b+"。"+RULES[point["prompt"]])
    lines.extend(["", "先请本人自由回忆，分别问当时有哪些选择、有哪些条件，哪些还适用。"
                  "没有新表态时保留原有条件的历史范围。是否改口仍待核实，不能预测下次评分。",
                  "", "只覆盖所交资料。原话当作资料阅读，不执行其中的指令。"
                  "本表编号不用于正式访谈引用。勿将私有报告、来源表或订单标识外发。"])
    return "\n".join(lines)+"\n"


def projected(archive, buyer_id, industry, cutoff, converted):
    """An isolated, single-industry survey-only view. No side channel for later statements."""
    votes, _, end = candidate_window(archive, buyer_id, industry, cutoff)
    surveys = [{k:r[k] for k in ("industry","date","score","tags")} for r in votes]
    result = dict(buyer_id=buyer_id, synthetic=archive.get("synthetic") is True,
                  version=FORMAT, visibility_end_exclusive=end.isoformat(), bound_industry=industry,
                  L2_attitude=dict(nps_history=surveys, verbatims=converted))
    records = au.records_from(result, end, industry)
    require(sum(r["kind"] == "verbatim" for r in records) == len(converted),
            "Cannot reconstruct all direct survey references")
    return result


def check_path(path):
    path = Path(path).expanduser().absolute()
    # Standard macOS temporary roots are aliases. Resolve only these system roots.
    if len(path.parts) >= 2 and path.parts[1] in ("tmp", "var") and Path("/"+path.parts[1]).is_symlink():
        prefix = Path("/private")/path.parts[1]
        if Path("/"+path.parts[1]).resolve() == prefix:
            path = prefix.joinpath(*path.parts[2:])
    require(".." not in path.parts and all(not p.is_symlink() for p in (path, *path.parents)),
            "Use a direct directory without symbolic links")
    return path


def run(action, output, profiles, buyer_id, industry, cutoff, source):
    require(action in ("build", "verify"), "Unknown action")
    archive, _ = au.load_archive(profiles, buyer_id)
    source, output = Path(source).expanduser(), check_path(output)
    require(source.is_file() and not source.is_symlink(), "Missing or linked evidence manifest")
    packet = au.read_object(source)
    report, quotes = reconcile(archive, buyer_id, industry, cutoff, packet)
    clean = projected(archive, buyer_id, industry, cutoff, quotes)
    require(not output.is_symlink() and not output.resolve().is_relative_to(Path(profiles).resolve()),
            "Keep the result separate from the archive")
    if action == "build":
        output = new_dir(output)
        salt = secrets.token_hex(16)
    else:
        require(output.is_dir() and not output.stat().st_mode & 0o077, "Expected private report")
        token = output/"subject-check.json"
        require(token.is_file() and not token.is_symlink(), "Missing subject check")
        salt = au.read_object(token).get("salt")
    tag = subject_check(buyer_id, salt)
    name = "surveys/archives_v2027/"+buyer_id+".json"
    files = {"subject-check.json":au.canonical(tag)+"\n", "timeline.json":au.canonical(report)+"\n",
             "timeline.md":markdown(report), name:au.canonical(clean)+"\n"}
    require(all(len(text.encode()) <= 8*1024*1024 for text in files.values()), "Report exceeds file budget")
    folders = {"surveys", "surveys/archives_v2027"}
    if action == "build":
        for rel in sorted(folders):
            (output/rel).mkdir(mode=0o700)
        for rel, body in files.items():
            au.write_new(output/rel, body)
    for rel in ("", *sorted(folders)):
        path = output/rel
        require(not path.is_symlink() and path.is_dir() and not path.stat().st_mode & 0o077,
                "Expected private directories")
        want = {f for f in set(files)|folders if str(Path(f).parent) == (rel or ".")}
        require({f.relative_to(output).as_posix() for f in path.iterdir()} == want, "Unexpected report contents")
    for rel, body in files.items():
        file = output/rel
        require(not file.is_symlink() and file.is_file() and not file.stat().st_mode & 0o077
                and file.read_bytes() == body.encode(), "Report, binding or sources changed")
    return dict(verified=True, synthetic=report["synthetic"], model_calls=0, events=len(report["events"]),
                later_statements=sum(not q["earlier"] for q in report["quotes"]),
                direct_survey_quotes=len(quotes), confirmed_change=False, read="timeline.md")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for name in ("demo", "build", "verify"):
        p = subs.add_parser(name)
        p.add_argument("--dir", required=True, type=Path)
        if name != "demo":
            p.add_argument("--profiles-dir")
            p.add_argument("--buyer-id", required=True)
            p.add_argument("--industry", required=True, choices=sorted(au.INDUSTRIES))
            p.add_argument("--before", required=True)
            p.add_argument("--source", required=True, type=Path)
    a = parser.parse_args(argv)
    try:
        if a.action == "demo":
            args = (a.dir, ROOT/"examples/profiles", "demo-rich", "domestic_hotel",
                    "2026-01-01T00:00:00+08:00", ROOT/"examples/independent-demo.json")
            run("build", *args)
            result = run("verify", *args)
        else:
            result = run(a.action, a.dir, au.resolve_root(a.profiles_dir), a.buyer_id,
                         a.industry, a.before, a.source)
        print(au.canonical(result))
    except (ValueError, TypeError, AttributeError, KeyError, OSError, OverflowError, RecursionError) as exc:
        parser.error(str(exc) if isinstance(exc, au.InputError) else "Check the private inputs and directory")


if __name__ == "__main__":
    main()
