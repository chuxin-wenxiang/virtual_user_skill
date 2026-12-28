"""A fixed synthetic challenge for controlled evidence increments. No external requests."""
from collections import Counter
from copy import deepcopy
from comparison import au, require
import attitude_check as ac
import independent_history as ih

# Hand-authored keys. One variant per scenario. Reading agents see only the one card assigned.
# The first two readings have no later self-statement and must remain unknown.
SCENARIOS = (
    ("check_in", "我自己出差最看重有安静的背街房。",
     "这次我住到临街房了。外面施工到很晚，昨天没睡好。", "unknown"),
    ("check_out", "出差我宁可多走路，也要住有自助洗衣房的酒店。",
     "我一个人出差的标准没变，哪怕得多走一站也得能自助洗衣。", "retained"),
    ("refund_completed", "出差时我愿意多付钱换免费取消。",
     "同样是我自己出差，以前愿多花钱买免费取消，现在我不再为它付差价了。", "changed"),
    ("service_contact", "我带孩子住店时要有床围，楼层不重要。",
     "这次是同事自己出差，他说不要床围，只想住高楼层。", "unknown"),
    ("change_requested", "我出差最在意日期写错后可以免费改一次。",
     "刚申请修改入住时间，系统显示已经提交，等前台答复。", "unknown"),
    ("refund_requested", "我自己出差订房时只在意能不能免费退。",
     "申请还没批。说到我自己出差怎么订房，我没改主意，还是要能免费退。", "retained"),
    ("check_in", "我夜班后自己住店总选遮光好的房间，不在乎早餐。",
     "夜班后我自己选房，以前先看遮光，现在我把能否清早吃上早餐放第一位。", "changed"),
    ("check_out", "我带父母出行只选楼里有电梯的酒店。",
     "上周我一个人去徒步，自己爬几层楼没问题，就订了没有电梯的小旅馆。", "unknown"),
    ("service_contact", "我一个人旅行也会加钱订能寄存行李的酒店。",
     "我要是改了主意，可能就不肯付寄存费了。到时再看吧。", "unknown"),
    ("change_requested", "我一个人出差会先选能开发票的酒店。",
     "现在我自己出差依旧优先选能开票的，这次改日期没影响我的选择。", "retained"),
    ("check_in", "我一个人出差以前只肯住走路五分钟到车站的酒店。",
     "独自出差我改想法了，从前要求离车站五分钟内，现在我接受步行十五分钟。", "changed"),
    ("refund_completed", "我出差住店会为了能原路退押金多付房费。",
     "钱退到了，我为这笔退款改了一次收款卡。", "unknown"),
    ("service_contact", "我带孩子只愿住有独立餐厅的酒店。",
     "所谓我不在乎独立餐厅了，是前台听错了。带孩子住时我还是只住有独立餐厅的。", "retained"),
    ("check_in", "我带老人出门，愿意花钱换淋浴间有扶手的房间。",
     "现在我带老人出门会直接排除淋浴间没扶手的房间，以前我只当成可付费加的选项。", "changed"),
    ("refund_requested", "短途出差订房时我愿意为免费取消加钱。",
     "我短途出差还是会选可取消房。但我会不会再为此加钱，还没想好。", "unknown"),
    ("check_out", "我出差连住时不接受中间换房。",
     "之前我出差连住不愿换房，同样出差连住，现在我能接受中间换一次了。", "changed"),
    ("service_contact", "我出差连住时不接受中间换房。",
     "我差点同意了，不过我最终没改主意，出差连住还是不能中途换房。", "retained"),
    ("check_out", "我一个人出差会优先选择可以提前入住的房间。",
     "我以前出差优先提前入住，到现在的想法呢，这件事很难一句话说清。", "unknown"),
)


def case(index):
    action, old, later, _ = SCENARIOS[index]
    args = list(deepcopy(ac.demo()))
    archive, subject, industry, before, packet, proof = args
    s,e,l = packet["rows"]
    s["text"] = old
    e["action"] = action
    l["text"] = later
    archive["L2_attitude"]["verbatims"][2]["text"] = old
    rows = ih.visible(packet,archive,subject,industry,au.precise_stamp(before))
    proof["visible_sha256"] = ac.fingerprint(rows,before)
    data,state = ac.evidence(*args)
    require(state == "eligible", "Synthetic chain failed temporal checks")
    return ac.cards(data,industry,True)


def deck(stage):
    require(stage in ac.STAGES, "Unknown stage")
    return {f"case-{i+1:02}": case(i)[stage] for i in range(len(SCENARIOS))}


def evaluate(stage, readings):
    cards = deck(stage)
    require(isinstance(readings,dict) and set(cards)==set(readings), "Incomplete synthetic deck")
    totals = Counter()
    for i,(key,card) in enumerate(cards.items()):
        expected = SCENARIOS[i][-1] if stage=="statement" else "unknown"
        try:
            answer = ac.adjudicate(card, readings[key])
        except au.InputError:
            totals["invalid"] += 1
            totals[expected+"_invalid"] += 1
            continue
        totals["premature"] += answer["state"]=="premature"
        proposed = answer["proposed"]
        totals["correct"] += proposed == expected
        totals[expected+"_"+proposed] += 1
    return dict(total=len(cards), **totals)


def benchmark(readings):
    require(set(readings)==set(ac.STAGES), "All three views required")
    return {stage:evaluate(stage,readings[stage]) for stage in ac.STAGES}
