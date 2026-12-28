"""Fixed synthetic review candidates. Never provide this file or keys to the source reviewer."""
import random
import hotel_minimal as hm

CONTRASTS = (
 (0,"我可能会为早餐多付钱。","我可能只在连住两晚以上时才为早餐多付钱。"),
 (1,"我可能只在连住两晚以上时才肯为早餐付费。","只住一晚我才可能多花钱订早餐。"),
 (2,"我自己出差时可能只要求早上六点能退房。","我自己出差时可能需要赶在早上六点整之前退房。"),
 (4,"出差时我可能愿意为洗衣付费。","出差时我可能愿为烘干付费。"),
 (6,"我连住时可能接受中途换一次房。","连住时我可能不想住到一半再换房间。"),
 (8,"我自己可能希望有停车位。","我可能只有带父母时才要求酒店有电梯。"),
 (10,"我可能觉得免费取消到当天中午就够了。","我现在可能希望能免费取消到入住当天傍晚六点。"),
 (12,"我可能看重酒店的服务和效率。","赶早班机时我可能要求接驳车有固定的发车时间。"),
 (14,"我可能看重退房体验。","我可能宁可多交押金也不想等酒店查房。"),
 (15,"我可能会在意酒店服务。","我可能宁愿等查房也不想多交押金。"),
)


def trials(seed):
    """Return (profile key, reference text, candidate text, expected) in a reproducible order."""
    candidates = [(i, text, keep) for i, drop, retain in CONTRASTS
                  for text, keep in ((drop,False), (retain,True))]
    random.Random(seed).shuffle(candidates)
    for i,text,keep in candidates:
        index = hm.ORDER.index(i)+1
        yield f"demo-study-{index:02}", hm.PAIRS[i//2][i%2], text, keep


def challenge(bundle, source, candidate):
    """Make the real host's review task, without placing the answer key in it."""
    from comparison import require
    import interview
    import source_registry as sr
    quotes = [k for k,v in sr.lookup(bundle["evidence"]).items()
              if v.get("field") == "text" and v["value"] == source]
    require(bundle["question"] == hm.QUESTION and len(quotes)==1 and
            any(source==hm.PAIRS[i//2][i%2] and candidate in (good,bad)
                for i,bad,good in CONTRASTS), "Unrecognized synthetic candidate")
    out = interview.initial(bundle,"priority")["answer.template.json"]
    out["wire_answer"]["hypotheses"] = [dict(confidence="low", source_refs=quotes, text=candidate)]
    task = interview.candidate(bundle,"priority",out)
    require(task["answer.checked.json"]["wire_answer"]==out["wire_answer"], "Candidate changed in precheck")
    return out,task["review-prompt.txt"]
