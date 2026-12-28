"""Keep a cited personal constraint in the explanation itself. Offline, no free-text repair."""
import re
import unicodedata

from claim_protocol import require
from clause_review import clauses


KEY = "detail_check"
TARGET = "detail_check_for"
APPLIES = {"topic_hypothesis": "topic_hypothesis", "conditional_forecast": "future_condition"}
STATES = ("retained", "too_general", "unclear", "rejected", "not_applicable")
FIELDS = ("clause_index", "ref", "source_span", "answer_span")
BOUND = 6

GENERATE = """先固定一个能改变选择的条件，再写解释。第一句就说清本人在什么情况下、对什么对象、要或不要什么，关键例外也放在这条判断里。不要再接一段换个人也适用的通用道理。只写有来源的细节，无需为了凑齐格式补写场景。试着去掉一个限制，若适用的人或场景随之改变，必须把这个限制写回解释本身。保留“只有、除非、不再、仍然”等对结论有影响的范围，允许忠实意译。
例如“赶末班车时才愿意加钱直达”可写成“赶末班车时我才可能为直达多付钱”。写成“我可能在意效率”丢了条件，写成“我愿意多花钱”扩大了范围。不要照搬示例、身份线索或整段原话。先删通用开场和套话，不删决定取舍的条件。
最后只看解释，能否认出这一项具体限制？如果只能复述题目、标签或别人的要求，省略该条，保留事实和未知。具体经历不自动等于当前偏好。不得把不同记录的主体、条件和结果拼在一起。"""

REVIEW = """只在任务有 detail_check_for 时给各项填 detail_check。先读完整引文找出删掉就会改变适用范围的那一处，再看解释本身。按最弱一处记录 state。
retained 要求解释自身保留同一个人的具体取舍或约束，包括会改变意思的限定、否定、例外和对象。允许表达不同。links 用 1 至 6 项标明对应关系，每项的 clause_index 为本条分句序号，ref 只能是该句实际审核使用的原话字段，source_span 和 answer_span 分别逐字摘自完整字段与该分句，各 2 至 240 字。摘有实质内容的短语，不能截掉关键否定或只选通用词。每个 topic_hypothesis 分句、每个有实际条件的 future_condition 分句都要覆盖，不借历史或结果分句补齐。超出六项或无法精确定位时填 unclear。若关注点前仅有“我下次选择时”一类空引子，不为此另建对应。解释和原话无需字面重合。
保留了主题却丢了个人条件，且没有断言错误时填 too_general。没有足够依据识别个人限制填 unclear。改变主体、范围或方向要在 clauses 中按具体问题拒绝，填 rejected。列出但已被分句拒绝或按边界撤下的也填 rejected。未列入 detail_check_for 的填 not_applicable。除 retained 外 links 都为空数组。不要补写解释，不把例子当作证据。"""


_CUES = (
    ("主体", r"朋友|同事|同行|家人|同伴|太太|先生|客服|店员|前台|别人|对方|孩子|[他她]说"),
    ("条件", r"如果|才[想肯愿能会要行看可]|只(?:有|要|在|限)|仅(?:在|限)|除非|否则|前提|的时候|遇到|每逢"),
    ("否定", r"[没不无别勿]|不能|拒绝|放弃|取消"),
    ("取舍", r"宁可|宁愿|哪怕|即使|也要|更想|优先|与其|情愿|反而|比起|换成"),
    ("时效", r"原(?:先|来)|以前|之前|后来|这次|当时|上次|现在|改成|改了|仍|不再|照旧|依然"),
)


def cue_index(evidence):
    """Static questions keyed by locally generated field refs. No quote text in instructions."""
    from source_registry import catalogue
    rows = []
    for item in catalogue(evidence)["fields"]:
        if item["field"] == "text":
            cues = [name for name, pattern in _CUES if re.search(pattern, item["value"])]
            if cues:
                rows.append(item["ref"]+"（"+"、".join(cues)+"）")
    if not rows:
        return ""
    return ("\n写解释前逐项回看原字段，下面只提示要核对什么，不能据此认定谁说过、是否改口或哪项最重要。"
            "没标记的原话也要读。"+" ".join(rows))


