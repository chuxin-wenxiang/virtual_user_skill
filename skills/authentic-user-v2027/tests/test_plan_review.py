"""Complete mocked generation/audit lifecycle and raw review tamper detection."""
import copy,hashlib,json,sys,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import authentic_user as au,attribution_protocol as ap,validation_workflow as vw,plan_trial as pt,plan_review as pr,chatgpt_plan as cp,trial_audit
import test_validation_workflow as fm
import atomic_protocol as atomic, source_registry as sr
import clause_review as cr
import scope_review as scope
import decision_protocol as decision, decision_review as dr
class PlanReviewTests(unittest.TestCase):
 def test_complete_source_only_review_preserves_candidates_and_detects_tamper(self):
  self.lifecycle(False)
 def test_structural_failure_remains_rejected_in_full_denominator(self):
  self.lifecycle(True)
 def test_atomic_protocol_complete_lifecycle(self):
  self.lifecycle(False,"atomic-bound-v4")
 def test_global_hash_mismatch_is_rejected_without_rewriting_or_losing_other_candidates(self):
  self.lifecycle(False,"atomic-bound-v4",True)
 def test_unassignable_batch_stops_with_first_storage_index_and_no_retry(self):
  self.lifecycle(False,"atomic-bound-v4",batch_invalid=True)
 def test_clause_review_complete_lifecycle_with_script_clause_bindings(self):
  self.lifecycle(False,"atomic-bound-v4",source_protocol=cr.NAME)
 def test_clause_contract_failure_is_pending_without_poisoning_other_candidates(self):
  self.lifecycle(False,"atomic-bound-v4",source_protocol=cr.NAME,clause_invalid=True)
 def test_scope_review_complete_lifecycle_with_roles(self):
  self.lifecycle(False,"atomic-bound-v4",source_protocol=scope.NAME)
 def test_scope_contract_failure_remains_pending(self):
  self.lifecycle(False,"atomic-bound-v4",source_protocol=scope.NAME,clause_invalid=True)
 def test_single_memory_design_complete_mocked_generation_and_source_audit(self):
  self.lifecycle(False,'atomic-bound-v4',source_protocol=scope.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON)
 def test_decision_review_incorrect_hash_cannot_be_repaired(self):
  self.lifecycle(False,decision.NAME,review_invalid=True,source_protocol=dr.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON)
 def test_decision_protocol_complete_lifecycle(self):
  self.lifecycle(False,decision.NAME,source_protocol=dr.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON)
 def test_decision_component_outcomes_cover_every_candidate_in_mixed_lifecycle(self):
  self.lifecycle(False,decision.NAME,source_protocol=dr.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON,decision_mixed=True)
 def test_decision_audit_rejects_tampered_component_decisions(self):
  self.lifecycle(False,decision.NAME,source_protocol=dr.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON,decision_tamper=True)
 def test_payout_requests_are_frozen_reviewed_and_counted(self):
  self.lifecycle(False,decision.NAME,source_protocol=dr.NAME,comparison_kind=fm.vp.MEMORY_COMPARISON,payout=True)
 def lifecycle(self,invalid,protocol_name="field-bound-v3",review_invalid=False,batch_invalid=False,source_protocol=None,clause_invalid=False,comparison_kind=fm.vp.TAG_COMPARISON,decision_mixed=False,decision_tamper=False,payout=False):
  f=fm.ValidationWorkflowTests();f.setUp()
  try:
   root=f.root/'review-plan';root.mkdir();inputs=root/'inputs'
   if payout:
    from test_complaint import BACKGROUND,CLAUSE
    for file in (f.fixture.profiles/'archives_v2027').glob('demo-*.json'):
     profile=au.read_object(file)
     profile['L2_attitude']['verbatims'][0]['text']=BACKGROUND+CLAUSE
     file.write_text(json.dumps(profile))
   if protocol_name in ('atomic-bound-v4',decision.NAME):fm.vp.build(f.fixture.profiles,inputs,root/'new-judge',per_group=1,repeats=2,response_protocol=protocol_name,comparison_kind=comparison_kind)
   else:fm.vp.reframe(f.inputs,inputs)
   manifest=au.read_object(inputs/'manifest.json');protocol=au.read_object(inputs/'protocol.json');protocol['response_protocol']=protocol_name;manifest['protocol_sha256']=vw.digest(protocol)
   (inputs/'protocol.json').write_text(json.dumps(protocol));(inputs/'manifest.json').write_text(json.dumps(manifest))
   config=copy.deepcopy(f.config);config.update(provider='openai-chatgpt-plan',model='synthetic-plan-model',revision='provider-alias:synthetic',synthetic=False,parameters={'temperature':None,'top_p':None,'max_output_tokens':None})
   config['transport']={'route':cp.API+'/responses','store':False,'stream':True,'billing_policy':'subscription_only_no_paid_fallback','reasoning_effort':'low','revision_policy':'provider_alias_exploratory','max_input_characters':40000,'max_output_characters':16000,'reported_output_token_guard':4000,'concurrency':1,'automatic_retries':0,'execution_order':'paired_interleaved_v1','adapter_instructions':'synthetic','response_protocol':protocol_name,'output_schema_sha256':vw.digest(decision.schema() if protocol_name==decision.NAME else atomic.schema() if protocol_name=='atomic-bound-v4' else ap.schema()),'execution_sources_sha256':{}}
   config['transport']['execution_sources_sha256']['record_selection.py']=hashlib.sha256((Path(au.__file__).parent/'record_selection.py').read_bytes()).hexdigest()
   if protocol_name==decision.NAME:
    import freeze_plan
    config=freeze_plan.preset(config['model'],'synthetic-review-model')
   if source_protocol:
    config['transport']['source_review_protocol']=source_protocol
    config['transport']['source_review_model']='synthetic-review-model'
   cf=root/'config.json';cf.write_text(json.dumps(config));rv=au.read_object(f.review_file);rv['inputs_manifest_sha256']=vw.digest(manifest);rf=root/'review.json';rf.write_text(json.dumps(rv));rd=root/'run';vw.freeze(inputs,cf,rf,rd);_,run,calls,_=vw.load_run(rd)
   consent=root/'consent.json';consent.write_text(json.dumps({'run_sha256':run['run_sha256'],'approved':True,'source_review_approved':True,'destination':cp.API+'/responses','subscription_only':True,'human_authorization':'synthetic fixture'}));counter=[];damaged=[]
   def respond(model,prompt,instructions,**kwargs):
    counter.append(1)
    body={'model':model,'instructions':instructions,'input':[{'role':'user','content':[{'type':'input_text','text':prompt}]}],'reasoning':{'effort':'low'},'store':False,'stream':True,'text':{'format':{'type':'json_schema','name':'authentic_user_trial','strict':True,'schema':kwargs['schema']}}}
    generating=instructions in ('synthetic',decision.ADAPTER)
    if generating:wire={'protocol_version':3,'facts':[],'inferences':[],'direction':'unknown','direction_inference':None,'unknowns':['synthetic unknown']}
    if instructions=='synthetic' and protocol_name=='atomic-bound-v4':
     payload=vw.decode_prompt(prompt)[1];book=sr.lookup(payload['user_context']['evidence']);ref=next((r for r,v in book.items() if v.get('field')=='text'),None)
     atoms=[] if ref is None else [{'kind':'conditional_forecast','text':'如果相似体验延续，可能维持评价。','condition':'similar_experience','confidence':'low','anchors':[{'ref':ref,'quote':sr.value_text(book[ref])}]}]
     wire={'protocol_version':4,'facts':[],'atoms':atoms,'direction':'passive' if atoms else 'unknown','direction_atom':0 if atoms else None,'unknowns':['no_observed_outcome']}
    if generating and protocol_name==decision.NAME:
     payload=json.loads(prompt.split('INPUT_JSON:\n',1)[1])
     self.assertEqual(set(payload),{'question','user_context'})
     context=payload['user_context']
     self.assertNotIn('baseline',context)
     self.assertNotIn('latest_score',prompt)
     book=sr.lookup(context['evidence']);ref=next(r for r,v in book.items() if v.get('field')=='score')
     group=next(v['scope'] for k,v in run['generation_requests'].items() if vw.text_digest(prompt)==v['prompt_sha256'])
     self.assertEqual(decision.generation_schema(group,context['capability']['level'],has_stat='T001' in book),kwargs['schema'])
     wire=decision.empty();wire['facts']=[ref];wire['reactions']=[{'text':'如果此次体验改变，可能影响评价。','source_refs':[ref],'confidence':'low'}]
     if decision_mixed:
      wire['reactions'][0]['text']=[
       '如果此次体验改变，可能影响评价。',
       '如果此前获得赔付，可能愿意推荐。',
       '如果此次体验改变，可能影响评价；所选资料未提到投诉。',
       '如果此次评分改变，可能影响态度。',
      ][sum(1 for i in counter if i=='reaction')%4]
      if group in ('attitude','priority'):counter[-1]='reaction'
     if group=='frequency':
      wire=decision.empty()
      if 'T001' in book:wire['facts']=['T001']
      else:wire['unknowns']=['limited_history']
     if group=='complaint':wire=dict(decision.empty(),unknowns=['missing_amount','missing_complaint_compensation'])
     if payout and group=='complaint':
      ref=next(k for k,v in book.items() if v.get('value')==BACKGROUND+CLAUSE)
      wire=dict(decision.empty(),summaries=[dict(text=CLAUSE,confidence='low',source_refs=[ref])])
     if group=='attitude' and context['capability']['level']=='individual_memory':wire['prediction']={'direction':'passive','reason':'仅依据所选历史评分作未校准估计。','source_refs':[ref],'confidence':'low'}
    if instructions=='synthetic' and invalid and len(counter)==1:wire['direction']='promoter'
    if not generating:wire={'reviews':[{'review_id':t['review_id'],'wire_sha256':t['wire_sha256'],'evidence_sha256':t['evidence_sha256'],'items':[]} for t in json.loads(prompt)['tasks']]}
    if not generating and protocol_name=='atomic-bound-v4':
     for row,task in zip(wire['reviews'],json.loads(prompt)['tasks']):
      row['items']=[{'atom_index':i,'verdict':'bounded_hypothesis','issue':'none','used_refs':[a['ref'] for a in atom['anchors']],'missing_refs':[],'problem_span':'','reason':'Synthetic bounded hypothesis'} for i,atom in enumerate(task['candidate']['atoms'])]
      if source_protocol in (cr.NAME,scope.NAME):
       row['review_version']=2
       row['items']=[{'atom_index':i,'clauses':[{'clause_index':j,'premise':'grounded','scope':'within_source','inference':'bounded_hypothesis','source_refs':list(dict.fromkeys(a['ref'] for a in atom['anchors'])),'issue':'none','problem_span':'','reason':'Synthetic grounded and bounded check.'} for j,_ in enumerate(cr.clauses(atom['text']))]} for i,atom in enumerate(task['candidate']['atoms'])]
       if source_protocol==scope.NAME:
        row['review_version']=3
        for item in row['items']:
         for c in item['clauses']:c['role']='future_condition' if c['clause_index']==0 else 'future_consequence'
       if clause_invalid and not damaged and row['items']:
        row['items'][0]['clauses'][0]['clause_index']=11;damaged.append(True)
    if not generating and protocol_name==decision.NAME:
     schema=kwargs['schema']['properties']['reviews']
     self.assertEqual(set(schema['required']),set(schema['properties']))
     self.assertEqual(len(schema['required']),4)
     for task in json.loads(prompt)['tasks']:
      self.assertEqual(schema['properties'][task['review_id']],dr.bound_schema(task,batch=True))
     for row,task in zip(wire['reviews'],json.loads(prompt)['tasks']):
      row['review_version']=4;row['items']=[{'atom_index':a['atom_index'],'clauses':[{'clause_index':c['clause_index'],'role':'future_consequence' if a['kind']=='attitude_estimate' or c['clause_index']>0 else 'future_condition','premise':'grounded','scope':'within_source','inference':'bounded_hypothesis','source_refs':a['selected_refs'],'issue':'none','problem_span':'','reason':'Synthetic assembly fixture, not model validation.'} for c in a['clauses']]} for a in task['atom_bindings']]
      if 'personal_check_for' in task:
       for item in row['items']:
        item['personal_check']=(dict(speaker='self',specificity='same_scope',relation='direct')
           if item['atom_index'] in task['personal_check_for'] else dict.fromkeys(dr.PERSONAL_FIELDS,'not_applicable'))
      if payout and 'payout_check' in task:
       self.assertEqual(task['source_fields'][0]['value'],BACKGROUND+CLAUSE)
       self.assertIn('payout_check',schema['properties'][task['review_id']]['required'])
       for item in row['items']:
        for c in item['clauses']:
         c.update(role='historical_claim',inference='faithful_summary')
       row['payout_check']=dict(state='payment_amount_known',amount='30元',excerpt=CLAUSE)
      if decision_mixed:
       for item,atom in zip(row['items'],task['atom_bindings']):
        if atom['kind']!='conditional_forecast':continue
        if '此前获得赔付' in atom['text']:
         item['clauses'][0].update(premise='unsupported',inference='overclaim',issue='unsupported_presupposition',problem_span=atom['clauses'][0]['text'],reason='Synthetic selected score does not show an earlier compensation event.')
        elif '未提到投诉' in atom['text']:
         item['clauses'][-1].update(role='evidence_boundary',inference='faithful_summary')
        elif '评分改变' in atom['text']:
         item['clauses'][0]['source_refs']=[]
     wire={'reviews':{r['review_id']:r for r in wire['reviews']}}
    if not generating and review_invalid and len(counter)==len(calls)+1:
     if protocol_name==decision.NAME:
      first=next(iter(wire['reviews'].values()))
      first['wire_sha256']=first['wire_sha256'][:-7]
     else:wire['reviews'][0]['wire_sha256']='wrong-candidate'
    if not generating and batch_invalid:wire={'reviews':[]}
    return {'text':json.dumps(wire),'response':{'id':'synthetic-'+str(len(counter)),'status':'completed','model':model,'usage':{'input_tokens':100,'output_tokens':50}},'request_body_sha256':hashlib.sha256(json.dumps(body,ensure_ascii=False).encode()).hexdigest(),'paid_fallback_used':False}
   client=Mock();client.respond.side_effect=respond
   with patch.object(cp,'PlanClient',return_value=client),patch('builtins.print'):
    self.assertEqual(pt.execute(rd,'unused',consent)['status'],'completed_with_structural_failures' if invalid else 'completed')
    state=pr.execute(rd,'unused',consent)
    self.assertEqual(state['status'],'stopped_review_contract' if batch_invalid else 'completed_with_review_rejections' if review_invalid else 'completed_with_pending_reviews' if clause_invalid or decision_mixed else 'completed')
   if batch_invalid:
    dest=root/'source-review';self.assertEqual(len(counter),len(calls)+1)
    self.assertEqual(state['reviewed_answers'],0);self.assertEqual(state['completed_batches'],1)
    receipt=dest/'B001.receipt.json';index=au.read_object(dest/'B001.index.json')
    self.assertEqual(index['receipt_sha256'],hashlib.sha256(receipt.read_bytes()).hexdigest())
    self.assertEqual(list(dest.glob('*.final.json')),[])
    with self.assertRaises(au.InputError):pr.audit(rd)
    return
   a=pr.audit(rd);self.assertEqual(a['global_review_rejections'],int(review_invalid));self.assertEqual(len(list((root/'source-review').glob('*.review-rejected.json'))),int(review_invalid));self.assertEqual(len(list((root/'source-review').glob('*.final.json'))),len(calls)-int(invalid)-int(review_invalid));self.assertEqual(a['structural_rejections'],int(invalid));self.assertEqual(a['reviewed_answers'],len(calls)-int(invalid));self.assertEqual(a['completed_batches'],len(calls)//4);self.assertEqual(len(counter),len(calls)*5//4)
   if source_protocol:
    self.assertEqual(a['review_model'],'synthetic-review-model')
    if not decision_mixed:self.assertEqual(a['review_pending_atom_count'],int(clause_invalid));self.assertEqual(a['all_atom_reviews_valid'],not clause_invalid)
   if protocol_name==decision.NAME:
    dest=root/'source-review';plan=au.read_object(dest/'plan.json');key=au.read_object(dest/'private-key.json')
    planned={key[task['review_id']]['call_id']:task for task in plan['tasks']}
    totals={name:0 for name in ('components','kept','semantic_withdrawal','boundary_policy_withdrawal','review_pending','policy_with_semantic_rejection')}
    final_paths=sorted(dest.glob('*.final.json'))
    self.assertEqual(len(final_paths),len(planned)-int(review_invalid))
    for path in final_paths:
     derived=au.read_object(path);task=planned[derived['call_id']];outcomes=derived['component_decisions']
     self.assertEqual([(row['atom_index'],row['component_path']) for row in outcomes],[(atom['atom_index'],atom['component_path']) for atom in task['atom_bindings']])
     per_candidate={'components':len(outcomes),**{name:sum(row['status']==name for row in outcomes) for name in ('kept','semantic_withdrawal','boundary_policy_withdrawal','review_pending')},'policy_with_semantic_rejection':sum(row['status']=='boundary_policy_withdrawal' and row['semantic_supported'] is False for row in outcomes)}
     self.assertEqual(derived['review_decision_counts'],per_candidate)
     self.assertEqual(per_candidate['components'],sum(per_candidate[name] for name in ('kept','semantic_withdrawal','boundary_policy_withdrawal','review_pending')))
     for name,value in per_candidate.items():totals[name]+=value
    self.assertEqual(a['review_decision_counts'],totals)
    import trial_diagnostics as td
    report=td.diagnostic(rd,root/'new-judge',model_phases_ended=True)
    self.assertEqual(report['people'],4)
    self.assertEqual(report['planned'],len(calls))
    self.assertEqual(report['raw_components'],totals['components']+report['outcomes']['global_review_rejection'])
    self.assertEqual(report['final_saved'],len(calls)-int(review_invalid))
    self.assertEqual(report['forecast']['stages']['strict']['planned'],8)
    q4=report['questions']['Q4']
    if payout:
     self.assertEqual((q4['reviewed_amount'],q4['reviewed_account'],q4['final_only_gaps']),(8,8,0))
     self.assertEqual(q4['final_unresolved'],0)
     self.assertNotIn('30元',json.dumps(report,ensure_ascii=False))
     self.assertNotIn('580元',json.dumps(report,ensure_ascii=False))
    else:
     self.assertEqual(q4['final_only_gaps'],q4['final_saved'])
     self.assertEqual(q4['raw_exact_double_abstention'],8)
    self.assertNotIn('S001',json.dumps(report))
    self.assertNotIn('F001',json.dumps(report))
    self.assertNotIn('Synthetic assembly fixture',json.dumps(report))
    self.assertEqual(totals['components'],sum(len(task['atom_bindings']) for cid,task in planned.items() if not (dest/(cid+'.review-rejected.json')).exists()))
    self.assertEqual(a['review_pending_atom_count'],totals['review_pending'])
    if decision_mixed:
     for status in ('kept','semantic_withdrawal','boundary_policy_withdrawal','review_pending'):self.assertGreater(totals[status],0)
     self.assertFalse(a['all_atom_reviews_valid']);self.assertFalse(a['all_assessments_usable'])
     import source_blind as sb
     deck=root/'blind-deck'
     sb.export(rd,deck)
     checked=td.diagnostic(rd,root/'new-judge',deck,model_phases_ended=True)
     self.assertTrue(checked.pop('deck_checked'))
     self.assertFalse(report.pop('deck_checked'))
     self.assertEqual(report,checked)
     sheet=au.read_object(deck/'reviewer/blank.json')
     sheet.update(origin='synthetic_test',reviewer_alias='fixture')
     for rating in sheet['ratings']:
      rating.update(rating='supported',reason='Synthetic join check')
     vw.save(root/'ratings.json',sheet)
     sb.seal(rd,deck,root/'ratings.json',root/'sealed.json')
     joined=sb.report(rd,deck,root/'sealed.json',root/'joined.json')
     for status in ('kept','semantic_withdrawal','boundary_policy_withdrawal','review_pending'):
      self.assertEqual(totals[status],joined['table'][status]['supported'])
     self.assertEqual(joined['supported_semantic_withdrawals'],totals['semantic_withdrawal'])
     self.assertFalse(au.read_object(root/'joined.json')['reviewer_identity_verified'])
    if decision_tamper:
     path=next(p for p in final_paths if au.read_object(p)['component_decisions']);original=path.read_bytes();derived=au.read_object(path)
     derived['component_decisions'][0]['status']='semantic_withdrawal'
     path.write_text(json.dumps(derived))
     with self.assertRaisesRegex(au.InputError,'Derived output not reproducible'):pr.audit(rd)
     with self.assertRaises(au.InputError):td.diagnostic(rd,root/'new-judge',model_phases_ended=True)
     path.write_bytes(original)
     self.assertEqual(pr.audit(rd)['review_decision_counts'],totals)
   receipt=next((root/'source-review').glob('*.receipt.json'));receipt.write_text(receipt.read_text()+' ')
   with self.assertRaises(au.InputError):pr.audit(rd)
  finally:f.tearDown()
