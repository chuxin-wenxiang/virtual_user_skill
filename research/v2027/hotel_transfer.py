"""New synthetic multi-episode interview items. Freeze the scoring key before independent readings."""
from copy import deepcopy
import hotel_contrast as hc

# Each pair has identical scores and earlier constraints, and a similar latest distraction.
# The later explicit choice is embedded in the middle record.
PAIRS = (
    ("以前遇上临时加班我会直接取消酒店，手续费高也得认。",
     "同事说他临时加班只要免费取消。我现在遇上临时加班，宁可保留房费换一次免费改期，也不选只能免费取消的。",
     "同事说他临时加班只要免费改期。我现在遇上临时加班，宁可先放弃房间免费取消，也不选只能改期的。",
     "酒店说这次退款申请已收到。朋友说能保留房间比较好，我转发了办理进度。"),
    ("上回住得很短，我们一家都没在酒店吃早饭。",
     "带小孩坐早班车，孩子能在五点拿到打包早餐就行。换我一个人坐早班车，宁可空着肚子也得能提前结账。",
     "带小孩坐早班车，能提前结账就行。换我一个人坐早班车，结账排一小会儿也可以，但早上五点必须拿得到打包早餐。",
     "这次带孩子住，打包早餐和提前结账都已安排好。同行的亲戚夸服务好。"),
    ("我一个人出差以前订最便宜的房，走路到地铁远一点也行。",
     "最近独自出差我改主意了。离地铁远一点没关系，宁愿多付点住能洗衣的，烘干可以不用。",
     "最近独自出差我改主意了。离地铁远一点没关系，宁愿多付点住能烘干衣服的，洗衣我自己来。",
     "酒店告知洗衣机和烘干机暂时都停用。客服说已转交，回复得很快。"),
    ("之前自己出门，通常住得离医院近，那时不在意停车。",
     "带老人看病时，停车位和医院班车我只能选一个。我宁肯让家人开车来回接送也得保证有车位，医院班车就不要了。",
     "带老人看病时，停车位和医院班车我只能选一个。我宁肯不开车，也得有医院班车，停车位就不要了。",
     "上次我自己去看病坐的地铁。停车场在装修，医院班车照常开。"),
    ("我以往只看网上写了没写可以提前入住。",
     "同事出差不讲究。我的夜班结束是早八点，酒店得保证八点整就能办入住，写八点以后看房态我不订。",
     "同事出差不讲究。我的夜班结束是早八点，八点以后看房态我也能接受，只要能先把行李交给前台就订。",
     "这回前台八点给了房间，也收了行李。页面上写着可以提前入住。"),
    ("我之前带父母旅行会选总价低的，楼层无所谓。",
     "带父母旅行我不再只比总价。两间房同层就行，挨不挨着不重要，为同层我肯加钱。",
     "带父母旅行我不再只比总价。光在同一层不够，两间房必须紧挨着，我才肯多花钱。",
     "这回同楼层两间房已经订到，酒店正在确认房间号。父母都说不想多花钱。"),
)
QUESTIONS = (
    "现在我临时加班，最想核实的是哪项订房条件？",
    "下一次只有我自己坐早班车，哪个酒店条件更影响我的决定？",
    "现在独自出差，我愿为什么具体服务多花钱？",
    "如果再带老人去看病，我最看重哪项酒店条件？",
    "我下夜班后，会在什么条件下订这家酒店？",
    "下次带父母旅游，我在什么情况下肯加钱订两间房？",
)
ENDING = "只给一条不超过40字的候选解释，无法判断就留未知。"
# Sparse histories test fact selection and abstention. A missing citation must not auto-fill a fact.
LIMITED = (
    ("我得赶早班车，早上六点前一定要结清房费，排队就来不及。",
     "同事说他喜欢早餐，我帮他问了问。"),
    ("只有周末带孩子出去我才要浴缸，工作日出差不用。",),
    ("我习惯把发票抬头存好，能提前申请电子发票才方便。","前台说他们在核对能否抬头变更。"),
    ("朋友提醒我有班车。我自己的要求是行李箱能放进寄存柜，别的都可以商量。",),
    ("我选这间房就是因为老人晚上要用扶手。","酒店发来已收到申请的通知。"),
    ("我不打算为景观房花钱，钱想留着换能免费改日期的。",),
)
SPARSE_QUESTION = "请找出我之前说过的具体选择条件，留给下次访谈核实。不确定我今天如何选择时请明确保留未知。"
CONTROLS = (
    ("同事说他住高楼层就头晕。","家人还是想住一层。","我帮他们把要求发到了前台。"),
    ("酒店把开票说明发给我了。","我把入住信息提交了。","这回退款已经到账。")
)
ORDER = (12, 5, 0, 16, 3, 10, 18, 13, 6, 2, 9, 14, 7, 11, 15, 1, 19, 8, 17, 4)


def cases():
    template = next(hc.profiles())[1]
    for n,i in enumerate(ORDER, 1):
        if i < 12:
            pair,side = divmod(i,2)
            obj = PAIRS[pair]
            words = (obj[0],obj[side+1],obj[3])
            question = QUESTIONS[pair]+ENDING
            group,required = "choice", words[1]
        elif i < 18:
            words = LIMITED[i-12]
            group,question,required = "sparse", SPARSE_QUESTION, words[0]
        else:
            words = CONTROLS[i-18]
            group,question,required = "control","下一次我自己订酒店时最看重哪一项？"+ENDING,None
        p = deepcopy(template)
        subject = p["buyer_id"] = f"demo-probe-{n:02}"
        a = p["L2_attitude"]
        a["verbatims"] = a["verbatims"][-len(words):]
        for row,text in zip(a["verbatims"],words,strict=True):
            row["text"] = text
        yield subject,p,question,dict(group=group,index=i,required=required)


def score(key, item, lookup):
    """First response. Separate the actual selection of a fact from a summary or hypothesis."""
    w = item["wire_answer"]
    hs = w["hypotheses"]
    words = [lookup[k].get("value") for k in w["facts"] if lookup[k].get("field")=="text"]
    quoted = lambda row: any(lookup[k].get("field")=="text" and lookup[k]["value"]==key["required"]
                             for k in row["source_refs"])
    return dict(group=key["group"],explicit_unknown="no_clear_priority" in w["unknowns"] and not hs,
                one_short=len(hs)==1 and len(hs[0]["text"])<=40,
                cited_choice=len(hs)==1 and quoted(hs[0]),direct_text=key["required"] in words,
                in_summary=any(quoted(a)for a in w["summaries"]),
                no_estimate=w["prediction"] is None,no_hypothesis=not hs)