LIMITED = """资料少时仍可核对当时说过的细节。若有直接相关、适合展示且不含身份线索的原话，可在 facts 单独选它的 text 编号，逐句核准的历史概括也可定位原话。只给有关字段，不为展示个性而摘录无关细节。不能因提到过就推断当前排序，也不替本人表态。没有合适的材料就留缺口。"""


def followups(facts, links, book):
    """Use only cited historical text. Fixed questions are independent of raw values and scores."""
    from experience_update import neutral_signals
    refs = list(facts)
    for link in links or ():
        if link["kind"] == "source_summary":
            refs.extend(link["reviewed_refs"])
    out = []
    for ref in dict.fromkeys(refs):
        field = book[ref]
        if field.get("field") != "text":
            continue
        text = field["value"]
        checks = set(neutral_signals(text))
        cues = {k for k,p in _CUES if re.search(p, text)}
        if "主体" in cues or "speaker" in checks:
            prompt = "当时谁提出了哪些要求？你自己怎么考虑？"
        elif "progress_check" in checks:
            prompt = "当时事情进展到哪一步？你是怎样看待这件事的？"
        elif "时效" in cues or {"continuity_check","comparison_check"} & checks:
            prompt = "那次和现在分别有哪些选择？在相似情况下你会怎么选？"
        elif "取舍" in cues:
            prompt = "当时有哪些可选方案？你是怎样作决定的？"
        elif {"条件","否定"} & cues or "conditional_or_reported" in checks:
            prompt = "当时有哪些条件或例外？换个情况，你会怎么考虑？"
        else:
            prompt = "这条记录对应哪次经历？当时有哪些细节值得再说说？"
        out.append("回看〔"+ref+"〕。可问“"+prompt+"”")
    if not out:
        return []
    return ["先听本人自由回忆，再按需查看下方历史证据。每条分别问，不预设谁做了决定或是否改口。", *out]


def targets(atoms, book):
    return [i for i, atom in enumerate(atoms) if atom["kind"] in APPLIES and
            any(book[a["ref"]]["field"] == "text" for a in atom["anchors"])]


def schema():
    def obj(fields):
        return {"type":"object", "properties":fields, "required":list(fields), "additionalProperties":False}

    link = obj({"clause_index":{"type":"integer", "minimum":0, "maximum":11},
                "ref":{"type":"string"},
                "source_span":{"type":"string", "minLength":2, "maxLength":240},
                "answer_span":{"type":"string", "minLength":2, "maxLength":240}})
    return obj({"state":{"type":"string", "enum":list(STATES)},
                "links":{"type":"array", "items":link, "maxItems":BOUND}})


def shape(check, applicable):
    require(isinstance(check, dict) and set(check) == {"state", "links"}
            and check["state"] in STATES and (check["state"] != "not_applicable") == applicable
            and isinstance(check["links"], list) and len(check["links"]) <= BOUND
            and bool(check["links"]) == (check["state"] == "retained"),
            "Personal detail assessment missing or inconsistent")
    for pair in check["links"]:
        require(isinstance(pair, dict) and set(pair) == set(FIELDS)
                and type(pair["clause_index"]) is int and 0 <= pair["clause_index"] < 12
                and isinstance(pair["ref"], str)
                and all(isinstance(pair[k], str) and pair[k] == pair[k].strip()
                        and 2 <= len(pair[k]) <= 240 and sum(c.isalnum() for c in pair[k]) >= 2
                        for k in ("source_span", "answer_span")),
                "Malformed personal detail link")


# A deliberately narrow guard. Other paraphrases always need the semantic review.
_BOILERPLATE = re.compile(
    r"(?:我|个人|本人|下次|这次|或许|可能|也许|会|更|比较|很|很可能|最|特别|有点|还是|的|是|对|在意|"
    r"重视|看重|关心|关注|希望|留意|考虑|倾向于|想要|选择|在乎|感到|觉得|如果|整体|总体|平台|用户|"
    r"服务|质量|价格|性价比|体验|流程|效率|态度|退改|规则|问题|满意度|满意|酒店|方便|好坏|好|差|不错|"
    r"住宿|预订|更好|感受|感受好|比较好|顺利|顺畅|因素|退订|费心|服务好|重要|方面|相关|效果)")


