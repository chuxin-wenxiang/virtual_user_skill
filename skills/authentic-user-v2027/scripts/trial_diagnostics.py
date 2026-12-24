#!/usr/bin/env python3
"""Local, aggregate post-trial diagnostics for a sealed single-memory v5 run."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import source_blind as sb
import source_registry as sr
import validation_report as vr
import validation_workflow as vw


def choice(wire):
    pred=wire.get('prediction') if wire else None
    if isinstance(pred,dict) and isinstance(pred.get('direction'),str) and pred['direction'] in dp.DIRECTIONS:
        return pred['direction']
    return None


def estimate_row(case, context, target, raw, strict, candidate, final):
    """Compare against the *same visible records*. No fallback to any control."""
    latest=context['baseline']
    base=latest['direction'] if latest['status']=='available' else None
    mode=dp.history_mode(latest)['direction']
    pred=raw.get('prediction')
    return {'case':case, 'target':target, 'latest':base,
            'mode':mode if mode in dp.DIRECTIONS else None,
            'raw_choice':choice(raw),'strict':choice(raw) if strict else None,
            'precheck':choice(candidate),'final':choice(final),
            'selector':isinstance(pred,dict) and pred.get('reason')==dp.PERSISTENCE,
            'conflict':pred is not None and 'no_supported_estimate' in raw.get('unknowns',[]),
            'transition':'no_baseline' if base is None else 'stable' if base==target else 'changed'}


def score(rows, field):
    groups=defaultdict(list)
    hits=known=equal=gain=loss=missing_cost=0
    for row in rows:
        v,t,b=row[field],row['target'],row['latest']
        known+=v is not None
        hits+=v==t
        equal+=v is not None and v==b
        gain+=b is not None and b!=t and v==t
        loss+=v is not None and v!=t and b==t
        missing_cost+=v is None and b==t
        groups[row['case']].append((v,t))
    means=[sum(v==t for v,t in seq)/len(seq) for seq in groups.values()]
    repeats=[seq for seq in groups.values() if len(seq)>1]
    repeated_values=[{v for v,_ in seq} for seq in repeats]
    return {'people':len(groups),'planned':len(rows),'classified':known,'correct':hits,
            'user_mean_hit':sum(means)/len(means) if means else None,
            'same_as_latest':equal,'gains_over_latest':gain,'wrong_instead_of_correct_latest':loss,
            'missing_instead_of_correct_latest':missing_cost,'people_with_repeats':len(repeats),
            'all_repeats_same_known':sum(None not in values and len(values)==1 for values in repeated_values),
            'all_repeats_right':sum(all(v==t for v,t in seq) for seq in repeats)}


def forecasts(rows):
    return {'raw_persistence_selector':sum(r['selector'] for r in rows),
            'raw_conflicts':sum(r['conflict'] for r in rows),
            'conflicts_kept_as_prediction':sum(r['conflict'] and r['final'] is not None for r in rows),
            'stages':{k:score(rows,k) for k in ('raw_choice','strict','precheck','final','latest','mode')},
            'final_by_transition':{k:score([r for r in rows if r['transition']==k],'final')
                                   for k in ('stable','changed','no_baseline')}}


def support_links(task, assessment, final, book):
    """Read accepted paths as recorded. Never reevaluate legacy semantic verdicts."""
    checks={r['atom_index']:r['clauses'] for r in assessment['items']}
    stored={r['atom_index']:r for r in final.get('reviewed_sources',[])}
    paths=task['precheck']['kept_component_paths']
    for atom,decision,path in zip(task['atom_bindings'],final['component_decisions'],paths,strict=True):
        if decision['status']!='kept':
            continue
        index=atom['atom_index']
        clauses=checks[index]
        refs={r for c in clauses for r in c['source_refs']}
        selected=set(atom['selected_refs'])
        vw.require(refs and refs<=selected, 'Used fields not bound to candidate')
        link={'reviewed_refs':sorted(refs),'clauses':clauses}
        actual=stored.get(index)
        if 'lead_only_by_kind' in final and atom['kind'] in dr.PERSONAL:
            vw.require(actual and set(actual['reviewed_refs'])==refs and actual['kind']==atom['kind']
                       and actual['support'] in ('quote_linked','lead_only'), 'Personal audit differs')
            link=actual
        elif atom['kind']=='topic_hypothesis':
            dr.classify_support(link,book)
        yield (tuple(path),link,selected)


def diagnostic(run_dir, judge_dir, deck=None, *, model_phases_ended=False):
    vw.require(model_phases_ended is True,'Acknowledge both model phases ended before accessing targets')
    directory,run,calls,prompts=vw.load_run(run_dir)
    root=directory.parent
    dest=root/'source-review'
    vw.require(not (directory/'.plan-trial.lock').exists() and not (dest/'.lock').exists(),
               'Resolve active or stale model locks first')
    vw.require(run['model_config']['provider']=='openai-chatgpt-plan' and
               run['skill_version'] not in ('2027.0.0-alpha.13','2027.0.0-alpha.14'),
               'Requires v5 receipts and explicit component decisions')
    for status in (root/'live-status.json',dest/'status.json'):
        vw.require(au.read_object(status)['status'].startswith('completed'),'Model phases incomplete')
    inventory=vr.inventory(directory)
    if deck:
        _,raw,key=sb.verify_deck(directory,deck)
        vw.require(key['run_sha256']==run['run_sha256'],'Wrong source deck')
    else:
        _,raw,_,_=sb.originals(directory)
    # Includes transmitted-body audits and the raw-to-final component partition.
    states,legacy=sb.dispositions(directory,run,raw)
    vw.require(not legacy and (not deck or len(states)==len(key['links'])),'Cannot verify component partition')
    tasks={v['call_id']:v['task'] for v in au.read_object(dest/'private-key.json').values()}
    # Keep targets out of all prior checks and never write a case-level report.
    vw.audit(run['input_dir'],judge_dir)
    _,judges=vw.load_judges(judge_dir,run)
    counts={q:Counter() for q in dp.TASKS}
    links=Counter()
    estimates=[]
    for cid,call in calls.items():
        case,q=call['case'],call['question_id']
        payload=prompts[call['prompt']]['payload']
        c=payload['user_context']
        book=sr.lookup(c['evidence'])
        w=raw[cid]
        strict=au.read_object(root/'attempts'/(cid+'.json'))['status']=='imported'
        task=tasks.get(cid)
        candidate=task['candidate'] if task else None
        path=dest/(cid+'.final.json')
        result=au.read_object(path) if path.exists() else None
        final=result['answer']['wire_answer'] if result else None
        n=counts[q]
        n['planned']+=1
        n['original_v5_valid']+=strict
        n['prechecked']+=candidate is not None
        n['final_saved']+=final is not None
        if task and 'original_task_pass' in task['precheck']:
            n['within_task_contract']+=int(task['precheck']['original_task_pass'])
        if q=='Q2':
            estimates.append(estimate_row(case,c,judges[case]['hidden_segment'],w,strict,candidate,final))
        if q=='Q1':
            n['stat_available']+='T001' in book
            n['raw_selected_stat']+='T001' in w['facts']
            n['final_selected_stat']+=bool(final and 'T001' in final['facts'])
            n['final_had_hypothesis']+=bool(final and final['hypotheses'])
        if q=='Q3':
            n['original_first_present']+=bool(w['hypotheses'])
            n['first_replaced_by_later']+=bool(final and final['hypotheses'] and
                states.get((cid,('hypotheses',0)))!='kept')
        if q=='Q4':
            for stage,answer in (('raw',w),('precheck',candidate),('final',final)):
                both=bool(answer and {'missing_complaint_compensation','missing_amount'}<=set(answer['unknowns']))
                n[stage+'_both_gaps']+=both
                n[stage+'_only_gaps']+=bool(both and not answer['facts'] and not sb.components(answer))
                n[stage+'_answers_with_standalone_fields']+=bool(answer and answer['facts'])
                n[stage+'_standalone_fields']+=len(answer['facts']) if answer else 0
            # Never credit a script-created fallback or a withheld claim as a model's abstention.
            n['raw_exact_double_abstention']+=bool(not w['facts'] and not sb.components(w) and
                len(w['unknowns'])==2 and set(w['unknowns'])==set(dp.COMPLAINT_GAPS))
            n['incomplete_after_precheck']+=bool(task and task['precheck'].get('incomplete_complaint_answer'))
            n['reviewed_account']+=bool(result and result.get('reviewed_payout'))
            n['reviewed_amount']+=bool(result and result.get('reviewed_payout',{}).get('amount'))
            n['final_unresolved']+=bool(final and not final['summaries'] and
                final['unknowns']==['source_scope_boundary'])
        if not result:
            continue
        vw.check_common_answer(payload,result['answer'],dp.NAME)
        assessment=au.read_object(dest/(cid+'.assessment.json'))
        for pos,link,selected in support_links(task,assessment,result,book):
            refs=link['reviewed_refs']
            text=any(book[z]['field']=='text' for z in refs)
            links['kept']+=1
            links['no_text']+=not text
            links['different_selection']+=len(refs)<len(selected)
            links['selected_fields']+=len(selected)
            links['used_fields']+=len(refs)
            links['clauses']+=len(link['clauses'])
            links['varying_clause_sources']+=len({frozenset(v['source_refs']) for v in link['clauses']})>1
            if pos[0]=='hypotheses':
                links['hypotheses']+=1
                links['hypotheses_no_text']+=not text
                links['leads_under_current_rule']+=link['support']=='lead_only'
                links['limited_hypotheses']+=c['capability']['level']=='limited_attitude'
            if pos[0]=='reactions' and 'personal_gaps' in link:
                links['reactions']+=1
                links['reactions_no_text']+=not text
                links['reactions_lead_only']+=link['support']=='lead_only'
            if q=='Q3' and pos==('hypotheses',0):
                n['original_first_kept']+=1
                n['original_first_cited_text']+=text
                n['original_first_quote_linked_under_current_rule']+=link['support']=='quote_linked'
    dispositions=Counter(states.values())
    vw.require(dispositions['kept']==links['kept'] and sum(r['final_saved'] for r in counts.values())
               ==inventory['final_answers_saved'],'Final count mismatch')
    return {'schema':'trial-diagnostics-v1','trial_version':run['skill_version'],'reader_version':au.VERSION,
            'people':len(judges),'planned':len(calls),'final_saved':inventory['final_answers_saved'],
            'raw_components':len(states),'outcomes':{k:dispositions[k] for k in sb.OUTCOMES},
            'questions':counts,'retained_sources':links,'forecast':forecasts(estimates),
            'deck_checked':bool(deck),'local_checks_only':True,'automatic_model_calls':0,
            'human_correctness_assessed':False,'effectiveness_verified':False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('run-dir','judge-dir','output'):
        p.add_argument('--'+name,required=True,type=Path)
    p.add_argument('--deck',type=Path)
    p.add_argument('--model-phases-ended',action='store_true',required=True)
    args=p.parse_args(argv)
    try:
        result=diagnostic(args.run_dir,args.judge_dir,args.deck,model_phases_ended=args.model_phases_ended)
        vw.save(args.output,result)
        print(json.dumps({k:result[k] for k in ('people','planned','final_saved','raw_components','automatic_model_calls')}))
    except (au.InputError,KeyError,ValueError,TypeError,OSError,AttributeError) as exc:
        p.error(str(exc) if isinstance(exc,au.InputError) else 'Check frozen trial, local inputs and output path')


if __name__=='__main__':
    main()
