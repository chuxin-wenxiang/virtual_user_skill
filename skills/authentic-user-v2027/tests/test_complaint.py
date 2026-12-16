"""All cases are invented. No live service, secrets, profiles or scorecards."""
import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import interview as it
import interview_repeat as ir
import plan_review as pr
import source_registry as sr
import validation_workflow as vw

GAPS=list(dp.COMPLAINT_GAPS)
CLAUSE='我投诉后收到了赔付30元。'
BACKGROUND='预订时我付了房费580元。'
QUESTION='我有没有投诉并获赔？如果有，实际收到了多少钱？'


def assessment(evidence, wire, state=2, quote=CLAUSE, amount='30元', reject=False):
    task=dr.task(evidence,wire,'limited_attitude','domestic_hotel',payout=True)
    rows=[]
    for atom in task['atom_bindings']:
        checks=[]
        for c in atom['clauses']:
            check=dict(clause_index=c['clause_index'],role='historical_claim',premise='grounded',
                       scope='within_source',inference='faithful_summary',source_refs=atom['selected_refs'],
                       issue='none',problem_span='',reason='Synthetic contract test only.')
            if reject:
                check.update(premise='unsupported',issue='unsupported_detail',inference='overclaim',
                             problem_span=c['text'])
            checks.append(check)
        rows.append(dict(atom_index=atom['atom_index'],clauses=checks))
    result=dict(review_version=4,evidence_sha256=task['evidence_sha256'],wire_sha256=task['wire_sha256'],items=rows)
    if rows:
        result['payout_check']=dict(state=dp.PAYOUT_STATES[state],excerpt=quote,amount=amount)
        if reject:
            result['payout_check']=dict(state='rejected',excerpt='',amount='')
    return result


def example(text=CLAUSE,source=None,gaps=None):
    records=[dict(id='E001',date='2026-01-01',kind='verbatim',industry='domestic_hotel',
                  score=7,text=text if source is None else source),
             dict(id='E002',date='2026-01-02',kind='survey',industry='domestic_hotel',score=8,tags=['价格'])]
    wire=dict(dp.empty(),unknowns=gaps or [],summaries=[dict(text=text,confidence='low',source_refs=['F001'])])
    return records,wire


def assess(evidence,wire,review):
    return dr.assess(evidence,wire,review,'limited_attitude','domestic_hotel',payout=True)


