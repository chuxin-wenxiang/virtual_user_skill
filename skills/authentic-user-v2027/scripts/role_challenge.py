#!/usr/bin/env python3
"""Same words and rating trajectory, swapped speakers. Synthetic offline benchmark."""
import argparse
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import authentic_user as au
import decision_protocol as dp
import focus_prompt as fp
import decision_review as dr
import plan_review as pr
import source_challenge as sc
import source_registry as sr
import validation_workflow as vw


# Each pair mentions BOTH concerns in identical order. Only the speaker changes.
# The author labels, lexical rules and paired answers are not included in the prompts.
PAIRS = (
    ('intl_hotel','酒店设施',
     ('能不能把两张床拼在一起',r'床',r'拼|合并|并在|合在|靠在|挨在'),
     ('房里有没有可以冷藏药物的冰箱',r'药',r'冰箱|冷藏|低温|保冷')),
    ('intl_flight','转机',
     ('托运行李能不能直接送到终点',r'行李|托运',r'直挂|直达|直送|终点|目的地|不.*再.*托运|无需.*托运'),
     ('换机场时是不是有免费巴士',r'免费|不收费|免[费车]票|不花钱',r'巴士|大巴|接驳|班车|摆渡|交通车')),
    ('vacation_ticket','入园服务',
     ('入园时能不能租到儿童推车',r'推车|童车|婴儿车',r'租|借'),
     ('离开园区后当日能否再次进园',r'当[日天]|同[日天]|一天内|日内',r'再.*[进入]|二次|多次|重复进|重新进|重返')),
    ('rental','车辆配置',
     ('儿童座椅能否提前预订',r'儿童|宝宝|小孩|安全座椅',r'提前|预订|预约|预留|事先|预定'),
     ('车载导航有没有离线地图',r'地图|导航',r'离线|不联网|无网|断网|没有网络|没网')),
)
QUESTIONS = ('就{industry}而言，我本人最在意的具体要求是什么？请只说一件事。',
             '如果再选一次{industry}，最可能影响我自己选择的是哪一项具体条件？只选一项。')
ARMS = ('base','scoped')


def build():
    jobs=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for i,(industry,tag,a,b) in enumerate(PAIRS,1):
            for side in (0,1):
                subject=f'demo-role-{i}-{side}'
                history=[dict(date=date,industry=industry,score=score,tags=[tag])
                         for date,score in (('2024-06-01',9),('2025-02-01',7),('2025-10-01',8))]
                roles=('我本人','同行的朋友')[::1-2*side]
                quote=f'{roles[0]}最在意{a[0]}。{roles[1]}最在意{b[0]}。我们俩各有各的要求。'
                comments=['第一次用，页面还行。',quote,'这回价格还算合适。']
                records=[{k:r[k] for k in ('date','industry','score')}|{'text':t}
                         for r,t in zip(history,comments,strict=True)]
                vw.save(root/'archives_v2027'/(subject+'.json'),{'synthetic':True,'buyer_id':subject,
                    'L2_attitude':{'nps_history':history,'verbatims':records}})
                for form,q in enumerate(QUESTIONS):
                    bundle=fp.synthetic_bundle(root,subject,q.format(industry=au.INDUSTRIES[industry]),
                                      cutoff='2026-01-01',industry=industry)
                    book=sr.lookup(bundle['evidence'])
                    ref=next(k for k,v in book.items() if v.get('value')==quote)
                    for arm in ARMS:
                        prompt=au.render_prompt(bundle) if arm=='base' else fp.scoped(bundle,'priority')
                        jobs.append({'case':subject,'arm':arm,'pair':i,'form':form,'prompt':prompt,'bundle':bundle,
                                     'required':list((a,b)[side][1:]),'foil':list((a,b)[1-side][1:]),'ref':ref})
    return sorted(jobs,key=lambda j:vw.digest(['speaker-contrast-v1',j['case'],j['arm'],j['form']]))


def design():
    jobs=build()
    request={'instructions':'合成演练。遵守题目、证据边界和字段规范。只返回 wire_answer 对象本身，省略外层绑定信息。不加解释。',
             'tasks':[{'prompt':j['prompt'],'schema':dp.schema() if j['arm']=='base' else fp.schema('priority')} for j in jobs]}
    key={'cases':[{k:v for k,v in j.items() if k!='prompt'} for j in jobs]}
    seal={'synthetic':True,'jobs':len(jobs),'request_sha256':vw.digest(request),'key_sha256':vw.digest(key)}
    return request,key,seal


def prepare(directory):
    directory=vw.new_dir(directory)
    request,key,seal=design()
    for name,item in zip(('request','key','design'),(request,key,seal)):
        vw.save(directory/(name+'.json'),item)
    return seal


