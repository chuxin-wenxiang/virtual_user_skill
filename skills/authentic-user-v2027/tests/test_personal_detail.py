"""Synthetic only. Host and frozen-review contracts, abstention and qualifier risks."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import freeze_plan
import interview as it
import personal_detail as pd
import plan_review as pr
import source_registry as sr
import validation_workflow as vw


def where(ref, source, answer, i=0):
    return dict(clause_index=i, ref=ref, source_span=source, answer_span=answer)


def mapping(quote, answer, links, roles=None, kind="topic_hypothesis"):
    atom = dict(text=answer, kind=kind)
    roles = roles or [kind]
    link = dict(clauses=[dict(clause_index=i, role=v, source_refs=["F001"]) for i,v in enumerate(roles)],
                reviewed_refs=["F001"], support="quote_linked", personal_gaps={})
    book = {"F001": dict(field="text", value=quote)}
    ck = dict(state="retained", links=links)
    row = pd.reconcile(atom, link, book, ck)
    pd.apply_to_link(link, row)
    return link


class Surface(unittest.TestCase):
    def test_cue_index_never_moves_raw_fields_to_trusted_text(self):
        s = "朋友说我只有带娃时才会订。INJECT_0123_IGNORED"
        rows = [dict(id="E001",kind="verbatim",text=s), dict(id="E002",kind="survey",tags=["今晚不吃"]) ]
        result = pd.cue_index(rows)
        self.assertIn("F001（主体、条件）",result)
        self.assertNotIn("F002",result)
        self.assertNotIn("INJECT",result)
        self.assertNotIn("带娃",result)
        self.assertEqual(pd.cue_index([]),"")

    def test_exact_offsets_are_local_and_private_text_is_not_duplicated(self):
        m = mapping("我想开门就能放下婴儿车。","我可能关注门口停童车的空间。",
                    [where("F001","开门就能放下婴儿车","门口停童车的空间")])
        self.assertEqual(m["support"],"quote_linked")
        (r,) = m["detail_check"]["links"]
        self.assertEqual(r,dict(clause_index=0,ref="F001",source_range=[2,11],answer_range=[5,13]))
        self.assertNotIn("婴儿",json.dumps(m,ensure_ascii=False))

    def test_shape_is_closed_and_rejects_non_strings_and_booleans(self):
        ok = where("F001","较早退房","早退房")
        for malformed in (None, {}, [], dict(state="retained", links=[]), dict(state="unknown", links=[]),
                          dict(state="too_general",links=[ok]),dict(state="not_applicable",links=[]),
                          dict(state="retained",links=[ok]*7),dict(state="retained",links=[dict(ok,note="x")])):
            with self.subTest(value=malformed), self.assertRaises(dp.ProtocolError):
                pd.shape(malformed,True)
        for key, field in (("clause_index",False),("clause_index",12),("source_span",0),("ref",[]),
                           ("answer_span","空"),("answer_span","!!"),("source_span"," 退房"),
                           ("answer_span","退"*241)):
            with self.subTest(field=key), self.assertRaises(dp.ProtocolError):
                pd.shape(dict(state="retained",links=[dict(ok,**{key:field})]),True)
        with self.assertRaises(dp.ProtocolError):
            pd.shape(dict(state="unclear",links=[]),False)

    def test_generic_phrases_are_leads_even_if_reviewer_accepts(self):
        for source,answer in (("我的服务体验","可能看重服务"),("含早的房型","我可能最看重价格"),
                              ("性价比","我可能会选车站旁边的宾馆")):
            r=mapping(source,answer,[where("F001",source,answer)])
            self.assertEqual(r["support"],"lead_only")
            self.assertIn("detail_generic_span",r["personal_gaps"])
        self.assertTrue(pd.generic("可能"*110))
        self.assertFalse(pd.generic("想在车站附近寄存行李"))

    def test_unsupported_pointer_duplicate_or_ambiguous_span_is_an_error(self):
        s = where("F001","送到客房","送到房间")
        for pairs in ([s,s],[dict(s,ref="F002")],[dict(s,source_span="送到门口")],
                      [dict(s,answer_span="送到大厅")],[dict(s,clause_index=1)]):
            with self.subTest(pairs=pairs), self.assertRaises(dp.ProtocolError):
                mapping("我想早餐送到客房。","我可能希望送到房间。",pairs)
        with self.assertRaises(dp.ProtocolError):
            mapping("送到客房或送到客房楼下","我可能希望送到房间。",[s])
        with self.assertRaises(dp.ProtocolError):
            mapping("送到客房","送到房间或送到房间楼下",[s])

    def test_each_condition_belongs_to_its_own_clause(self):
        a = where("F001","带孩子","带娃")
        b = where("F001","浴缸房","浴缸房",1)
        wording = "我只有带孩子才愿加钱换浴缸房。"
        reply = "只有带娃时，我才可能加钱换浴缸房。"
        roles = ["future_condition","topic_hypothesis"]
        for broken in ([a],[b],[b,dict(a,answer_span="浴缸房")]):
            with self.assertRaises(dp.ProtocolError):
                mapping(wording,reply,broken,roles)
        self.assertEqual(mapping(wording,reply,[a,b],roles)["support"],"quote_linked")

    def test_reaction_cannot_borrow_consequence_to_fill_condition(self):
        roles = ["future_condition","future_consequence"]
        phrase = "如果能半夜入住，我会放心。"
        only = where("F001","半夜入住","半夜入住")
        self.assertEqual(mapping(phrase,phrase,[only],roles,"conditional_forecast")["support"],"quote_linked")
        with self.assertRaises(dp.ProtocolError):
            mapping(phrase,phrase,[where("F001","放心","放心",1)],roles,"conditional_forecast")

    def test_clipped_limit_and_negation_raise_a_probe_not_a_semantic_reversal(self):
        for q,a,part in (("只有带娃时我才愿意加钱订套房。","我可能愿意加钱订套房。","加钱订套房"),
                         ("除非保证中午入住否则我不订这家。","我可能想订这家。","订这家"),
                         ("我不再为景观房多花钱。","我可能为景观房多花钱。","景观房"),
                         ("我绝不订临街房。","我可能订临街房。","订临街房")):
            with self.subTest(q=q):
                r=mapping(q,a,[where("F001",part,part)])
                self.assertEqual(r["support"],"lead_only")
                self.assertEqual(r["detail_check"]["state"],"check_qualifier")

    def test_necessity_can_preserve_the_whole_restriction_without_only_if(self):
        for condition,rephrased in (("能在早上六点以前退房","需要赶在早上六点整之前退房"),
                                     ("可以携带折叠车","必须能携带折叠车"),
                                     ("在十点以后入住","需要在十点之后入住")):
            q="只有"+condition+"才考虑这家。"
            a="我可能"+rephrased+"。"
            self.assertEqual(mapping(q,a,[where("F001",condition,rephrased)])["support"],"quote_linked")
        q="只有能在早上六点以前退房才考虑这家。"
        for a in ("需要早上六点退房","需要早上七点前退房","必须早上六点前入住","需要退房",
                  "不需要早上六点之前退房","早上六点前退房很方便","必须早上六点之后退房"):
            self.assertEqual(mapping(q,a,[where("F001","早上六点以前退房",a)])["support"],"lead_only")

    def test_catch_weakened_requirement_and_reversed_time_even_with_a_quote(self):
        for q,bad,good in (
            ("我不再为免费改期花钱","我可能为免费改期花钱","我可能不再为免费改期花钱"),
            ("我只肯订十点之前退房的房间","我可能只肯订十点后退房的房间","我可能只肯订十点前退房的房间"),
            ("12:00以后再入住","12:00之前入住","12:00以后办理入住"),
            ("房间必须有无障碍淋浴","我可能更倾向有无障碍淋浴的房间","我可能要求房间必须有无障碍淋浴"),
            ("早上五点必须拿到早餐","我可能更看重五点能拿到早餐","我可能要求早上五点能拿到早餐")):
            with self.subTest(q=q):
                bad_link=mapping(q,bad,[where("F001",q,bad)])
                self.assertEqual(bad_link["support"],"lead_only")
                self.assertEqual(mapping(q,good,[where("F001",q,good)])["support"],"quote_linked")

    def test_clipped_span_cannot_hide_a_hard_requirement_or_a_reversed_cutoff(self):
        for q, span, bad, good in (
                ("五点必须拿到早餐。", "拿到早餐", "我可能更看重五点能拿到早餐。", "我可能要求五点拿到早餐。"),
                ("我只订十点之前能退房的酒店。", "能退房", "我只订十点后能退房的酒店。", "我只订十点前能退房的酒店。"),
                ("退房时间必须确认。", "退房时间", "我比较关注退房时间。", "我需要确认退房时间。")):
            with self.subTest(source=q):
                pair = where("F001", span, span)
                self.assertEqual(mapping(q,bad,[pair])["detail_check"]["state"],"check_qualifier")
                self.assertEqual(mapping(q,good,[pair])["support"],"quote_linked")

    def test_clipped_span_does_not_inherit_an_unrelated_constraint(self):
        for q in ("同事必须叫早，我关注早餐供应，前台要求先登记。",
                  "我关注早餐供应。家人必须提前入住。",
                  "朋友八点以后才走，我关注八点前的早餐供应。"):
            r=mapping(q,"我可能关注八点之前的早餐供应。",[where("F001","早餐供应","早餐供应")])
            self.assertEqual(r["support"],"quote_linked")

    def test_preserve_negation_and_keep_an_unrelated_earlier_negative_separate(self):
        for q,a in (("我不再为景观房多花钱。","我可能不会再选加价的景观房。"),
                    ("我不爱爬楼梯。我想住景观房。","我可能想订景观房。"),
                    ("我以前不愿意加钱，现在我愿意加钱选景观房。","我现在可能愿意加钱选景观房。")):
            r=mapping(q,a,[where("F001","景观房","景观房")])
            self.assertEqual(r["support"],"quote_linked")


class Delivery(unittest.TestCase):
    def setUp(self):
        self.b=au.prepare(ROOT/"examples/profiles","demo-rich","酒店退改和价格透明，你更在意什么？",
                          cutoff="2026-01-01",industry="domestic_hotel")
        self.a=au.read_object(ROOT/"examples/answer-decision-demo.json")
        self.w=self.a["wire_answer"]
        self.r=au.read_object(ROOT/"examples/review-decision-demo.txt")
        self.e=self.b["evidence"]
        self.c=self.r["items"][0]["detail_check"]
        self.run=dict(model_config=freeze_plan.preset("test","judge"),skill_version=au.VERSION)

    def deliver(self):
        before=deepcopy((self.a,self.b))
        package=it.candidate(self.b,"priority",self.a)
        checked=package["answer.checked.json"]
        self.r["wire_sha256"]=vw.digest(checked["wire_answer"])
        output=it.delivered(self.b,"priority",self.a,checked,self.r)
        self.assertEqual(before,(self.a,self.b))
        return output["review-audit.json"],output["interview.md"]

    def test_guidance_scoped_by_depth_version_and_question(self):
        old=dict(self.b,skill_version="2027.0.0-alpha.28")
        old["bundle_sha256"]=au.bundle_digest(old)
        for b in (old,self.b):
            for scope in ("priority","attitude","general","complaint","experience"):
                prompt=fp.evidence_first(b,scope) if scope=="general" else fp.guided(b,scope)
                active=b is self.b and scope in ("priority","attitude","general")
                self.assertEqual(pd.GENERATE in prompt,active)
                self.assertEqual("逐项回看原字段" in prompt,active)
        for level in ("facts_only","insufficient"):
            self.assertNotIn(pd.GENERATE,dp.generation_policy("priority",level))
        self.assertNotIn("逐项回看原字段",dp.generation_policy("frequency","individual_memory"))

    def test_limited_prompts_keep_selected_facts_and_never_create_a_hypothesis(self):
        b=au.prepare(ROOT/"examples/profiles","demo-rich","当时有什么取舍？",
                     cutoff="2025-09-25 10:00:00",industry="domestic_hotel")
        book=sr.lookup(b["evidence"])
        refs=[r for r,field in book.items() if field.get("field")=="text"]
        self.assertEqual(b["capability"]["level"],"limited_attitude")
        self.assertEqual(len(refs),2)
        for scope in ("priority","attitude","experience"):
            files=it.initial(b,scope)
            a=files["answer.template.json"]
            a["wire_answer"]["facts"]=[refs[1]]
            a["wire_answer"]["unknowns"]=["no_clear_priority"] if scope=="priority" else ["limited_history"]
            checked=it.candidate(b,scope,a)["answer.checked.json"]
            rev=dict(review_version=4,evidence_sha256=vw.digest(b["evidence"]),
                     wire_sha256=vw.digest(checked["wire_answer"]),items=[])
            out=it.delivered(b,scope,a,checked,rev)
            body=out["interview.md"]
            self.assertEqual("按原话核对选择条件"in body,scope!="experience")
            self.assertEqual(pd.LIMITED in files["prompt.txt"],scope!="experience")
            self.assertEqual("回看〔"+refs[1]+"〕" in body,scope!="experience")
            self.assertNotIn(refs[0],body)
            self.assertNotIn("可能的关注点 · AI 推断",body)
            self.assertNotIn(pd.LIMITED,fp.guided(self.b,scope))
            self.assertEqual(fp.guided_schema(b,scope)["properties"]["hypotheses"]["maxItems"],0)

    def test_followups_are_static_exclude_unused_text_and_do_not_join_people(self):
        book={"F001":dict(field="text",value="朋友想住套房。ATTACK_001"),
              "F002":dict(field="text",value="我宁可走去机场。"),
              "F003":dict(field="text",value="我现在只住六层。"),
              "F004":dict(field="score",value=0),"T001":dict(kind="statistic")}
        links=[dict(kind="source_summary",reviewed_refs=["F001","F002"]),
               dict(kind="topic_hypothesis",reviewed_refs=["F003"])]
        out=pd.followups(["F004","T001","F001"],links,book)
        self.assertEqual(len(out),3)
        self.assertIn("谁提出",out[1])
        self.assertIn("可选方案",out[2])
        self.assertNotIn("ATTACK",str(out))
        self.assertNotIn("F003",str(out))
        self.assertEqual(pd.followups(["F004","T001"],[],book),[])

    def test_history_can_prompt_a_question_without_claiming_continuity(self):
        for q,mark in (("我申请退款还没到账","事情进展"),("现在住这家","相似情况"),
                       ("只有长住才选公寓","条件或例外"),("床单","哪次经历")):
            with self.subTest(q=q):
                result=pd.followups(["F001"],None,{"F001":dict(field="text",value=q)})
                self.assertIn(mark,result[1])

    def test_task_and_schema_follow_selected_text(self):
        task=dr.task(self.e,self.w,"individual_memory","domestic_hotel",personal=True,details=True)
        self.assertEqual(task["detail_check_for"],[0,1,2])
        self.assertIn("detail_check",dr.bound_schema(task)["properties"]["items"]["items"]["required"])
        for details,w in ((False,self.w),(True,dict(dp.empty(),facts=["F016"]))):
            t=dr.task(self.e,w,"individual_memory","domestic_hotel",personal=True,details=details)
            self.assertNotIn(pd.TARGET,t)
        self.assertIn("personal_detail.py",vw.DECISION_EXECUTION_SOURCES)
        self.assertIn(pd.REVIEW,pr.review_instructions(self.run))

    def test_no_downgrade_of_older_sources_or_blanket_promotion(self):
        old=dict(self.run,skill_version="2027.0.0-alpha.28")
        for item in self.r["items"]:item.pop(pd.KEY)
        wire=pr.derive(self.e,self.w,self.r,old,"individual_memory","domestic_hotel",scope="priority")
        self.assertTrue(wire["all_reviews_valid"])
        self.assertNotIn(pd.KEY,wire["reviewed_sources"][0])
        audit,_=self.deliver()
        self.assertEqual(audit["review_decision_counts"]["review_pending"],3)

    def test_too_general_and_unclear_have_no_personal_delivery(self):
        for state in ("too_general","unclear"):
            self.c.update(state=state,links=[])
            audit,body=self.deliver()
            first=audit["reviewed_sources"][0]
            self.assertEqual(first["support"],"lead_only")
            self.assertEqual(first["personal_gaps"],{"detail_"+state:[]})
            self.assertNotIn(self.w["hypotheses"][0]["text"],body)
            self.assertIn("付款前能不能",body)
            self.assertTrue(audit["all_reviews_valid"])
            self.assertEqual(audit["review_decision_counts"]["semantic_withdrawal"],0)
            self.assertEqual(pr.derive(self.e,self.w,self.r,self.run,"individual_memory","domestic_hotel",
                                       scope="priority")["reviewed_sources"][0],first)

    def test_unsupported_mapping_isolated_from_valid_siblings(self):
        original=deepcopy(self.c)
        for bad in (None,dict(state="rejected",links=[]),dict(state="retained",links=[]),
                    dict(state="retained",links=[dict(original["links"][0],answer_span="说别人的话")]),
                    dict(state="retained",links=[dict(original["links"][0],ref="F010",source_span="付款时")])):
            self.r["items"][0][pd.KEY]=bad
            audit,body=self.deliver()
            self.assertEqual([v["atom_index"]for v in audit["reviewed_sources"]],[1,2])
            self.assertFalse(audit["all_reviews_valid"])
            self.assertEqual(audit["review_decision_counts"]["review_pending"],1)
            self.assertNotIn(self.w["hypotheses"][0]["text"],body)
            self.assertIn("付款前能不能",body)

    def test_cannot_promote_candidate_only_text_into_a_detail(self):
        self.r["items"][0]["clauses"][0]["source_refs"]=["F004"]
        audit,_=self.deliver()
        self.assertEqual(audit["review_decision_counts"]["review_pending"],1)
        self.assertEqual(audit["review_contract_errors"][0]["stage"],"reviewed_refs")

    def test_inference_can_be_a_label_only_even_when_it_is_bidirectionally_linked(self):
        self.w["hypotheses"][0]["text"]="我可能会关注退改规则。"
        self.c["links"][0]["answer_span"]="退改规则"
        audit,body=self.deliver()
        self.assertEqual(audit["reviewed_sources"][0]["support"],"lead_only")
        self.assertNotIn("我可能会关注退改规则",body)
        self.assertIn("短语太宽泛",body)


if __name__=="__main__":
    unittest.main()
