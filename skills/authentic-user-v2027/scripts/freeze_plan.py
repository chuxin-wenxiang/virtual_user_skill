#!/usr/bin/env python3
"""Prepare and freeze a local v5 plan without contacting a model or recording consent."""
import argparse
import hashlib
import json
from pathlib import Path
import authentic_user as au
import decision_protocol as dp
import decision_review as dr
import plan_review as pr
import validation_workflow as vw


def source_hashes(root):
    return {name:hashlib.sha256((root/name).read_bytes()).hexdigest()
            for name in sorted(vw.DECISION_EXECUTION_SOURCES)}


def configuration(catalog, model, reviewer):
    entries=catalog.get('models')
    vw.require(isinstance(entries,list),'Expected models output of chatgpt_plan.py')
    slugs={m.get('slug') for m in entries if isinstance(m,dict)}
    vw.require(model in slugs and reviewer in slugs,'Both aliases must be present in the supplied model list')
    return preset(model,reviewer)


def preset(model,reviewer):
    config={'provider':'openai-chatgpt-plan','model':model,
            'revision':f'provider-alias:{model} (immutable snapshot not exposed)',
            'parameters':{'temperature':None,'top_p':None,'max_output_tokens':None},
            'seed_policy':'unsupported','repeat_seeds':None,'input_token_limit':16000,'synthetic':False,
            'transport':{
                'route':'https://api.openai.com/v1/responses','store':False,'stream':True,
                'billing_policy':'subscription_only_no_paid_fallback','reasoning_effort':'low',
                'revision_policy':'provider_alias_exploratory','max_input_characters':40000,
                'max_output_characters':20000,'reported_output_token_guard':6000,
                'execution_order':'paired_interleaved_v1','concurrency':1,'automatic_retries':0,
                'adapter_instructions':dp.ADAPTER,'generation_policy':dp.POLICY,'review_binding':dr.BOUND_SCHEMA,
                'response_protocol':dp.NAME,'source_review_protocol':dr.NAME,
                'source_review_model':reviewer,'source_review_timeout_seconds':300,
                'output_schema_sha256':vw.digest(dp.schema()),
                'execution_sources_sha256':source_hashes(Path(__file__).resolve().parent)}}
    return vw.model_config(config)


def inspect_inputs(inputs,judges):
    """Only aggregate checks leave the audit. Model inputs never include the judges."""
    audit=vw.audit(inputs,judges)
    _,manifest,protocol,calls,prompts=vw.audit_inputs(inputs)
    vw.require(protocol.get('response_protocol')==dp.NAME and manifest['skill_version']==au.VERSION
               and protocol.get('comparison_kind')=='memory_vs_computed_baselines',
               'Build current single-memory decision-v5 inputs first')
    requests=vw.request_index(prompts)
    longest=max(r['characters'] for r in requests.values())
    vw.require(longest<=40000,'A prompt exceeds the plan input character guard')
    return {'users':audit['users'],'prompts':audit['prompts'],'generation_positions':len(calls),
            'review_batch_limit':(len(calls)+3)//4,'longest_prompt_chars':longest,
            'generation_policy':dp.POLICY,'review_binding':dr.BOUND_SCHEMA,'generation_index_sha256':vw.digest(requests),
            'computed_baseline_sent':False,
            'time_boundary_violations':audit['time_boundary_violations'],'manifest_sha256':vw.digest(manifest)}


def separate(inputs,judges,output):
    root=Path(output).expanduser().resolve()
    for d in (Path(inputs).expanduser().resolve(),Path(judges).expanduser().resolve(),Path(__file__).resolve().parent):
        vw.require(not root.is_relative_to(d) and not d.is_relative_to(root),'Use a separate output directory')
    return root


def prepare(inputs,judges,catalog,model,reviewer,output):
    output=separate(inputs,judges,output)
    meta=inspect_inputs(inputs,judges)
    config=configuration(au.read_object(catalog),model,reviewer)
    vw.templates(inputs,output)
    vw.save(output/'model-config.json',config)
    return {**meta,'model_calls':0,'consent_recorded':False,'review_required':True,
            'files':['model-config.json','visible-review.template.json'],
            'generic_template_for_other_providers':'model-config.template.json'}


def freeze(inputs,judges,config,review,output):
    source=Path(__file__).resolve().parent
    meta=inspect_inputs(inputs,judges)
    model=au.read_object(config)
    transport=model['transport']
    reference=preset(model['model'],transport['source_review_model'])
    vw.require(au.canonical(reference)==au.canonical(model),'Expected the unmodified v5 plan preset')
    root=separate(inputs,judges,output)
    # No new credentials, transmissions, authorizations or human scores are created here.
    root=vw.new_dir(root)
    try:
        result=vw.freeze(inputs,config,review,root/'run')
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        # Invalid reviews fail before writing a run. Release only our empty directory
        # so the same command works after completing the review. Preserve partial runs.
        try:
            root.rmdir()
        except OSError:
            pass
        raise
    dest=vw.new_dir(root/'frozen-sources')
    for name in sorted(transport['execution_sources_sha256']):
        au.write_new(dest/name,(source/name).read_bytes().decode('utf-8'))
    vw.require(source_hashes(dest)==transport['execution_sources_sha256'],'Frozen source copy differs')
    _,run,_,_=vw.load_run(root/'run')
    vw.require(run['model_config_sha256']==vw.digest(model) and
               run['inputs_manifest_sha256']==meta['manifest_sha256'],'Unexpected input change during freeze')
    status={**meta,'skill_version':au.VERSION,'run_sha256':result['run_sha256'],
            'source_count':len(source_hashes(dest)),'review_schema_sha256':vw.digest(pr.batch_schema(dr.NAME)),
            'review_instructions_sha256':vw.text_digest(pr.review_instructions(run)),
            'model_calls':0,'consent_recorded':False,'usage_or_billing_verified':False}
    vw.save(root/'preflight.json',status)
    return status


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    for action in ('prepare','freeze'):
        cmd=sub.add_parser(action)
        for key in ('input-dir','judge-dir','output-dir'):
            cmd.add_argument('--'+key,required=True,type=Path)
        if action=='prepare':
            cmd.add_argument('--catalog',type=Path,required=True)
            cmd.add_argument('--model',required=True)
            cmd.add_argument('--review-model',required=True)
        else:
            cmd.add_argument('--config',type=Path,required=True)
            cmd.add_argument('--review',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.action=='prepare':
            result=prepare(args.input_dir,args.judge_dir,args.catalog,args.model,args.review_model,args.output_dir)
        else:
            result=freeze(args.input_dir,args.judge_dir,args.config,args.review,args.output_dir)
        print(json.dumps(result,ensure_ascii=False))
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        parser.error(str(exc) if isinstance(exc,au.InputError) else 'Check local inputs, reviewed cases and output paths')