def generic(text):
    body = "".join(c for c in unicodedata.normalize("NFKC", text) if c.isalnum())
    # Avoid exponential regex backtracking on repeated prefixes.
    reached = {0}
    for i in range(len(body)):
        if i in reached:
            reached.update(j for j in range(i+1, min(i+5, len(body)+1))
                           if _BOILERPLATE.fullmatch(body[i:j]))
    return len(body) in reached


# The previous synthetic replay includes neutral next-choice lead-ins.
# Bind an actual condition, even if it is separated by a comma.
_OPENER = re.compile(r"(?:我)?(?:下一?次|下回)(?:选(?:择)?|预订|订)"
                     r"(?:国内机票|机票|国内酒店|酒店|租车|火车票)?时[，、。；]*")
_NARROW = re.compile(r"只有.{1,48}?才|只在.{1,48}?(?:才|时)|仅在.{1,48}?(?:才|时)|除非.{1,48}?否则")
_LIMIT = re.compile(r"只|仅|才|除非|否则|前提|限定|非.{1,30}不可")
_NEGATED = re.compile(r"(?:不再|不愿(?:意)?|不肯|不会再?|从不|绝不|不想|不打算|拒绝|没打算|不接受)")
_NEGATIVE_WORD = re.compile(r"不|非|没|拒|免于|避免|免去|无须|无需|放弃|避开|排除|宁可|取消(?:了)?原|打消|改变主意")
_SENTENCE = re.compile(r"[。！？；\n]")
_CLAUSE_EDGE = re.compile(r"[，,。！？；;!?\n]")
_MANDATORY = re.compile(r"(?<![不非没])(?:必须|务必|一定得|非.{2,15}不可)")
_SOFT = re.compile(r"(?:更|比较|可能|会)?(?:在乎|倾向|偏好|看重|在意|关注|重视|最好)")
_REQUIRES = re.compile(r"必须|需要|务必|才|要求|得[有能]|只有|一定[得要]|前提|非.{2,15}不可")
_CLOCK_EDGE = re.compile(r"(?:[零〇一二两三四五六七八九十0-9]{1,3}点(?:整|半)?|[0-9]{1,2}:[0-9]{2})([之以]?[前后])")
_OPPOSITE = {"前":"后", "后":"前"}


_ONLY_IF = re.compile(r"只有([^，,；。！？\n]{2,48}?)才")
_NEED = re.compile(r"(?<![不没无])(?:必须|需要|务必)(?:能|可以)?(?:赶在|在)?")


def _restated_requirement(local, body):
    """Allow an explicit necessity followed by the entire same constraint, never just a topic."""
    def normalize(value):
        # 'at six' and 'before six' still differ. Only normalize equivalent strict boundaries.
        return re.sub(r"(?<=[点时])整(?=[之以]?[前后])", "", re.sub(r"(?<=[点时分秒整])[之以](?=[前后])", "", value))
    conditions = _ONLY_IF.findall(local)
    if len(conditions) != 1 or len(_NARROW.findall(local)) != 1:
        return False
    condition = normalize(re.sub(r"^(?:能|可以)?(?:在)?", "", conditions[0]))
    if len(condition) < 2:
        return False
    return any(normalize(body[m.end():]).startswith(condition) for m in _NEED.finditer(body))


