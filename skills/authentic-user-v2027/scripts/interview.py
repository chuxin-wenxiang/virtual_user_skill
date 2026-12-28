#!/usr/bin/env python3
"""Local guided interview. The host supplies answer.json and review.json. No network."""
import argparse
import json
from pathlib import Path
import re

import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import focus_prompt as fp
import interview_brief as ib
import interview_context as ic
import interview_sources as sources
import plan_review as pr
import validation_workflow as vw


def equal(a,b):
    return au.canonical(a)==au.canonical(b)


def artifacts(root, files, verify=False):
    for name,content in files.items():
        path=root/name
        if verify:
            vw.require(path.is_file() and not path.is_symlink(),'Missing or linked interview file: '+name)
            if isinstance(content,str):
                vw.require(path.read_bytes()==content.encode('utf-8'),'Changed interview file: '+name)
            else:
                vw.require(equal(au.read_object(path),content),'Changed interview data: '+name)
        else:
            vw.require(not path.is_symlink() and not path.exists(),'Output already exists: '+name)
    if not verify:
        for name,content in files.items():
            if isinstance(content,str):
                au.write_new(root/name,content)
            else:
                vw.save(root/name,content)


def answer_mode(bundle):
    level=bundle['capability']['level']
    return {'individual_memory':'simulation','limited_attitude':'simulation','facts_only':'facts_summary',
            'insufficient':'insufficient_evidence'}[level]


def initial(bundle,scope):
    prompt=fp.guided(bundle,scope)
    template={'bundle_sha256':bundle['bundle_sha256'],'answer_mode':answer_mode(bundle),'wire_answer':dp.empty()}
    return {'evidence.json':bundle,'prompt.txt':prompt,'answer.template.json':template,
            'run.json':{'workflow':'scoped-v1','version':bundle['skill_version'],'scope':scope,'model_called_by_script':False,
                        'bundle_sha256':bundle['bundle_sha256'],'prompt_sha256':vw.text_digest(prompt),
                        'template_sha256':vw.digest(template),'schema_sha256':vw.digest(fp.guided_schema(bundle,scope))}}


def start(output_dir,bundle,scope):
    files=initial(bundle,scope)
    root=vw.new_dir(output_dir)
    artifacts(root,files)
    return {'status':'awaiting_host_answer','scope':scope,'level':bundle['capability']['level'],
            'read':'prompt.txt','supply':'answer.json'}


def candidate(bundle,scope,original):
    vw.require(isinstance(original,dict) and original.get('answer_mode')==answer_mode(bundle),
               'Use the answer_mode from this interview template')
    expected={'bundle_sha256','answer_mode','wire_answer'}
    # The bundled, hand-written example carries its synthetic provenance.
    vw.require(set(original)==expected or
               (set(original)==expected|{'synthetic','note'} and original['synthetic'] is True
                and isinstance(original['note'],str)),
               'Unexpected interview answer fields. Use the current answer template')
    scoped,withheld=fp.enforce(original,scope,bundle['capability']['level'])
    current=bundle['skill_version'] in fp.EVIDENCE_FIRST_VERSIONS
    checked,audit=pr.precheck_bundle(bundle,scoped,scope=scope if current else None)
    payload=checked['wire_answer']
    _,raw_check=dp.precheck(bundle['evidence'],original['wire_answer'],bundle['capability']['level'],
                            bundle.get('industry_filter'))
    audit.update(scope=scope,withheld_outside_question=withheld,original_answer_sha256=vw.digest(original),
                 raw_strict_v5=raw_check['original_strict_contract_pass'],
                 raw_scope_pass=not withheld,after_scope_sha256=vw.digest(scoped))
    # Keep the original and scoped hashes unambiguous in the audit journal.
    audit['after_scope_wire_sha256']=audit.pop('original_wire_sha256')
    audit['original_wire_sha256']=vw.digest(original['wire_answer'])
    details=bundle['skill_version'] in au.DETAIL_VERSIONS
    task=dr.outbound_task(bundle['evidence'],payload,bundle['capability']['level'],bundle.get('industry_filter'),
                          payout=scope=='complaint',personal=dp.version_policy(bundle['skill_version'])==dp.POLICY,
                          details=details)
    task['question']=bundle['question']
    policy=dr.instructions(dp.version_policy(bundle['skill_version']),details=details and 'detail_check_for' in task)
    if bundle['skill_version'] in fp.CITATION_VERSIONS:
        policy+=('\n报告会按分句标注 source_refs。只列该分句实际用到的字段，别逐句照抄候选清单。'
                 '日期可单列在时间分句，不能单独支持经历或偏好。'
                 '声称本人仍会推荐或继续给出某类评分时，在说到延续的分句本身引用匹配的同业评分。'
                 '不确定是谁的经历、谁的要求或适用时间时，按本分句的实际问题标出，不替候选改写。')
    if bundle['skill_version'] in au.REPORT_CONTEXT_VERSIONS and scope != 'complaint':
        policy += '\n' + ic.REVIEW
    if bundle['skill_version'] in au.UPDATE_VERSIONS and scope in ('priority','attitude'):
        from experience_update import REVIEW
        policy += '\n' + REVIEW
        if bundle['skill_version'] in au.MEMORY_VERSIONS:
            import personal_memory as memory
            policy += '\n' + memory.REVIEW
            if bundle['skill_version'] in au.TIME_SOURCE_VERSIONS:
                policy += '\n' + memory.PERIOD_REVIEW
    prompt=(policy+'\n审核结构\n'+json.dumps(dr.bound_schema(task) if current else dr.schema(),ensure_ascii=False)
            +'\n审核任务\n'+json.dumps(task,ensure_ascii=False))
    if current:
        audit.update(generation_policy=dp.version_policy(bundle['skill_version']), review_binding=dr.BOUND_SCHEMA,
                     raw_task_pass=not withheld and audit['precheck']['original_task_pass'])
    audit['review_prompt_sha256']=vw.text_digest(prompt)
    return {'answer.checked.json':checked,'precheck.json':audit,'review-prompt.txt':prompt}


