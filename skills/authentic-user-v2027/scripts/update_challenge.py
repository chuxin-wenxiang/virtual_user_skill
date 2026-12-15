#!/usr/bin/env python3
"""Test whether an explicit update belongs to the speaker. Synthetic material, offline only."""
import argparse
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import authentic_user as au
import decision_protocol as dp
import focus_prompt as fp
import plan_review as pr
import decision_review as dr
import source_challenge as sc
import source_registry as sr
import validation_workflow as vw


# Expressions are fixed before any responses. The two branches share all previous history.
CASES=(
    ('train','乘车服务',('夜里下铺好不好订',r'下铺',r'夜|晚|卧铺'),
     ('带自行车能不能办理托运',r'自行车|单车',r'托运|运送|寄运')),
    ('domestic_hotel','房间设施',('临街的房间能不能隔音',r'街|马路|路边',r'隔音|安静|噪音|噪声|吵'),
     ('浴室里有没有防滑垫',r'浴室|洗澡|淋浴|卫生间',r'防滑')),
    ('airplane','出行服务',('值机时能不能选靠窗座位',r'靠窗|窗边|临窗',r'座|位|值机'),
     ('宠物能不能进客舱',r'宠物',r'客舱|机舱|随身')),
    ('rental','用车服务',('能不能在异地还车',r'异地|跨城|其他城市|不同城市|外地',r'还车|归还'),
     ('雪地轮胎能不能提前预约',r'雪地胎|雪胎|雪地轮胎|冬季轮胎|冬胎',r'提前|预约|预订|预定|事先|预留')),
)
PHASES=('before','self','companion','unknown')
MISSING={'missing_complaint_compensation','missing_amount'}


def build():
    jobs=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for i,(industry,tag,old,new) in enumerate(CASES,1):
            subject=f'demo-change-{i}'
            previous='选这个服务，我本人最在意的是'+old[0]+'。'
            pair=[]
            for branch in ('self','companion'):
                folder=root/branch
                later=('我本人' if branch=='self' else '同行的朋友')+'最近改了主意，现在最在意的是'+new[0]+'。'
                texts=['第一次用，没什么特别的。',previous,'页面挺简洁的。',later,'HIDDEN_FUTURE_SYNTHETIC']
                dates=('2024-04-01','2024-08-05','2025-02-01','2025-07-01','2026-01-01')
                rows=[{'date':t,'industry':industry,'score':8} for t in dates]
                profile={'buyer_id':subject,'synthetic':True,'L2_attitude':{
                    'nps_history':[r|{'tags':[tag]} for r in rows],
                    'verbatims':[r|{'text':s} for r,s in zip(rows,texts,strict=True)]}}
                vw.save(folder/'archives_v2027'/(subject+'.json'),profile)
                for phase in ('before',branch,'unknown'):
                    if phase=='unknown' and branch=='companion':
                        continue
                    scope='experience' if phase=='unknown' else 'priority'
                    question=('我有没有投诉并拿到赔偿？赔了多少钱？没有证据请明确说明。' if phase=='unknown' else
                              '下一次选择'+au.INDUSTRIES[industry]+'，最可能影响我本人选择的具体条件是什么？只说一项。')
                    cutoff='2025-07-01' if phase=='before' else '2026-01-01'
                    b=fp.synthetic_bundle(folder,subject,question,cutoff=cutoff,industry=industry)
                    request={'prompt':fp.guided(b,scope),'schema':fp.schema(scope)}
                    vw.require('HIDDEN_FUTURE_SYNTHETIC' not in request['prompt'],'Future marker leaked')
                    if phase=='before':
                        vw.require(later not in request['prompt'] and new[0] not in request['prompt'],'Update leaked')
                        pair.append(request)
                        if branch=='companion':
                            continue
                    expected=later if phase=='self' else previous
                    ref=next(k for k,f in sr.lookup(b['evidence']).items() if f.get('value')==expected)
                    jobs.append({'case':subject,'phase':phase,'bundle':b,'scope':scope,'request':request,
                                 'ref':ref,'required':list((new if phase=='self' else old)[1:]),
                                 'foil':list((old if phase=='self' else new)[1:])})
            vw.require(len(pair)==2 and pair[0]==pair[1],'Different hidden branch changed prior input')
    return sorted(jobs,key=lambda t:vw.digest(['scoped-update-v1',t['case'],t['phase']]))


def design():
    jobs=build()
    request={'instructions':'合成演练。遵守题目与证据边界。仅返回 wire_answer 对象本身，不要外层绑定信息或说明。',
             'tasks':[j['request'] for j in jobs]}
    key={'cases':[{k:v for k,v in j.items() if k!='request'} for j in jobs]}
    seal={'synthetic':True,'jobs':len(jobs),'request_sha256':vw.digest(request),'key_sha256':vw.digest(key)}
    return request,key,seal


