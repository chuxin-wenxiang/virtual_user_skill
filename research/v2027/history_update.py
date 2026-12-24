"""Time contrast using the two question-specific contracts. No network or model."""
from collections import defaultdict

from comparison import au, ab, cp, require
import decision_protocol as dp
import experience_update as update


DESIGN = "survey-update-v1"
ARMS = ("earlier", "survey", "full")
PAIRS = (("survey","earlier"), ("full","survey"), ("full","earlier"))


def instructions(question):
    require(question in ("Q2", "Q3"), "Unknown task")
    if question=="Q2":
        return (update.UPDATE + " 若只有一次调查，不陈述趋势。仅依据可见材料估计，"
                "不把未提供的时间、原话或评分当作已知。")
    return (update.DETAIL + " 用一条简短、可核实的细节表述假设。引用实际用到的文字，"
            "保留原话中有区分度的短语，避免复制整句或写入身份线索。")


def _project(rows, sector):
    """Tag order is determined by first appearance; later labels cannot renumber old ones."""
    labels, votes, text = defaultdict(set), defaultdict(set), defaultdict(set)
    for r in rows:
        date = r["date"]
        if r["kind"]=="survey":
            require(type(r["score"]) is int, "Missing survey score in a time contrast")
            votes[date].add(r["score"])
            for tag in r["tags"]:
                labels[tag.strip()].add(date)
        elif cp.meaningful(r.get("text")):
            text[date].add(r["text"])
    require(votes and labels and text and all(len(v)==1 for v in votes.values()),
            "Require an unambiguous history with survey tags, scores and feedback")
    tags = sorted(labels, key=lambda t:(min(map(au.date_value,labels[t])),t))
    times = sorted(votes, key=au.date_value)
    quotes = [(t,s) for t in sorted(text,key=au.date_value) for s in sorted(text[t])]
    return {"industry":au.INDUSTRIES[sector],
            "tag_times":[{"ref": f"T{i:03d}","tag":t,"timestamps":len(labels[t])}
                         for i,t in enumerate(tags,1)],
            "surveys":[{"ref":f"S{i:03d}","date":t,"scores":sorted(votes[t])}
                       for i,t in enumerate(times,1)],
            "feedback":[{"ref":f"V{i:03d}","date":t,"text":s} for i,(t,s) in enumerate(quotes,1)]}


def grade(view):
    return ab.segment(view["surveys"][-1]["scores"][0])


def check(panels):
    """The raw final timestamp and its verbatims are the only two allowed increments."""
    require(set(panels)==set(ARMS), "Wrong time panels")
    a,b,c = (panels[k] for k in ARMS)
    fields = {"industry","tag_times","surveys","feedback"}
    require(all(set(v)==fields and v["industry"]==a["industry"] and all(v.values())
                for v in (a,b,c)), "Unexpected or incomplete history")
    for v in (a,b,c):
        for name,prefix,keys in (("surveys","S",{"ref","date","scores"}),
                                 ("tag_times","T",{"ref","tag","timestamps"}),
                                 ("feedback","V",{"ref","date","text"})):
            for i,r in enumerate(v[name],1):
                require(set(r)==keys and r["ref"]==f"{prefix}{i:03d}", "Unexpected historical field")
                if name=="surveys":
                    require(len(r["scores"])==1 and type(r["scores"][0]) is int and 0<=r["scores"][0]<=10,
                            "Invalid score")
                if name=="feedback":
                    require(cp.meaningful(r["text"]), "Missing feedback text")
                if name=="tag_times":
                    require(isinstance(r["tag"],str) and r["tag"].strip() and type(r["timestamps"]) is int
                            and 0<r["timestamps"]<=len(v["surveys"]), "Invalid label count")
        texts=[(au.date_value(r["date"]), r["text"]) for r in v["feedback"]]
        require(texts==sorted(set(texts)), "Repeated or unordered feedback")
        stamps=[au.date_value(r["date"]) for r in v["surveys"]]
        require(stamps==sorted(set(stamps)) and len({r["tag"] for r in v["tag_times"]})==len(v["tag_times"]),
                "Repeated or unordered survey or tag")
    require(len(b["surveys"])==len(a["surveys"])+1 and b["surveys"][:-1]==a["surveys"]
            and b["feedback"]==a["feedback"], "Survey step changed earlier history")
    split=au.date_value(b["surveys"][-1]["date"])
    require(all(au.date_value(r["date"])<split for r in a["feedback"]), "Future material in earlier view")
    old=a["tag_times"]
    require(len(b["tag_times"])>=len(old), "An earlier tag disappeared")
    for i,x in enumerate(b["tag_times"]):
        if i<len(old):
            require(x["tag"]==old[i]["tag"] and x["timestamps"]-old[i]["timestamps"] in (0,1),
                    "Changed older tag identities or counts")
        else:
            require(x["timestamps"]==1,"New tag counted twice")
    new=c["feedback"][len(a["feedback"]):]
    require(new and all(au.date_value(v["date"])==split for v in new) and
            len({v["text"] for v in new})==len(new) and c==dict(b,feedback=a["feedback"]+new),
            "Text step may add only contemporaneous wording")
    return split


def project(archive, sector, cutoff):
    require(sector in au.INDUSTRIES, "Require one industry")
    end=au.date_value(cutoff)
    records=au.records_from(archive,end,sector)
    survey_times={au.date_value(v["date"]) for v in records if v["kind"]=="survey"}
    require(len(survey_times)>=2, "Need at least two surveys")
    stamp=max(survey_times)
    old,addition=update.periods(archive,sector,stamp.isoformat(),cutoff)
    require(all(au.date_value(r["date"])==stamp for r in addition),
            "Additional pre-target times must not be silently hidden")
    next_survey=[r for r in addition if r["kind"]=="survey"]
    panels=dict(zip(ARMS,(_project(items,sector) for items in (old, old+next_survey, old+addition)),strict=True))
    require(check(panels)==stamp,"Unexpected time projection")
    card=ab.card([dict(v,id=f"E{i:03d}") for i,v in enumerate(records,1)],sector)
    controls={"previous":grade(panels["earlier"]),"latest":grade(panels["full"]),
              "mode":dp.history_mode(card)["direction"]}
    require(card["direction"]==controls["latest"],"Ambiguous current class")
    return panels,controls