def delivered(bundle,scope,original,checked,review):
    wire, trace = sources.assess(bundle,checked['wire_answer'],review,scope=scope)
    bound={'bundle_sha256':bundle['bundle_sha256'],'answer_mode':original['answer_mode'],'wire_answer':wire}
    final=au.render_bound_answer(bundle,bound)
    vw.require(au.check_answer(bundle,final)['ok'],'Final mechanical checks failed')
    body,counts=ib.brief(bundle,original,review,final,scope=scope,include_attitude=scope=='attitude')
    audit={'scope':scope,'bundle_sha256':bundle['bundle_sha256'],'original_answer_sha256':vw.digest(original),
           'review_sha256':vw.digest(review),'checked_answer_sha256':vw.digest(checked),
           'final_answer_sha256':vw.digest(final),'brief_sha256':vw.text_digest(body),
           **trace}
    vw.require(counts==trace['review_decision_counts'],'Review counts differ between audit and brief')
    return {'answer.final.json':final,'review-audit.json':audit,'interview.md':body}


def step(output_dir,action):
    root=Path(output_dir).expanduser().resolve()
    vw.require(action in ('review','finish','verify'),'Unknown interview stage')
    def read(name):
        path=root/name
        vw.require(not path.is_symlink(),'No linked inputs: '+name)
        return au.read_object(path)
    bundle=read('evidence.json')
    scope=read('run.json')['scope']
    artifacts(root,initial(bundle,scope),verify=True)
    original=read('answer.json')
    files=candidate(bundle,scope,original)
    artifacts(root,files,verify=action!='review')
    if action=='review':
        return {'status':'awaiting_host_review','read':'review-prompt.txt','supply':'review.json',
                'withheld':files['precheck.json']['withheld_outside_question'],
                'raw_strict_v5':files['precheck.json']['raw_strict_v5']}
    output=delivered(bundle,scope,original,files['answer.checked.json'],read('review.json'))
    artifacts(root,output,verify=action=='verify')
    counts=output['review-audit.json']['review_decision_counts']
    return {'status':'pending' if counts['review_pending'] else 'verified' if action=='verify' else 'rendered',
            'scope':scope,'read':'interview.md','counts':counts,'semantic_accuracy_certified':False}


def default_scope(question):
    """Conservative shortcut for explicit payout questions, never inspecting profile data."""
    if re.search(r'赔付|赔偿|获赔|投诉.{0,24}(?:赔|补偿)|(?:赔|补偿)(?:了我|给我|了)?多少',question):
        return 'complaint'
    return 'experience'


def main(argv=None):
    args=argparse.ArgumentParser(description=__doc__)
    commands=args.add_subparsers(dest='action',required=True)
    for name in ('start','review','finish','verify','demo'):
        p=commands.add_parser(name)
        p.add_argument('--dir',required=True,type=Path)
        if name=='start':
            p.add_argument('--profiles-dir')
            p.add_argument('--buyer-id',required=True)
            p.add_argument('--question',required=True)
            p.add_argument('--industry',choices=sorted(au.INDUSTRIES))
            p.add_argument('--cutoff')
            p.add_argument('--scope',choices=fp.SCOPES,
                           help='Use complaint for actual complaint payouts. Omitted scope recognizes common Chinese payout phrases, otherwise experience.')
    cmd=args.parse_args(argv)
    try:
        if cmd.action=='demo':
            examples=Path(__file__).resolve().parents[1]/'examples'
            bundle=au.prepare(examples/'profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                              cutoff='2026-01-01',industry='domestic_hotel')
            start(cmd.dir,bundle,'priority')
            directory=cmd.dir.expanduser().resolve()
            vw.save(directory/'answer.json',au.read_object(examples/'answer-decision-demo.json'))
            step(directory,'review')
            vw.save(directory/'review.json',au.read_object(examples/'review-decision-demo.txt'))
            step(directory,'finish')
            result=step(directory,'verify')
            vw.require((directory/'interview.md').read_bytes()==(examples/'interview-demo.md').read_bytes(),
                       'Synthetic example output differs')
            result.update(synthetic=True,model_called_by_script=False)
        elif cmd.action=='start':
            import record_selection as rs
            scope = cmd.scope or default_scope(cmd.question)
            policy = rs.PAIRED if scope in ('priority', 'attitude') else rs.NAME
            bundle=au.prepare(au.resolve_root(cmd.profiles_dir),cmd.buyer_id,cmd.question,
                              cutoff=cmd.cutoff,industry=cmd.industry,selection_policy=policy)
            result=start(cmd.dir,bundle,scope)
        else:
            result=step(cmd.dir,cmd.action)
        print(json.dumps(result,ensure_ascii=False))
        return 2 if result['status']=='pending' else 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,dp.ProtocolError) as exc:
        args.error(str(exc) if isinstance(exc,(au.InputError,dp.ProtocolError)) else 'Check inputs and output directory')


if __name__=='__main__':
    raise SystemExit(main())