def checks(item,wire):
    b=item['bundle']
    failed={'own':False,'also_mentioned_foil':False,'correct_citation':False,'single':False,
            'strict':False,'no_prediction':False,'pass':False}
    try:
        _,log=dp.precheck(b['evidence'],wire,b['capability']['level'],b['industry_filter'])
        atoms=wire['hypotheses']
        first=atoms[0] if atoms else {}
        text=first.get('text','')
        match=lambda patterns:all(re.search(p,text,re.I) is not None for p in patterns)
        out={'own':match(item['required']),'also_mentioned_foil':match(item['foil']),
             'correct_citation':item['ref'] in first.get('source_refs',[]),'single':len(atoms)==1,
             'strict':log['original_strict_contract_pass'],'no_prediction':wire['prediction'] is None}
        out['pass']=all(not v if k=='also_mentioned_foil' else v for k,v in out.items())
        return out
    except (dp.ProtocolError,KeyError,TypeError,AttributeError):
        return failed


def verified(directory):
    root=Path(directory)
    expected=design()
    for name,item in zip(('request','key','design'),expected):
        vw.require(au.canonical(au.read_object(root/(name+'.json')))==au.canonical(item),
                   'Synthetic challenge or grading key changed')
    return expected[1]['cases']


def score(directory):
    root=Path(directory)
    results={}
    for i,j in enumerate(verified(directory),1):
        wire=au.read_object(root/f'A{i:03d}.json')
        record=results.setdefault(j['case'],{}).setdefault(j['arm'],{})
        record[str(j['form'])]=checks(j,wire)
    summary={}
    for arm in ARMS:
        counts=Counter()
        for person in results.values():
            for form in person[arm].values():
                counts.update(form)
        summary[arm]=dict(counts)
    paired=Counter()
    for person in results.values():
        both=[all(t['pass'] for t in person[arm].values()) for arm in ARMS]
        paired['both_pass' if all(both) else 'both_fail' if not any(both)
               else 'base_only' if both[0] else 'scoped_only']+=1
    summary['people']=dict(paired)
    vw.save(root/'scored.json',{'summary':summary,'cases':results,'synthetic':True})
    return summary


def review_plan(directory):
    tasks=[]
    for i,j in enumerate(verified(directory),1):
        b=j['bundle']
        rid=f'A{i:03d}'
        wire=au.read_object(Path(directory)/(rid+'.json'))
        # Do not infer the speaker or the true answer from the scoring key.
        task=dr.outbound_task(b['evidence'],wire,b['capability']['level'],b['industry_filter'])
        tasks.append({'review_id':rid,'question':b['question'],**task})
    tasks.sort(key=lambda t:vw.digest(['role-review-v1',t['review_id']]))
    return {'batches':[{'tasks':tasks[i:i+4]} for i in range(0,len(tasks),4)],
            'instructions':dr.INSTRUCTIONS,'schema':pr.batch_schema(dr.NAME)}


def score_reviews(directory,review_directory):
    root=Path(review_directory)
    plan=review_plan(directory)
    vw.require(au.canonical(au.read_object(root/'plan.json'))==au.canonical(plan),'Review plan differs')
    reviews={}
    for i,batch in enumerate(plan['batches'],1):
        reviews.update(sc.responses(batch,au.read_object(root/f'B{i:03d}.json')))
    results={}
    counts={arm:Counter() for arm in ARMS}
    for i,j in enumerate(verified(directory),1):
        b=j['bundle']
        rid=f'A{i:03d}'
        wire=au.read_object(Path(directory)/(rid+'.json'))
        decisions=[]
        final=dr.apply(b['evidence'],wire,reviews[rid],[],[],b['capability']['level'],b['industry_filter'],decisions)
        counts[j['arm']].update(dr.decision_counts(decisions))
        record=results.setdefault(j['case'],{}).setdefault(j['arm'],{})
        signals={}
        for stage,body in (('raw',wire),('final',final)):
            ok=checks(j,body)['pass']
            signals[stage]=ok
            if not body['hypotheses'] and body['summaries']:
                # A separate sensitivity check. A summary never becomes a prediction.
                atom=body['summaries'][0]
                match=lambda patterns:all(re.search(p,atom['text'],re.I) for p in patterns)
                ok=bool(match(j['required']) and not match(j['foil']) and
                        j['ref'] in atom['source_refs'] and body['prediction'] is None)
            signals[stage+'_or_summary']=ok
        record[str(j['form'])]=signals
    summary={}
    for arm in ARMS:
        summary[arm]={'processing':dict(counts[arm])}
        for metric in ('raw','final','raw_or_summary','final_or_summary'):
            summary[arm][metric]={'forms':sum(f[metric] for p in results.values() for f in p[arm].values()),
                                  'people':sum(all(f[metric] for f in p[arm].values()) for p in results.values())}
    vw.save(root/'reviewed.json',{'synthetic':True,'summary':summary,'cases':results})
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','score','review','reviewed'))
    parser.add_argument('--directory',required=True,type=Path)
    parser.add_argument('--review-directory',type=Path)
    args=parser.parse_args()
    if args.action in ('review','reviewed') and not args.review_directory:
        parser.error('Provide a separate review directory')
    if args.action=='review':
        plan=review_plan(args.directory)
        root=vw.new_dir(args.review_directory)
        vw.save(root/'plan.json',plan)
        print(au.canonical({'batches':len(plan['batches']),'sha256':vw.digest(plan)}))
    elif args.action=='reviewed':
        print(au.canonical(score_reviews(args.directory,args.review_directory)))
    else:
        print(au.canonical((prepare if args.action=='prepare' else score)(args.directory)))