def _qualification_gap(quote, start, stop, body):
    """Flag narrow risks, never approve an inference by lexical similarity."""
    left = next((j+1 for j in range(start-1, -1, -1) if _SENTENCE.match(quote[j])), 0)
    end = _SENTENCE.search(quote, stop)
    local = quote[left:end.start() if end else len(quote)]
    clipped = quote[left:start].rstrip()
    if _NARROW.search(local) and not _LIMIT.search(body) and not _restated_requirement(local, body):
        return True
    # Catch explicit weakening of a necessary condition in the selected
    # clause. A model's "可能要求" can preserve necessity. "可能更看重" cannot.
    # A reviewer can select only the noun and accidentally clip "must" or
    # "before". Inspect its surrounding clause, without borrowing a condition
    # from the next request or a different speaker in the adjacent clause.
    begin = next((j+1 for j in range(start-1, -1, -1) if _CLAUSE_EDGE.match(quote[j])), 0)
    last = _CLAUSE_EDGE.search(quote, stop)
    piece = quote[begin:last.start() if last else len(quote)]
    if _MANDATORY.search(piece) and _SOFT.search(body) and not _REQUIRES.search(body):
        return True
    bounds = _CLOCK_EDGE.findall(piece)
    if len(bounds) == 1:
        # Only flag an explicit reversal at the same clock. Other clocks,
        # reformulations and missing context remain the reviewer's job.
        m = _CLOCK_EDGE.search(piece)
        clock = m.group(0)[:-len(m.group(1))].removesuffix("整")
        same = re.findall(r"(?<![零〇一二两三四五六七八九十0-9])"+re.escape(clock)+r"整?[之以]?([前后])", body)
        if same == [_OPPOSITE[bounds[0][-1]]] and not _NEGATIVE_WORD.search(body):
            return True
    if _NEGATIVE_WORD.search(body):
        return False
    # Avoid treating an unrelated old negative in a different clause as polarity evidence.
    prefix = re.split("[，,。；！？\n]", clipped)[-1]
    marked = re.split("[，,。；！？\n]", quote[start:stop])[-1]
    return bool(_NEGATED.search(prefix[-12:]) or _NEGATED.search(marked))


def _required(atom, link, parts):
    role = APPLIES[atom["kind"]]
    needed = {c["clause_index"] for c in link["clauses"] if c["role"] == role}
    require(needed, "Missing target inference clause for detail")
    if role == "topic_hypothesis":
        needed.update(c["clause_index"] for c in link["clauses"]
                      if c["role"] == "future_condition"
                      and not _OPENER.fullmatch(parts[c["clause_index"]]))
    return needed


def reconcile(atom, link, book, check):
    """Validate pointers, not semantics. Return offsets only, never copy a private review excerpt."""
    shape(check, True)
    state = check["state"]
    require(state != "rejected", "Retained clause contradicts its rejection")
    if state != "retained":
        return {"state":state, "links":[]}
    parts = clauses(atom["text"])
    needed = _required(atom, link, parts)
    found, records, generic_only = set(), [], set(needed)
    risks = set()
    for pair in check["links"]:
        i, ref, source, answer = (pair[k] for k in FIELDS)
        require(i in needed and ref in link["clauses"][i]["source_refs"]
                and ref in link["reviewed_refs"] and book[ref]["field"] == "text",
                "Personal detail not cited by this inference clause")
        quote = book[ref]["value"]
        require(source in quote and answer in parts[i], "Detail not found in the stated field and clause")
        require(quote.find(source) == quote.rfind(source) and parts[i].find(answer) == parts[i].rfind(answer),
                "Ambiguous detail span. Select more context")
        start, word = quote.index(source), parts[i].index(answer)
        record = dict(clause_index=i, ref=ref, source_range=[start, start+len(source)],
                      answer_range=[word, word+len(answer)])
        require(record not in records, "Duplicate personal detail link")
        records.append(record)
        found.add(i)
        linked_text = "".join(parts[c["clause_index"]] for c in link["clauses"]
                              if c["clause_index"] in needed and ref in c["source_refs"])
        if _qualification_gap(quote, start, start+len(source), linked_text):
            risks.add(i)
        if not generic(answer) and not generic(source):
            generic_only.discard(i)
    require(found == needed, "Missing detail for an inference clause")
    adjusted = "generic_span" if generic_only else "check_qualifier" if risks else state
    return {"state":adjusted, "links":records}


def apply_to_link(link, result):
    link[KEY] = result
    if result["state"] != "retained":
        link["support"] = "lead_only"
        link["personal_gaps"]["detail_" + result["state"]] = []