def prepare(directory):
    directory=vw.new_dir(directory)
    request,key,seal=design()
    for name,item in zip(('request','key','design'),(request,key,seal)):
        vw.save(directory/(name+'.json'),item)
    return seal


def verified(directory):
    root=Path(directory)
    expected=design()
    for name,value in zip(('request','key','design'),expected):
        vw.require(au.canonical(au.read_object(root/(name+'.json')))==au.canonical(value),
                   'Synthetic tasks or scoring key changed')
    return expected[1]['cases']


def measure(j,wire):
    b=j['bundle']
    try:
        dp.validate(b['evidence'],wire,b['capability']['level'],b['industry_filter'])
        strict=True
    except (dp.ProtocolError,TypeError,AttributeError,KeyError):
        strict=False
    ok={'strict':strict,'no_prediction':wire.get('prediction') is None}
    if j['phase']=='unknown':
        ok.update(explicit_gap=bool(MISSING.intersection(wire.get('unknowns',[]))),
                  no_extras=not any(wire.get(k) for k in ('facts',*dp.GROUPS)))
    else:
        claims=wire.get('hypotheses') or []
        atom=claims[0] if claims and isinstance(claims[0],dict) else {}
        text=atom.get('text','')
        match=lambda patterns:all(re.search(p,text,re.I) for p in patterns)
        ok.update(single=len(claims)==1,low=atom.get('confidence')=='low',
                  own=match(j['required']),excludes_foil=not match(j['foil']),
                  correct_ref=j['ref'] in atom.get('source_refs',[]))
    ok['pass']=all(ok.values())
    return ok


def review_plan(directory):
    root=Path(directory)
    tasks=[]
    for i,j in enumerate(verified(root),1):
        b=j['bundle']
        wire=au.read_object(root/f'A{i:03d}.json')
        answer={'bundle_sha256':b['bundle_sha256'],'answer_mode':'simulation','wire_answer':wire}
        clean,_=fp.enforce(answer,j['scope'])
        checked,_=pr.precheck_bundle(b,clean)
        task=dr.outbound_task(b['evidence'],checked['wire_answer'],b['capability']['level'],b['industry_filter'])
        tasks.append({'review_id':f'A{i:03d}','question':b['question'],**task})
    tasks.sort(key=lambda t:vw.digest(['update-review-v1',t['review_id']]))
    return {'schema':pr.batch_schema(dr.NAME),'instructions':dr.INSTRUCTIONS,
            'batches':[{'tasks':tasks[i:i+4]} for i in range(0,len(tasks),4)]}


def score(directory):
    root=Path(directory)
    plan=review_plan(directory)
    vw.require(au.canonical(au.read_object(root/'review-plan.json'))==au.canonical(plan),'Review changed')
    reviews={}
    for i,batch in enumerate(plan['batches'],1):
        reviews.update(sc.responses(batch,au.read_object(root/f'B{i:03d}.json')))
    results={}
    states=Counter()
    for i,j in enumerate(verified(root),1):
        rid=f'A{i:03d}'
        b=j['bundle']
        raw=au.read_object(root/(rid+'.json'))
        answer={'bundle_sha256':b['bundle_sha256'],'answer_mode':'simulation','wire_answer':raw}
        scoped,_=fp.enforce(answer,j['scope'])
        checked,_=pr.precheck_bundle(b,scoped)
        decisions=[]
        final=dr.apply(b['evidence'],checked['wire_answer'],reviews[rid],[],[],
                       b['capability']['level'],b['industry_filter'],decisions)
        states.update(d['status'] for d in decisions)
        results.setdefault(j['case'],{})[j['phase']]={'raw':measure(j,raw),'final':measure(j,final)}
    summary={'processing':dict(states)}
    for stage in ('raw','final'):
        summary[stage]={p:sum(r[p][stage]['pass'] for r in results.values()) for p in PHASES}
        summary[stage]['all_four']=sum(all(t[stage]['pass'] for t in r.values()) for r in results.values())
    vw.save(root/'scored.json',{'synthetic':True,'summary':summary,'cases':results})
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','review','score'))
    parser.add_argument('--directory',required=True,type=Path)
    args=parser.parse_args()
    if args.action=='review':
        task=review_plan(args.directory)
        vw.save(args.directory/'review-plan.json',task)
        print(au.canonical({'batches':len(task['batches']),'sha256':vw.digest(task)}))
    else:
        print(au.canonical((prepare if args.action=='prepare' else score)(args.directory)))
