#!/usr/bin/env python3
"""Blind v5 source assessment. No endpoint and no held-out outcome access."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import secrets

import authentic_user as au
import decision_protocol as dp
import source_registry as sr
import validation_workflow as vw

KINDS = {'summaries':'source_summary', 'hypotheses':'topic_hypothesis',
         'reactions':'conditional_forecast', 'prediction':'attitude_estimate'}
RATINGS = ('supported', 'partial', 'unsupported', 'uncertain')
ORIGINS = ('human_self_report', 'assistant_review', 'synthetic_test')
OUTCOMES = ('kept', 'semantic_withdrawal', 'boundary_policy_withdrawal', 'review_pending',
            'precheck_withdrawal', 'structural_rejection', 'global_review_rejection')
require = vw.require


def components(wire):
    require(isinstance(wire, dict) and wire.get('protocol_version') == 5, 'Only raw v5 candidates')
    items = {}
    for group in KINDS:
        values = wire[group]
        if group == 'prediction':
            values = [] if values is None else [values]
        require(isinstance(values, list), 'Invalid raw component list')
        for i, value in enumerate(values):
            require(isinstance(value, dict), 'Invalid component')
            path = (group,) if group == 'prediction' else (group, i)
            items[path] = value
    return items


def source_task(payload, path, item):
    """One isolated judgment. No other statement, model verdict or hidden score."""
    context = payload['user_context']
    evidence = context['evidence']
    book = sr.lookup(evidence)
    field_refs = defaultdict(dict)
    for ref, field in book.items():
        if ref.startswith('F'):
            field_refs[field['evidence_id']][field['field']] = ref
    index = [{'record':r['id'], 'kind':r['kind'], 'industry':r['industry'],
              'date':r['date'], 'fields':field_refs[r['id']]} for r in evidence]
    selected = []
    for ref in item['source_refs']:
        require(isinstance(ref,str) and re.fullmatch(r'F[0-9]{3,}',ref), 'Invalid field selector format')
        if ref not in book:
            selected.append({'ref':ref, 'unavailable':True})
            continue
        v = book[ref]
        selected.append({k:v[k] for k in ('ref','evidence_id','field','value')})
    text = dp.prediction_text(item, book) if path[0] == 'prediction' else item['text']
    require(isinstance(text, str) and isinstance(payload['question'], str), 'Missing statement or question')
    return {'question':payload['question'], 'target_industry':context['target_industry'],
            'kind':KINDS[path[0]], 'text':text, 'selected':selected, 'index':index}


def originals(run_dir):
    directory, run, calls, prompts = vw.load_run(run_dir)
    require(run['model_config'].get('transport',{}).get('response_protocol')==dp.NAME,
            'Frozen decision run is required')
    incoming = directory.parent/'incoming'
    require({p.stem for p in incoming.glob('*.json')} == set(calls), 'Incomplete or extra raw responses')
    wires, tasks, hashes = {}, {}, {}
    for cid, call in calls.items():
        path = vw.safe_path(incoming, cid+'.json')
        response = au.read_object(path)
        require(vw.validate_response(run, calls, prompts, response, check_answer=False) == cid,
                'Mismatched raw candidate')
        wire = response['answer']['wire_answer']
        payload = prompts[call['prompt']]['payload']
        hashes[cid] = vw.digest(response)
        wires[cid] = wire
        for location, item in components(wire).items():
            tasks[(cid, location)] = source_task(payload, location, item)
    return run, wires, tasks, hashes


def build_deck(run, tasks, hashes, salt):
    require(tasks and re.fullmatch(r'[0-9a-f]{64}',salt), 'Empty task set or invalid shuffle salt')
    links, deck = {}, []
    for (cid, path), task in tasks.items():
        token = vw.digest([salt, run['run_sha256'], cid, path])[:24]
        require(token not in links, 'Task collision')
        links[token] = {'call':cid, 'path':list(path)}
        deck.append({'id':token, **task})
    deck.sort(key=lambda r:r['id'])
    pack = {'schema':'source-blind-v1', 'tasks':deck}
    key = {'schema':'private-link-v1', 'run_sha256':run['run_sha256'], 'raw':hashes,
           'salt':salt, 'links':links, 'deck_sha256':vw.digest(pack)}
    return key, pack


def html(pack):
    template = Path(__file__).with_name('source_blind.html').read_text(encoding='utf-8')
    # Untrusted strings enter only a JSON data block, never markup or script.
    data = au.canonical({'pack':pack, 'commitment':vw.digest(pack)}).replace('<',r'\u003c')
    return template.replace('@@BLIND_DATA@@', data)


def export(run_dir, directory):
    run, wires, tasks, hashes = originals(run_dir)
    key, pack = build_deck(run, tasks, hashes, secrets.token_hex(32))
    root = vw.new_dir(directory)
    reviewer = vw.new_dir(root/'reviewer')
    vw.save(root/'private-link.json', key)
    au.write_new(reviewer/'tasks.json', au.canonical(pack)+'\n')
    au.write_new(reviewer/'review.html', html(pack))
    sheet = {'deck_sha256':key['deck_sha256'], 'origin':None, 'reviewer_alias':None,
             'ratings':[{'id':t['id'],'rating':None,'reason':''} for t in pack['tasks']]}
    vw.save(reviewer/'blank.json', sheet)
    return {'responses':len(wires),'tasks':len(tasks),
            'responses_without_components':sum(not components(w) for w in wires.values()),
            'scope':'source only, no model dispositions or later outcomes'}


def check_sheet(sheet, key):
    require(set(sheet) == {'deck_sha256','origin','reviewer_alias','ratings'} and
            sheet['deck_sha256'] == key['deck_sha256'], 'Scores belong to another deck')
    alias = sheet['reviewer_alias']
    require(sheet['origin'] in ORIGINS and isinstance(alias,str) and
            re.fullmatch(r'[a-zA-Z0-9_-]{1,40}',alias), 'Use a reviewer alias and declared origin')
    require(isinstance(sheet['ratings'],list), 'Missing ratings')
    ratings = {}
    for item in sheet['ratings']:
        require(isinstance(item,dict) and set(item)=={'id','rating','reason'}, 'Unexpected score fields')
        token = item['id']
        reason = item['reason']
        require(isinstance(token,str) and token in key['links'] and token not in ratings,
                'Unknown or duplicate task')
        require(item['rating'] in RATINGS and isinstance(reason,str) and 1 <= len(reason.strip()) <= 600,
                'Missing rating or reason')
        ratings[token] = item['rating']
    require(ratings.keys()==key['links'].keys(), 'All tasks must be rated')
    return ratings


def verify_deck(run_dir, directory):
    root = Path(directory)
    key = au.read_object(root/'private-link.json')
    run, wires, tasks, hashes = originals(run_dir)
    expected, pack = build_deck(run, tasks, hashes, key['salt'])
    require(key==expected and au.read_object(root/'reviewer/tasks.json')==pack and
            (root/'reviewer/review.html').read_text(encoding='utf-8')==html(pack),
            'Originals, private links or reviewer materials changed')
    return run, wires, key


def seal(run_dir, directory, scores, output):
    _, _, key = verify_deck(run_dir, directory)
    sheet = au.read_object(scores)
    ratings = check_sheet(sheet, key)
    result = {'scores':sheet,'scores_sha256':vw.digest(sheet),'key_sha256':vw.digest(key)}
    vw.save(output, result)
    return {'ratings':len(ratings), 'declared_origin':sheet['origin'], 'scores_sha256':result['scores_sha256'],
            'reviewer_identity_verified':False}


def sealed_ratings(record, key):
    sheet = record['scores']
    require(record['key_sha256']==vw.digest(key) and record['scores_sha256']==vw.digest(sheet),
            'Scores or links changed after sealing')
    return check_sheet(sheet, key)


def component_status(wire, candidate, final, *, legacy=False):
    """Translate compacted precheck paths back to raw paths, including exact duplicates."""
    raw = components(wire)
    content = components(candidate)
    pre = final['precheck']
    require(final['original_wire_sha256']==vw.digest(wire) and final['candidate_sha256']==vw.digest(candidate),
            'Wrong original or prechecked candidate')
    kept = [tuple(p) for p in pre['kept_component_paths']]
    dropped = [tuple(e['component_path']) for e in pre['component_errors']]
    require(len(kept)==len(content) and len(kept)+len(dropped)==len(raw)
            and set(kept+dropped)==set(raw), 'Precheck path partition changed')
    links = dict(zip(content, kept, strict=True))
    require(kept==[p for p in raw if p not in dropped] and
            all(k[0]==v[0] and content[k]==raw[v] for k,v in links.items()), 'Precheck rewrote a component')
    status = {p:'precheck_withdrawal' for p in dropped}
    pending = {tuple(e['component_path']) for e in final['review_contract_errors']}
    policy = {tuple(e['component_path']) for e in final['policy_withdrawals']}
    require(not pending & policy and pending | policy <= content.keys(), 'Invalid review status paths')
    delivered = components(final['answer']['wire_answer'])
    if legacy:
        # Old releases lack decision rows. Infer only when the mapping is unique.
        for p, item in content.items():
            if p in pending or p in policy:
                continue
            others = [q for q,v in content.items() if q[0]==p[0] and v==item and q not in pending|policy]
            require(len(others)==1, 'Legacy duplicate cannot be attributed unambiguously')
            present = any(q[0]==p[0] and v==item for q,v in delivered.items())
            status[links[p]] = 'kept' if present else 'semantic_withdrawal'
        status.update({links[p]:'review_pending' for p in pending})
        status.update({links[p]:'boundary_policy_withdrawal' for p in policy})
    else:
        decisions = final['component_decisions']
        require(len(decisions)==len(content), 'Missing component dispositions')
        for i, (path, decision) in enumerate(zip(content, decisions, strict=True)):
            outcome = decision['status']
            require(decision['atom_index']==i and tuple(decision['component_path'])==path and
                    outcome in OUTCOMES[:4] and (path in pending)==(outcome=='review_pending') and
                    (path in policy)==(outcome=='boundary_policy_withdrawal'), 'Mismatched component disposition')
            status[links[path]] = outcome
    require([(p[0],v) for p,v in raw.items() if status[p]=='kept'] ==
            [(p[0],v) for p,v in delivered.items()], 'Final content differs from kept components')
    return status


def dispositions(run_dir, run, wires):
    import plan_review
    import trial_audit
    directory = Path(run_dir).resolve()
    dest = directory.parent/'source-review'
    legacy = run['skill_version'] in ('2027.0.0-alpha.13','2027.0.0-alpha.14')
    if not legacy:
        trial_audit.audit(directory)
        plan_review.audit(directory)
    plan = au.read_object(dest/'plan.json')
    key = au.read_object(dest/'private-key.json')
    by_call = {v['call_id']:v['task'] for v in key.values()}
    rejected = plan['structural_rejections']
    require(plan['run_sha256']==run['run_sha256'] and len(by_call)==len(key)==len(plan['tasks'])
            and all(key[t['review_id']]['task']==t for t in plan['tasks'])
            and by_call.keys() | rejected.keys()==wires.keys() and not by_call.keys() & rejected.keys(),
            'Review grid differs from raw candidates')
    results = {}
    for cid, wire in wires.items():
        if cid in rejected:
            require(rejected[cid]['candidate_sha256']==vw.digest(wire), 'Wrong rejected candidate')
            state = dict.fromkeys(components(wire),'structural_rejection')
        else:
            task = by_call[cid]
            require(task['original_wire_sha256']==vw.digest(wire), 'Review based on another raw candidate')
            path = dest/(cid+'.review-rejected.json')
            if path.exists():
                require(au.read_object(path)['candidate_sha256']==task['wire_sha256'], 'Wrong rejected review')
                state = dict.fromkeys(components(wire),'global_review_rejection')
            else:
                final = au.read_object(dest/(cid+'.final.json'))
                require(final['call_id']==cid and final['precheck']==task['precheck'] and
                        final['assessment_sha256']==vw.digest(au.read_object(dest/(cid+'.assessment.json'))),
                        'Final output linkage mismatch')
                state = component_status(wire, task['candidate'], final, legacy=legacy)
        results.update({(cid,p):v for p,v in state.items()})
    return results, legacy


def confusion(pairs):
    table = {outcome:Counter(dict.fromkeys(RATINGS,0)) for outcome in OUTCOMES}
    for outcome, rating in pairs:
        require(outcome in OUTCOMES and rating in RATINGS, 'Unrecognized classification')
        table[outcome][rating] += 1
    kept = table['kept']
    return {'components':sum(sum(c.values()) for c in table.values()), 'table':table,
            'kept_unsupported':kept['unsupported'], 'kept_partial':kept['partial'],
            'kept_uncertain':kept['uncertain'],
            'supported_semantic_withdrawals':table['semantic_withdrawal']['supported'],
            'supported_policy_withdrawals':table['boundary_policy_withdrawal']['supported']}


def report(run_dir, directory, sealed, output):
    run, wires, key = verify_deck(run_dir,directory)
    record = au.read_object(sealed)
    ratings = sealed_ratings(record,key)
    statuses, legacy = dispositions(run_dir,run,wires)
    assessed = {(v['call'],tuple(v['path'])):ratings[t] for t,v in key['links'].items()}
    require(assessed.keys()==statuses.keys(), 'Disposition coverage differs from blind deck')
    result = {'scope':'Component review only. No held-out outcome or independent identity verification.',
              'declared_origin':record['scores']['origin'],'reviewer_identity_verified':False,
              'scores_sha256':record['scores_sha256'], 'legacy_recorded_join_only':legacy,
              'responses':len(wires),'responses_without_components':sum(not components(w) for w in wires.values()),
              'overall':confusion((s,assessed[k]) for k,s in statuses.items()),
              'by_group':{g:confusion((s,assessed[k]) for k,s in statuses.items() if k[1][0]==g)
                          for g in KINDS}}
    vw.save(output,result)
    return result['overall']


def compare(directory, first, second, output):
    """Agreement only. Neither rater is designated truth."""
    key = au.read_object(Path(directory)/'private-link.json')
    a, b = (au.read_object(p) for p in (first,second))
    left, right = (sealed_ratings(s,key) for s in (a,b))
    require(a['scores']['reviewer_alias']!=b['scores']['reviewer_alias'], 'Rater aliases must differ')
    table = {r:Counter(dict.fromkeys(RATINGS,0)) for r in RATINGS}
    for token, rating in left.items():
        table[rating][right[token]] += 1
    observed = sum(table[k][k] for k in RATINGS) / len(left)
    row, col = Counter(left.values()), Counter(right.values())
    chance = sum(row[k]*col[k] for k in RATINGS)/len(left)**2
    result = {'components':len(left), 'matrix':table, 'agreement':observed,
              'cohen_kappa':(observed-chance)/(1-chance) if chance<1 else None,
              'origins':[s['scores']['origin'] for s in (a,b)],
              'identity_or_independence_verified':False,
              'disagreement_ids':[k for k in left if left[k]!=right[k]]}
    vw.save(output,result)
    return {k:result[k] for k in ('components','agreement','cohen_kappa')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action',required=True)
    for action in ('export','seal','report','compare'):
        command = sub.add_parser(action)
        command.add_argument('--deck', type=Path, required=True)
        if action!='compare':
            command.add_argument('--run-dir',type=Path,required=True)
        if action!='export':
            command.add_argument('--output',type=Path,required=True)
            command.add_argument('--scores' if action=='seal' else '--sealed',type=Path,required=True)
        if action=='compare':
            command.add_argument('--second',type=Path,required=True)
    args = parser.parse_args()
    try:
        if args.action=='export':
            result = export(args.run_dir,args.deck)
        elif args.action=='seal':
            result = seal(args.run_dir,args.deck,args.scores,args.output)
        elif args.action=='report':
            result = report(args.run_dir,args.deck,args.sealed,args.output)
        else:
            result = compare(args.deck,args.sealed,args.second,args.output)
        print(au.canonical(result))
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else 'Invalid private review data or destination')


if __name__=='__main__':
    main()
