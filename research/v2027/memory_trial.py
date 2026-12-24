"""Three interventions on identical, fully visible histories. No provider or model client."""
from copy import deepcopy

from comparison import au, require
import history_update as history
import personal_memory as memory


DESIGN = "memory-ablation-v1"
ARMS = ("reference", "memory", "behavior")
PAIRS = (("memory","reference"), ("behavior","memory"), ("behavior","reference"))


def project(archive, sector, cutoff):
    panels, controls = history.project(archive, sector, cutoff)
    return {arm:deepcopy(panels["full"]) for arm in ARMS}, controls


def check(views):
    require(set(views)==set(ARMS) and len({au.canonical(v) for v in views.values()})==1,
            "Every memory condition needs exactly the same visible history")
    view = views["reference"]
    require(set(view)=={"industry","surveys","feedback","tag_times"} and
            view["industry"] in au.INDUSTRIES.values(), "Unknown or extra historical fields")
    for name, prefix, fields in (("surveys","S",{"ref","date","scores"}),
                                  ("feedback","V",{"ref","date","text"}),
                                  ("tag_times","T",{"ref","tag","timestamps"})):
        items = view[name]
        require(isinstance(items,list) and items and
                all(set(r)==fields and r["ref"]==f"{prefix}{i:03d}" for i,r in enumerate(items,1)),
                "Unexpected historical fields or ordering")
    stamps = [au.date_value(r["date"]) for r in view["surveys"]]
    texts = [(au.date_value(r["date"]),r["text"]) for r in view["feedback"]]
    require(len(stamps)>=2 and stamps==sorted(set(stamps)) and texts==sorted(set(texts)) and
            texts[0][0]<stamps[-1]==texts[-1][0] and all(history.cp.meaningful(t) for _,t in texts),
            "Require distinct prior history and contemporaneous feedback")
    labels = view["tag_times"]
    require(len({t["tag"] for t in labels})==len(labels) and
            all(isinstance(t["tag"],str) and t["tag"].strip() and type(t["timestamps"]) is int and
                1<=t["timestamps"]<=len(stamps) for t in labels), "Bad label counts")
    require(all(type(r["scores"]) is list and len(r["scores"])==1 and
                type(r["scores"][0]) is int and 0<=r["scores"][0]<=10 for r in view["surveys"]),
            "Invalid or ambiguous survey")
    return view


def instructions(view, question, arm):
    require(arm in ARMS, "Name the memory condition")
    check(dict.fromkeys(ARMS,view))
    base = history.instructions(question)
    if arm=="reference":
        return base
    scope = {"Q2":"attitude", "Q3":"priority"}[question]
    return base+"\n"+memory.guidance(memory.from_view(view),scope,behavior=arm=="behavior")
