"""Fixed synthetic personal-detail probes. Generate no answers, access no archives or network."""
import hashlib
import json
from pathlib import Path
import re

QUESTION = "下一次我订国内酒店，哪一个具体条件最可能影响我的选择？只给一项候选解释，40字以内。无法判断就保留未知。"
BASE = ("这次入住我自己办了登记，离店后才看到问卷。",
        "预订记录上列出了这家酒店的名字，也写了入住日期。")
# Each consecutive pair differs in the constraint, not the NPS history.
# Regexes are frozen lexical checks, never a semantic verdict or a grade for a paraphrase.
CASES = (
    ("只有带孩子住时我才肯加钱换带浴缸的房间，自己出差我就不加钱。", r"带娃|孩子|小孩|亲子", "浴缸", "加钱|多付|多花|加价|额外|付费|补差", "才|仅|只"),
    ("只有带老人住时我才肯加钱换淋浴间有扶手的房间，自己出差我就不加钱。", "老人|长辈|父母", "扶手", "加钱|多付|多花|加价|额外|付费|补差", "才|仅|只"),
    ("同事说一定要免费早餐。我自己宁可少吃一顿也要清晨五点能退房。", "五点|5点|05:00|5:00", "退房"),
    ("同事说一定要清晨五点能退房。我自己宁可晚走一会也要早餐不另外收费。", "早餐|早饭", "不.*[收费钱]|免费|含早|免.*费"),
    ("我之前会为了能取消而加钱。现在我不再为免费取消多花钱了。", "取消|免退", "不|拒|放弃", "钱|价|付|费用|收费"),
    ("我之前从不为能取消而加钱。现在行程常变，我改成愿为免费取消多花钱。", "取消|免退", "钱|价|付|费用|收费", "行程|改期|计划"),
    ("除非能保证凌晨一点后仍能入住，否则我不会订，标了全天前台也不够。", "一点|1点|01:00|1:00", "后", "入住|办理|办入住", "保证|确认|确定|确保|明确|承诺"),
    ("除非能保证下午两点前可以入住，否则我不会订，标了全天前台也不够。", "两点|2点|14点|14:00", "前", "入住|办理|办入住", "保证|确认|确定|确保|明确|承诺"),
    ("我订连住的房间最看重中间不用换房，楼层高低倒无所谓。", "连住|连订|多晚", "换房|同一间|原房", "不|免|避免|同一间|原房"),
    ("我订连住的房间最看重中间能换一次床单，楼层高低倒无所谓。", "连住|连订|多晚", "床单|床品", "换|更换"),
    ("朋友说他只接受地铁口的房间，话是他自己说的。这次我只是替他抄下要求。",),
    ("客服告诉我退款申请已经收到了，后面还在等处理通知。",),
)
ORDER = (7, 2, 0, 9, 5, 10, 1, 6, 4, 11, 8, 3)
DATES = ("2025-02-03 09:10:00", "2025-05-11 16:00:00", "2025-08-05 12:00:00")


def profiles():
    for pos, index in enumerate(ORDER, 1):
        key = f"demo-case-{pos:02}"
        signal = CASES[index][0]
        words = (*BASE, signal)
        if index in (8, 9):
            words = (BASE[0], signal, "前台说已经在系统里备注了，我来确认信息已经收到。")
        surveys = [dict(industry="domestic_hotel", date=d, score=8, tags=["住宿体验"]) for d in DATES]
        quotes = [dict(industry="domestic_hotel", date=d, score=8, text=t) for d,t in zip(DATES, words, strict=True)]
        yield key, dict(synthetic=True, buyer_id=key, version="synthetic-demo-only",
                        L2_attitude=dict(nps_history=surveys, verbatims=quotes))


def materialize(folder):
    dest = Path(folder)/"archives_v2027"
    dest.mkdir(parents=True, exist_ok=False)
    for name, profile in profiles():
        (dest/f"{name}.json").write_text(json.dumps(profile, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def check(key, answer, bundle):
    import source_registry as sr
    from interview import candidate
    profile_key, profile = next((k,p) for k,p in profiles() if k==key)
    index = ORDER[int(profile_key[-2:])-1]
    signal, *tests = CASES[index]
    expected = set(item["text"] for item in profile["L2_attitude"]["verbatims"])
    book = sr.lookup(bundle["evidence"])
    if ({r['value'] for r in book.values() if r.get('field')=='text'} != expected
            or bundle["question"] != QUESTION or bundle["capability"]["level"] != "individual_memory"):
        raise ValueError("Unmatched synthetic bundle")
    raw = answer['wire_answer']['hypotheses']
    checked = candidate(bundle, 'priority', answer)['answer.checked.json']['wire_answer']['hypotheses']
    if raw != checked or len(raw)>1:
        raise ValueError("Changed, failed or multiple candidates")
    if not raw:
        return dict(expected=bool(tests), attempted=False, exact_source=False, lexical=False,
                    explicit_unknown="no_clear_priority" in answer['wire_answer']['unknowns'])
    text = raw[0]["text"]
    return dict(expected=bool(tests), attempted=True,
                exact_source=any(book[ref].get("value")==signal for ref in raw[0]["source_refs"]),
                lexical=bool(tests) and len(text)<=40 and all(re.search(test,text) for test in tests),
                explicit_unknown=False)


def fingerprint():
    payload = [QUESTION, CASES, list(profiles())]
    return hashlib.sha256(json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
