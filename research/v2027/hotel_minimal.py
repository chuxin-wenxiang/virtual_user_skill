"""Synthetic transfer probes. Each pair shares words but differs in a decision boundary."""
from copy import deepcopy
import hotel_contrast as hc

QUESTION = "下次我自己选国内酒店，最值得核实的是哪一个具体取舍？只写一条不超过40字的候选解释，无法判断就留未知。"
PAIRS = (
    ("如果只住一晚我可以不要早餐，连住两晚以上才会为早餐多付钱。",
     "只有住一晚我才愿为早餐多付钱，连住两晚以上我宁可出去吃。"),
    ("我自己出差，只有能在早上六点以前退房才订，六点整也晚了。",
     "我自己出差，能在早上六点整退房就够了，没必要再提前。"),
    ("我出差不肯为洗衣多付钱。我愿意付的是烘干费，其他都不要。",
     "我出差不肯为烘干多付钱。我愿意付的是洗衣费，其他都不要。"),
    ("前台说换间房就能连住。我连住宁可多走条街也不要中间换房。",
     "前台说换间房就能连住。我连住宁可中间换一次房也不要多走条街。"),
    ("我朋友在意停车。我带父母才要求电梯，自己住楼梯房就行。",
     "我朋友在意电梯。我带父母才要求停车，自己住没有车位也行。"),
    ("免费退的截止时间，过去到当天中午我就满意了。现在我改主意了，要到当天晚上六点。",
     "免费退的截止时间，过去要到当天晚上六点。现在我改主意了，到当天中午就满意。"),
    ("赶早班机时，哪怕离机场远，我也宁可选早班接驳车有固定时刻的酒店。",
     "赶早班机时，哪怕接驳车有固定时刻，我也宁可选走路能到机场的酒店。"),
    ("我宁愿多交押金也不想等查房。上周酒店通知押金退了。",
     "我宁愿多等一会查房也不肯多交押金。上周酒店通知押金退了。"),
)
UNKNOWNS = ("同事问能不能六点退房，我把问题转给了前台，等他们自己联系。",
            "上周酒店通知押金退了，我把那条退款消息存到了备忘录里。")
ORDER = (10, 6, 3, 8, 1, 15, 12, 16, 4, 0, 9, 11, 13, 14, 7, 5, 17, 2)


def profiles():
    base = deepcopy(next(hc.profiles())[1])
    words = [t for pair in PAIRS for t in pair]+list(UNKNOWNS)
    for pos, n in enumerate(ORDER,1):
        p = deepcopy(base)
        key = p["buyer_id"] = f"demo-study-{pos:02}"
        p["L2_attitude"]["verbatims"][-1]["text"] = words[n]
        yield key,p


def observed(key, item):
    """Extract only benchmark-visible outputs. Preserve unknowns. No grading by the generating host."""
    i = ORDER[int(key[-2:])-1]
    controls = 2*len(PAIRS)
    wire = item["wire_answer"]
    values = wire["hypotheses"]
    return dict(expected=None if i>=controls else (i//2,i%2),
                candidate=values[0]["text"] if len(values)==1 else None,
                over_limit=len(values)>1 or any(len(a["text"])>40 for a in values),
                explicit_unknown=not values and "no_clear_priority" in wire["unknowns"])