class ReviewedPayout(unittest.TestCase):
    def pre(self,wire,level='limited_attitude',policy=dp.POLICY):
        return dp.precheck(example()[0],wire,level,'domestic_hotel',scope='complaint',generation=policy)

    def test_scoped_fields_and_levels(self):
        for depth in dp.LEVELS:
            props=dp.generation_schema('complaint',depth)['properties']
            for name in ('facts','hypotheses','reactions'):
                self.assertEqual(props[name]['maxItems'],0)
            self.assertEqual(props['prediction'],{'type':'null'})
            self.assertEqual(props['unknowns']['items']['enum'],GAPS)
            if depth in ('individual_memory','limited_attitude'):
                self.assertEqual(props['summaries']['maxItems'],1)
                self.assertEqual(props['summaries']['items']['properties']['source_refs']['maxItems'],1)
            else:
                self.assertEqual(props['summaries']['maxItems'],0)
                self.assertEqual(props['unknowns']['minItems'],2)
        self.assertEqual(dp.generation_schema('experience','individual_memory')['properties']['facts']['maxItems'],4)

    def test_old_policy_replays_original_q4(self):
        e,w=example()
        c={'evidence':e,'target_industry':'domestic_hotel','capability':{'level':'limited_attitude'},
           'source_catalogue':sr.catalogue(e),'source_map':sr.record_map(e)}
        payload={'question_id':'Q4','question':QUESTION,'user_context':c}
        wire=dict(dp.empty(),facts=['F001'],unknowns=GAPS)
        snapshots={}
        for policy in dp.POLICIES:
            prompts={'a':{'payload':payload}}
            snapshots[policy]=vw.request_index(prompts,policy=policy)
            run={'generation_requests':snapshots[policy],'model_config':{'transport':{'generation_policy':policy}}}
            prompt,spec=vw.request_for(run,{'prompt':'a'},prompts,None,None)
            self.assertEqual((prompt,spec),dp.request(payload,policy=policy))
            checked,log=pr.precheck_task(run,payload,wire)
            self.assertEqual(checked['facts'],['F001'] if policy==dp.FIRST_POLICY else [])
            self.assertEqual(log['original_task_pass'],policy==dp.FIRST_POLICY)
            self.assertEqual(log['generation_policy'],policy)
        self.assertNotEqual(*snapshots.values())
        run['generation_requests']=snapshots[dp.FIRST_POLICY]
        with self.assertRaises(au.InputError):
            vw.request_for(run,{'prompt':'a'},prompts,None,None)

    def test_no_fact_can_become_an_unreviewed_amount(self):
        for ref in sr.lookup(example()[0]):
            wire=dict(dp.empty(),facts=[ref],unknowns=[*GAPS,'source_scope_boundary'])
            checked,log=self.pre(wire)
            self.assertEqual(checked,dict(dp.empty(),unknowns=GAPS))
            self.assertFalse(log['original_task_pass'])
            self.assertEqual(len(log['fact_errors']),1)
            self.assertEqual(len(log['unknown_errors']),1)
            self.assertEqual(wire['facts'],[ref])

    def test_no_silent_credit_for_unanswered_question(self):
        for gaps in ([],GAPS[:1],GAPS[1:],['limited_history']):
            wire=dict(dp.empty(),facts=['F001'],unknowns=gaps)
            checked,log=self.pre(wire)
            self.assertEqual(checked,dict(dp.empty(),unknowns=['source_scope_boundary']))
            self.assertTrue(log['incomplete_complaint_answer'])
            self.assertFalse(log['original_task_pass'])
        checked,log=self.pre(dict(dp.empty(),unknowns=GAPS))
        self.assertTrue(log['original_task_pass'])
        self.assertEqual(checked['unknowns'],GAPS)

    def test_no_cross_record_or_score_only_account(self):
        e,w=example()
        for refs in (['F002'],['F001','F002'],['T001'],['F001','F999']):
            w['summaries'][0]['source_refs']=refs
            checked,log=self.pre(w)
            self.assertFalse(checked['summaries'])
            self.assertEqual(log['component_errors'][0]['component_path'],['summaries',0])
            self.assertFalse(log['original_task_pass'])

    def test_inconsistent_unknown_codes_isolate_the_account(self):
        e,w=example(gaps=GAPS[:1])
        checked,log=self.pre(w)
        self.assertEqual(checked['unknowns'],['source_scope_boundary'])
        self.assertFalse(checked['summaries'])
        self.assertFalse(log['original_task_pass'])

    def test_review_slot_requested_only_for_a_claim(self):
        e,w=example()
        for pay,wire,required in ((False,w,False),(True,w,True),(True,dict(dp.empty(),unknowns=GAPS),False)):
            task=dr.outbound_task(e,wire,payout=pay)
            spec=dr.bound_schema(task)
            self.assertEqual('payout_check' in task,required)
            self.assertEqual('payout_check' in spec['required'],required)
            self.assertNotIn('evidence',task)
            if required:
                self.assertIn('退款',task['payout_check'])
                self.assertEqual(set(spec['properties']['payout_check']['required']),{'amount','state','excerpt'})
            else:
                self.assertNotIn('payout_check',spec['properties'])

    def test_three_levels_have_literal_sources(self):
        for state,txt,amount,gaps in [(0,'我上次投诉后还没收到赔付。','',GAPS),
                                      (0,'我已经投诉，客服在跟进。','',GAPS),
                                      (1,'我投诉后已经收到赔付。','',GAPS[1:]),
                                      (2,CLAUSE,'30元',[]),(2,'本人投诉后收到赔偿15.80美元。','15.80美元',[])]:
            e,w=example(txt,BACKGROUND+txt,gaps)
            checked,log=self.pre(w)
            self.assertEqual(checked,w)
            self.assertTrue(log['original_task_pass'])
            result,audit=assess(e,w,assessment(e,w,state,txt,amount))
            self.assertEqual(audit['review_decision_counts']['kept'],1,txt)
            self.assertEqual(audit['reviewed_payout']['excerpt'],txt)
            self.assertEqual(result,w)

    def test_batch_and_guided_review_have_same_safeguards(self):
        e,w=example()
        review=assessment(e,w)
        run={'model_config':{'transport':dict(generation_policy=dp.POLICY,response_protocol=dp.NAME,
              source_review_protocol=dr.NAME,review_binding=dr.BOUND_SCHEMA)}}
        task=dr.task(e,w,payout=True)|dict(review_id='A0001')
        spec=pr.request_schema(run,[task])['properties']['reviews']['properties']['A0001']
        self.assertIn('payout_check',spec['required'])
        for amount,count in [('30元',1),('300元',0)]:
            review['payout_check']['amount']=amount
            result=pr.derive(e,w,review,run,'limited_attitude','domestic_hotel',scope='complaint')
            guided,audit=assess(e,w,review)
            self.assertEqual(guided,result['answer']['wire_answer'])
            self.assertEqual(result['review_decision_counts'],audit['review_decision_counts'])
            self.assertEqual(result['review_decision_counts']['kept'],count)

    def pending(self,e,w,review):
        before=copy.deepcopy((e,w,review))
        result,audit=assess(e,w,review)
        self.assertEqual(before,(e,w,review))
        self.assertEqual(result,dict(dp.empty(),unknowns=['source_scope_boundary']))
        self.assertEqual(audit['review_decision_counts']['review_pending'],1)
        self.assertNotIn('reviewed_payout',audit)
        self.assertFalse(audit['reviewed_sources'])

    def test_fail_closed_on_missing_amount_review_or_conflicts(self):
        e,w=example()
        for check in (None,{},dict(state='no_confirmed_payment',amount='',excerpt=CLAUSE),
                      dict(state='rejected',amount='',excerpt=''),dict(state='payment_amount_known',amount='30元',excerpt=''),
                      dict(state='payment_amount_known',amount=30,excerpt=CLAUSE)):
            review=assessment(e,w)
            if check is None:review.pop('payout_check')
            else:review['payout_check']=check
            self.pending(e,w,review)

    def test_mismatched_amount_currency_and_substrings(self):
        for source,amount in (('我投诉后收到了赔付130元。','30元'),('我投诉后收到了赔付30美元。','30元'),
                              ('我投诉后收到了赔付330元。','330元'),('我投诉后收到了赔付30元左右。','30元'),
                              ('我投诉后收到了赔付30元及退款20元。','30元'),
                              ('我投诉后收到了赔付约30元。','30元'),('我投诉后收到了赔付二百三十元。','30元')):
            with self.subTest(source=source):
                e,w=example(source=source)
                self.pending(e,w,assessment(e,w,2,source,amount))

    def test_negative_and_speaker_context_do_not_drop_out(self):
        for source,excerpt in [('客服说如果'+CLAUSE,CLAUSE),('我投诉后还未收到赔付30元。','我投诉后还未收到赔付30元。'),
                               ('朋友说'+CLAUSE,CLAUSE),(CLAUSE+'更正，其实是退款。',CLAUSE),
                               (CLAUSE+'后来又被扣走。',CLAUSE),('我朋友投诉后收到了赔付30元。','我朋友投诉后收到了赔付30元。'),
                               ('我投诉后收到了退款30元。','我投诉后收到了退款30元。'),
                               ('我投诉后收到了房费30元，赔付还在等。','我投诉后收到了房费30元，赔付还在等。')]:
            with self.subTest(source=source):
                e,w=example(source=source)
                self.pending(e,w,assessment(e,w,2,excerpt,'30元'))

    def test_denial_cannot_be_recast_as_a_confirmed_payment(self):
        e,w=example(CLAUSE,gaps=GAPS)
        self.pending(e,w,assessment(e,w,0,CLAUSE,''))
        txt='我投诉后收到了赔付。'
        e,w=example(txt,gaps=GAPS)
        self.pending(e,w,assessment(e,w,0,txt,''))

    def test_receipt_of_a_notification_is_not_receipt_of_the_money(self):
        for text in ('我投诉了。她收到赔付30元。','我投诉后不一定收到赔付30元。',
                     '我投诉后要是收到赔付30元就好了。','我投诉后可能收到赔付30元。',
                     '我投诉后收到了赔付30元的申请表。','我投诉后收到一条关于赔付30元的通知。',
                     '我投诉并收到客服回复，赔付30元还在审核。','我投诉后收到的是短信，要求赔付30元。',
                     '我投诉得到赔偿30元的消息是假的。','我投诉后收到了赔付30元至45元。'):
            with self.subTest(text=text):
                e,w=example(source=text)
                self.pending(e,w,assessment(e,w,2,text,'30元'))

    def test_unconfirmed_complaints_keep_the_exact_status_and_no_amount(self):
        for text in ('我投诉了。','我投诉后未获赔。','我上次投诉后还没有收到任何赔偿。','我投诉，平台正在处理。'):
            with self.subTest(text=text):
                e,w=example(text,source=BACKGROUND+text,gaps=GAPS)
                self.assertEqual(assess(e,w,assessment(e,w,0,text,''))[0],w)
        for text in ('我没投诉。','我投诉后赔了三万。','我投诉得到补偿。','我投诉后平台打给我一百。',
                     '我投诉后没收到短信，但收到了赔款。','我朋友投诉后我没获赔。','我投诉后客服承诺赔偿半万。'):
            with self.subTest(text=text):
                e,w=example(text,gaps=GAPS)
                self.pending(e,w,assessment(e,w,0,text,''))
        for changed in ('我投诉了。','我投诉后还没收到赔付。','我投诉，客服在跟进。'):
            actual='我投诉后未获赔。'
            e,w=example(changed,source=actual,gaps=GAPS)
            self.pending(e,w,assessment(e,w,0,actual,''))

    def test_zero_reversal_and_later_receipt_are_not_clear(self):
        for amount in ('0元','0.00美元','￥0.00'):
            text=CLAUSE.replace('30元',amount)
            e,w=example(text)
            self.pending(e,w,assessment(e,w,2,text,amount))
        for suffix in ('不过后来又退回了。','这笔被扣回了。','上面是例句。'):
            e,w=example(source=CLAUSE+suffix)
            self.pending(e,w,assessment(e,w))
        first='我投诉后还没收到赔付。'
        e,w=example(first,source=first+'后来获赔了。',gaps=GAPS)
        self.pending(e,w,assessment(e,w,0,first,''))

    def test_payment_must_still_hold_with_whole_record(self):
        for afterwards in ('后来客服说是打错款了。','没有这回事。','之后被冲正。','后来才知道是退款。',
                           '后来没收到。','我投诉后还收到赔付10元。','这笔并非赔付。','我听说是同事的。'):
            with self.subTest(afterwards=afterwards):
                e,w=example(source=CLAUSE+afterwards)
                self.pending(e,w,assessment(e,w))

    def test_unrelated_background_and_unambiguous_payment_wording(self):
        for source,excerpt in ((CLAUSE+'另有早餐。',CLAUSE),(BACKGROUND+CLAUSE,CLAUSE),
                               ('这次我投诉，平台实际赔付了我30元。',)*2,
                               ('我投诉后，赔款30元已经到账。',)*2, ('我投诉后获赔30元。',)*2):
            with self.subTest(source=source):
                e,w=example(source=source)
                self.assertEqual(assess(e,w,assessment(e,w,2,excerpt,'30元'))[0],w)

    def test_conservative_cases_require_manual_work_instead_of_auto_rejection(self):
        for source,amount in (('我投诉后收到赔付三十元。','三十元'),('我投诉后收到了赔偿金1,200元。','1,200元'),
                              ('我因为预订失败投诉过，酒店随后赔了我30元。','30元')):
            e,w=example(source,source)
            self.pending(e,w,assessment(e,w,2,source,amount))

    def test_equal_amount_does_not_support_changed_payer_time_or_channel(self):
        actual='这次我投诉，平台实际赔付了我30元。'
        for summary in ('我投诉后收到了酒店的赔付30元。','我上次投诉后收到了赔付30元。',
                        '我向客服投诉后最终拿到了赔付30元。','我投诉后收到了理赔款30元。'):
            e,w=example(summary,actual)
            self.pending(e,w,assessment(e,w,2,actual,'30元'))
        for summary in (actual,CLAUSE):
            e,w=example(summary,actual)
            self.assertEqual(assess(e,w,assessment(e,w,2,actual,'30元'))[0],w)
        e,w=example('我投诉后收到了酒店的赔付。','我投诉后收到了赔付。',GAPS[1:])
        self.pending(e,w,assessment(e,w,1,'我投诉后收到了赔付。',''))

    def test_insurance_claim_alone_is_not_complaint_payment(self):
        actual='我投诉后收到了理赔款30元。'
        e,w=example(CLAUSE,actual)
        self.pending(e,w,assessment(e,w,2,actual,'30元'))

    def test_explicit_semantic_rejection_stays_separate(self):
        e,w=example()
        final,audit=assess(e,w,assessment(e,w,reject=True))
        self.assertEqual(final['unknowns'],['source_scope_boundary'])
        self.assertEqual(audit['review_decision_counts']['semantic_withdrawal'],1)
        self.assertEqual(audit['review_decision_counts']['review_pending'],0)
        self.assertNotIn('reviewed_payout',audit)

    def test_omitted_gap_and_wrong_digest_do_not_pass(self):
        e,w=example()
        review=assessment(e,w)
        review['wire_sha256']='a'*64
        with self.assertRaises(dp.ProtocolError):
            assess(e,w,review)
        with self.assertRaises(dp.ProtocolError):
            assess(e,dict(w,facts=['F002']),review)


