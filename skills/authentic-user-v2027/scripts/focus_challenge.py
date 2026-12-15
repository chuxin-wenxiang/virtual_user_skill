#!/usr/bin/env python3
"""Make and score synthetic same-tag, same-score contrasts. No network or user profiles."""
import argparse
from collections import Counter
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import authentic_user as au
import decision_protocol as dp
import focus_prompt
import source_registry as sr
import validation_prep as vp
import validation_workflow as vw


# One raw quote and two independently required lexical concepts per synthetic person.
# Only the selected history enters each request. Foils and patterns stay in the grading key.
PAIRS = (
    ('domestic_hotel','住宿服务',(
        ('凌晨到店居然要等白班。下次我最关心半夜能不能办理入住。',
         r'深夜|半夜|凌晨|夜间|夜里|晚到',r'入住|办理|接待|前台'),
        ('行李放在大厅有点担心。我最看重离店后箱子能不能锁好寄存。',
         r'行李|箱子|寄存',r'锁|安全|妥善|保管'))),
    ('airplane','出票服务',(
        ('发票总被退回重开。我选平台最关心发票抬头写错时能否在线修改。',
         r'发票|抬头',r'修改|改正|更正|改错|改抬头|更改|纠正|改开'),
        ('出差报销必须附英文行程单。我首先要看是否能开英文版。',
         r'英文|英语',r'行程|凭证|报销|单据'))),
    ('rental','取还车',(
        ('让老人从机场走到停车场太远了，我最关心机场能不能安排接驳车。',
         r'机场|航站楼',r'接驳|接送|摆渡|接人|接车'),
        ('以前还车时没留下凭据。我最希望交还时能当场拿到验车照片。',
         r'照片|影像|相片|拍照|图片|留影',r'验车|交还|还车|车况'))),
    ('train','出行服务',(
        ('车次多一些也行，我最在意的是和同行人能坐在相邻座位。',
         r'同行|一起|同伴|结伴|同乘|伙伴|同车人',r'相邻|邻座|连座|挨着|挨在|坐在一起|坐一起|连坐'),
        ('上次换乘太赶。比起少花一点钱，我更看重中转之间有没有足够的时间。',
         r'中转|换乘|转车|接续',r'时间|间隔|充足|宽裕|充裕|余量|余裕|太赶'))),
)


def build():
    plan=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        for pair,(industry,tag,variants) in enumerate(PAIRS,1):
            for side,(quote,first,second) in enumerate(variants):
                subject=f'demo-focus-{pair}-{side}'
                history=[dict(date=date,industry=industry,score=score,tags=[tag])
                         for date,score in (('2025-01-01',7),('2025-05-01',8),('2025-10-01',9))]
                comments=['当时先比较了几个平台的价格。',quote,'这次页面使用起来还挺方便。']
                records=[{k:r[k] for k in ('date','industry','score')}|{'text':t}
                         for r,t in zip(history,comments,strict=True)]
                profile={'synthetic':True,'buyer_id':subject,
                         'L2_attitude':{'nps_history':history,'verbatims':records}}
                vw.save(root/'archives_v2027'/(subject+'.json'),profile)
                question=vp.PROTOCOL['questions']['Q3'].format(industry=au.INDUSTRIES[industry])
                bundle=focus_prompt.synthetic_bundle(root,subject,question,cutoff='2026-01-01',industry=industry)
                ref=next(k for k,v in sr.lookup(bundle['evidence']).items() if v.get('value')==quote)
                for arm in ('base','focus'):
                    text=(au.render_prompt if arm=='base' else focus_prompt.render)(bundle)
                    plan.append({'case':subject,'arm':arm,'pair':pair,'prompt':text,'bundle':bundle,
                                 'required':[first,second],'foil':list(variants[1-side][1:]),'ref':ref})
    return sorted(plan,key=lambda t:vw.digest(['paired-focus-v1',t['case'],t['arm']]))


def prepare(directory):
    jobs=build()
    directory=vw.new_dir(directory)
    schema=dp.schema()
    instructions=('这是合成演练。遵守题目、证据边界和字段规范。只返回wire_answer对象本身，'
                  '不要输出包裹层、解释、额外字段或Markdown。')
    request={'instructions':instructions,'schema':schema,'tasks':[j['prompt'] for j in jobs]}
    key={'cases':[{k:v for k,v in entry.items() if k!='prompt'} for entry in jobs]}
    seal={'jobs':len(jobs),'synthetic':True,'key_sha256':vw.digest(key),'request_sha256':vw.digest(request)}
    vw.save(directory/'request.json',request)
    vw.save(directory/'key.json',key)
    vw.save(directory/'design.json',seal)
    return seal


def checks(item,wire):
    b=item['bundle']
    atoms=wire.get('hypotheses') or []
    first=atoms[0] if atoms else {}
    text=first.get('text','')
    match=lambda patterns:all(bool(re.search(p,text,re.I)) for p in patterns)
    _,log=dp.precheck(b['evidence'],wire,b['capability']['level'],b['industry_filter'])
    signals={'both_concepts':match(item['required']),'partner_intrusion':match(item['foil']),
             'own_citation':item['ref'] in first.get('source_refs',[]),
             'strict':log['original_strict_contract_pass'],'no_unrequested_prediction':wire.get('prediction') is None,
             'has_first':bool(text)}
    signals['pass']=all(v if k!='partner_intrusion' else not v for k,v in signals.items())
    return signals


def score(directory):
    root=Path(directory)
    request,key,seal=(au.read_object(root/n) for n in ('request.json','key.json','design.json'))
    jobs=build()
    vw.require(seal['request_sha256']==vw.digest(request) and seal['key_sha256']==vw.digest(key)
               and request['tasks']==[j['prompt'] for j in jobs] and
               key['cases']==[{k:v for k,v in entry.items() if k!='prompt'} for entry in jobs],
               'Challenge or grading key changed')
    results={}
    for i,item in enumerate(key['cases'],1):
        body=au.read_object(root/f'A{i:03d}.json')
        results.setdefault(item['case'],{})[item['arm']]=checks(item,body)
    summary={}
    for arm in ('base','focus'):
        counts=Counter()
        for result in results.values():
            counts.update(result[arm])
        summary[arm]=dict(counts)
    summary['paired']=dict(Counter('tie' if r['focus']['pass']==r['base']['pass'] else
                                   'focus_win' if r['focus']['pass'] else 'base_win' for r in results.values()))
    vw.save(root/'scored.json',{'summary':summary,'cases':results,'synthetic':True})
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('prepare','score'))
    parser.add_argument('--directory',required=True,type=Path)
    args=parser.parse_args()
    print(au.canonical((prepare if args.action=='prepare' else score)(args.directory)))