class ComplaintInterview(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.profiles=self.root/'profiles'
        folder=self.profiles/'archives_v2027'
        folder.mkdir(parents=True)
        e,w=example()
        record=dict(e[0],text=BACKGROUND+CLAUSE)
        user={'buyer_id':'demo-payout','synthetic':True,
              'L2_attitude':{'verbatims':[record],'nps_history':[e[1]]}}
        vw.save(folder/'demo-payout.json',user)
        self.bundle=au.prepare(self.profiles,'demo-payout',QUESTION,cutoff='2026-02-01',industry='domestic_hotel')
        self.assertEqual(self.bundle['capability']['level'],'limited_attitude')
        self.wire=w

    def job(self,folder,wire=None,amount='30元',quote=CLAUSE):
        directory=self.root/folder
        it.start(directory,self.bundle,'complaint')
        answer=au.read_object(directory/'answer.template.json')
        answer['wire_answer']=wire or self.wire
        vw.save(directory/'answer.json',answer)
        it.step(directory,'review')
        checked=au.read_object(directory/'answer.checked.json')['wire_answer']
        review=assessment(self.bundle['evidence'],checked,2,quote,amount)
        vw.save(directory/'review.json',review)
        it.step(directory,'finish')
        state=it.step(directory,'verify')
        self.assertEqual(au.read_object(directory/'answer.json'),answer)
        return state,(directory/'interview.md').read_text()

    def test_reader_gets_excerpt_not_unrelated_amount(self):
        state,body=self.job('success')
        self.assertEqual(state['status'],'verified')
        self.assertIn(CLAUSE,body)
        self.assertNotIn('580',body)
        self.assertIn('原话摘录',body)
        self.assertIn(BACKGROUND,(self.root/'success'/'review-prompt.txt').read_text())
        self.assertIn('payout_check',(self.root/'success'/'review-prompt.txt').read_text())
        self.assertEqual('> 合成示例，使用预写的回答及审核。没有调用模型或使用真人资料。\n\n'+body,
                         (ROOT/'examples/complaint-demo.md').read_text())

    def test_default_cli_recognizes_real_payout_questions_without_guessing_from_profiles(self):
        for i,(question,scope,option) in enumerate([
                ('我上次投诉后赔了多少钱？','complaint',[]), (QUESTION,'complaint',[]),
                ('有没有申请退款？','experience',[]), ('这笔房费的金额？','experience',[]),
                ('有没有投诉？','experience',[]), ('哪些条件会影响我是否看重赔偿？','priority',['--scope','priority'])]):
            path=self.root/('case-'+str(i))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(it.main(['start','--dir',str(path),'--profiles-dir',str(self.profiles),
                                          '--buyer-id','demo-payout','--question',question]+option),0)
            self.assertEqual(au.read_object(path/'run.json')['scope'],scope)

    def test_wrong_scope_cannot_attach_fields_to_double_gap(self):
        w=dict(self.wire,facts=['F001'],unknowns=GAPS)
        for scope in ('experience','general'):
            checked,log=dp.precheck(self.bundle['evidence'],w,'limited_attitude','domestic_hotel',scope=scope)
            self.assertEqual(checked,dict(dp.empty(),unknowns=GAPS))
            self.assertFalse(log['original_task_pass'])
            self.assertEqual(log['component_errors'][0]['component_path'],['summaries',0])
        self.assertEqual(w['facts'],['F001'])

    def test_mismatch_is_pending_not_model_abstention(self):
        state,body=self.job('wrong-amount',amount='580元')
        self.assertEqual(state['status'],'pending')
        self.assertIn('核实',body)
        self.assertNotIn('580',body)
        self.assertNotIn('30元',body)
        self.assertNotIn('历史证据',body)
        self.assertEqual(state['counts']['review_pending'],1)

    def test_standalone_fields_remain_only_in_raw_audit(self):
        wire=dict(dp.empty(),facts=['F001','F002'],unknowns=GAPS)
        state,body=self.job('no-support',wire)
        self.assertEqual(state['status'],'verified')
        self.assertIn('不足以确认',body)
        self.assertNotIn('580',body)
        self.assertNotIn(CLAUSE,body)
        self.assertNotIn('F001',body)
        pre=au.read_object(self.root/'no-support/precheck.json')
        self.assertTrue(pre['raw_strict_v5'])
        self.assertFalse(pre['raw_task_pass'])
        self.assertEqual(len(pre['precheck']['fact_errors']),2)
        prompt=(self.root/'no-support/review-prompt.txt').read_text().split('\n审核任务\n')[1]
        self.assertNotIn('580',prompt)
        self.assertNotIn('payout_check',prompt)
        self.assertEqual(json.loads(prompt)['source_fields'],[])

    def test_repeat_never_lifts_unreviewed_amounts_out_of_full_field(self):
        self.job('first')
        self.job('second',amount='580元')
        a,b,d=(self.root/n for n in ('first','second','compare'))
        ir.execute(a,b,d)
        ir.execute(a,b,d,verify=True)
        md=(d/'comparison.md').read_text()
        self.assertIn(CLAUSE,md)
        self.assertNotIn('580',md)
        self.assertNotIn('580元',(d/'comparison.json').read_text())
        self.assertIn('待复核',md)
        self.assertIsNone(au.read_object(d/'comparison.json')['same_delivered_wording'])

    def test_disallow_truncated_excerpt_and_tampered_audit(self):
        _,body=self.job('partial',quote=CLAUSE[1:])
        self.assertNotIn('30元',body)
        self.job('altered')
        path=self.root/'altered/review-audit.json'
        audit=au.read_object(path)
        audit['reviewed_payout']['excerpt']=BACKGROUND
        path.write_text(json.dumps(audit))
        with self.assertRaises(au.InputError):
            it.step(path.parent,'verify')

    def test_alpha20_keeps_prior_scope_and_interview_contract(self):
        old=copy.deepcopy(self.bundle)
        old['skill_version']='2027.0.0-alpha.20'
        old['bundle_sha256']=au.bundle_digest(old)
        with self.assertRaises(au.InputError):
            it.initial(old,'complaint')
        init=it.initial(old,'experience')
        self.assertIn('其他数组留空',init['prompt.txt'])
        orig=init['answer.template.json']
        orig['wire_answer'].update(facts=['F001'],unknowns=GAPS)
        out=it.candidate(old,'experience',orig)
        self.assertEqual(out['precheck.json']['generation_policy'],dp.FIRST_POLICY)
        self.assertEqual(out['answer.checked.json']['wire_answer']['facts'],['F001'])
        self.assertNotIn('payout_check',out['review-prompt.txt'])


if __name__=='__main__':
    unittest.main()
