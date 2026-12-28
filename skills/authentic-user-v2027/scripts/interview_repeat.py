#!/usr/bin/env python3
"""Compare two locally verified guided interviews without generating, voting or regrading."""
import argparse
import copy
import json
from pathlib import Path
import re

import authentic_user as au
import decision_protocol as dp
import focus_prompt as fp
import interview as it
import interview_context as ic
from interview_brief import plain, comparison_note, change_notes
import source_registry as sr
from validation_workflow import digest, new_dir, require, save, text_digest

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {'priority':'hypotheses','experience':'summaries','attitude':'prediction','complaint':'summaries'}
NAMES = {'priority':'首条关注点','experience':'首条历史概括','attitude':'推荐类别估计','complaint':'投诉处理自述'}
RELATIONS = {
    'unavailable':'至少一轮没有可比判断',
    'neither':'两轮都没有引用原话',
    'one':'只有一轮引用了原话',
    'same':'两轮引用了相同的原话记录',
    'overlap':'两轮引用的原话部分相同',
    'disjoint':'两轮引用的原话没有交集',
}
STATES = {'kept':'已保留', 'absent':'未给出', 'scope':'超出本题或资料范围',
          'lead_only':'仅作核实线索',
          'precheck':'预检隔离','semantic_withdrawal':'语义撤回',
          'boundary_policy_withdrawal':'边界规则撤下','review_pending':'待复核'}


def directory(path):
    root = Path(path).expanduser()
    require(root.is_dir() and not root.is_symlink(), 'Expected a local interview directory')
    return root.resolve()


def separate(path, others):
    root = Path(path).expanduser()
    require(not root.is_symlink(), 'Do not use linked output directories')
    root = root.resolve()
    require(all(not root.is_relative_to(p) and not p.is_relative_to(root) for p in others),
            'Keep interviews and comparison in separate directories')
    return root


def verified(root):
    """Verify every stage. Bind the comparison to original and rendered artifacts."""
    state = it.step(root,'verify')
    data = {n:au.read_object(root/(n+'.json')) for n in
            ('run','evidence','answer','precheck','review-audit','answer.final')}
    bundle = data['evidence']
    require(bundle['skill_version'] in fp.CITATION_VERSIONS and
            re.fullmatch(r'user-[a-f0-9]{12}',str(bundle.get('subject_alias',''))) and
            'reviewed_sources' in data['review-audit'],
            'Expected an alpha.18 or later guided interview with clause citations')
    data['status'] = state['status']
    return data


def prepare(first, output):
    source = directory(first)
    target = separate(output,[source])
    first = verified(source)
    # Never copy the old prompt response, audit, report, or previous simulation into the new task.
    return dict(it.start(target,first['evidence'],first['run']['scope']),model_calls=0)


def original_status(group, original, pre, audit):
    if not original[group]:
        return 'absent'
    expected = [group] if group=='prediction' else [group,0]
    if ('prediction' if group=='prediction' else group+'[0]') in pre['withheld_outside_question']:
        return 'scope'
    check = pre['precheck']
    if any(x['component_path']==expected for x in check['component_errors']):
        return 'precheck'
    index = check['kept_component_paths'].index(expected)
    row = audit['component_decisions'][index]
    require(row['atom_index']==index, 'Original candidate mapping changed')
    return row['status']


def extract(run):
    """Use only delivered text, independently selected facts and actual reviewer citations."""
    bundle, pre, audit = run['evidence'],run['precheck'],run['review-audit']
    original, final = run['answer']['wire_answer'],run['answer.final']['wire_answer']
    scope = run['run']['scope']
    group = GROUPS[scope]
    first = original_status(group,original,pre,audit)
    book = sr.lookup(bundle['evidence'])
    facts = sorted(final['facts'])
    comparison = None
    if final[group]:
        atoms = dp.units(bundle['evidence'],final,bundle['capability']['level'],bundle['industry_filter'])
        atom = next(a for a in atoms if a['path'][0]==group)
        link = next(l for l in audit['reviewed_sources'] if l['delivered_path']==atom['path'])
        initial = pre['precheck']['kept_component_paths'][link['atom_index']]
        require(initial[0]==group,'Incorrect original group')
        position = 1 if group=='prediction' else initial[1]+1
        require((position==1)==(first=='kept'),'First candidate status differs from delivery')
        cited = sorted(link['reviewed_refs'])
        comparison = {'original_position':position, 'text':atom['text'], 'reviewed_refs':cited,
                      'quote_refs':[ref for ref in cited if book[ref]['field']=='text'],
                      'direction':final[group]['direction'] if group=='prediction' else None}
        if link.get('support')=='lead_only':
            comparison=None
            if position==1:
                first='lead_only'
    else:
        require(first!='kept', 'Original retained candidate missing')
    extra={}
    if comparison and 'interview_context' in audit:
        context=audit['interview_context']
        check=next(c for c in context['components'] if c['path']==atom['path'])
        extra['reference_warnings']=ic.warnings(check)
        if scope=='attitude':
            extra['time_notes']=ic.time_notes(context)
    if scope=='complaint' and comparison:
        extra['payout']=audit['reviewed_payout']
    if 'raw_task_pass' in pre:
        extra['original_task_pass']=pre['raw_task_pass']
    if scope=='attitude' and 'forecast_basis' in audit:
        extra['forecast_basis']=audit['forecast_basis']
        if 'attitude_sources' in audit:
            extra['attitude_sources']=audit['attitude_sources']
    return {**extra,'first_status':first,'delivered':comparison, 'review_pending':run['status']=='pending',
            'original_structure_pass':pre['raw_strict_v5'],'original_scope_pass':pre['raw_scope_pass'],
            'fact_refs':facts, 'unknowns':sorted(v for v in final['unknowns']
                                                if scope=='attitude' or v!='no_supported_estimate'),
            'original_sha256':audit['original_answer_sha256'], 'review_sha256':audit['review_sha256'],
            'audit_sha256':digest(audit),'brief_sha256':audit['brief_sha256']}


def relation(a,b):
    if a is None or b is None:
        return 'unavailable'
    x,y = set(a['quote_refs']),set(b['quote_refs'])
    if not x or not y:
        return 'one' if x or y else 'neither'
    return 'same' if x==y else 'overlap' if x & y else 'disjoint'


def clause_details(run):
    """Map the first delivered hypothesis to literal evidence in its own clause only."""
    from experience_update import fragments
    import clause_review
    bundle = run['evidence']
    evidence = bundle['evidence']
    book = sr.lookup(evidence)
    banned = fragments(bundle['question'])
    for row in evidence:
        for tag in row.get('tags', []):
            banned.update(fragments(tag))
    first = run['answer.final']['wire_answer']['hypotheses'][0]
    link = next(x for x in run['review-audit']['reviewed_sources'] if x['delivered_path']==['hypotheses',0])
    parts = clause_review.clauses(first['text'])
    hits = set()
    available = set()
    for text, clause in zip(parts,link['clauses'],strict=True):
        if clause['role'] != 'topic_hypothesis':
            continue
        used = fragments(text)-banned
        for ref in clause['source_refs']:
            if book[ref].get('field') != 'text':
                continue
            available.add(ref)
            hits.update((ref,gram) for gram in fragments(book[ref]['value']) & used)
    return available, hits


def detail_check(left, right):
    a, x = clause_details(left)
    b, y = clause_details(right)
    common = a & b
    if not a or not b:
        state = 'insufficient'
    elif x & y:
        state = 'same_cited_fragment'
    elif not common:
        state = 'different_sources'
    elif x and y:
        state = 'separate_hits'
    else:
        state = 'no_bilateral_hit'
    return dict(state=state, shared_refs=sorted(common), matched_refs=sorted({ref for ref,_ in x & y}),
                both_have_hits=bool(x and y), semantic_consistency_certified=False)


DETAILS = {
    'insufficient': '至少一轮的推断分句缺少原话，无法对照具体措辞。',
    'same_cited_fragment': '两轮在同一条原话上保留了相同的连续三字。仍需确认说话人、否定和适用场景。',
    'different_sources': '两轮推断分句没有共同引用的原话。请先比较各自的选材。',
    'separate_hits': '两轮都保留了原文字词，未在同一条引文上保留相同片段。请核对是不是换了考虑条件。',
    'no_bilateral_hit': '有共同引用，但至少一轮没有匹配到原文片段。请回看意译和例外。',
}


def compare(left, right):
    """Equality is descriptive only. Identical files never establish replication."""
    require(it.equal(left['evidence'],right['evidence']) and it.equal(left['run'],right['run']),
            'Use the very same subject, question, cutoff, scope, version and evidence package')
    a,b = extract(left),extract(right)
    x,y = a['delivered'],b['delivered']
    both = x is not None and y is not None
    first = both and x['original_position']==y['original_position']==1
    scope = left['run']['scope']
    quotes = relation(x,y)
    direction = ('unavailable' if not both else 'same' if x['direction']==y['direction'] else 'different')
    extra={}
    if (scope=='priority' and left['run']['version'] in au.TIME_SOURCE_VERSIONS and first
            and not (a['review_pending'] or b['review_pending'])):
        extra['detail_check'] = detail_check(left, right)
    if scope=='complaint':
        extra['same_payout_excerpt']=a['payout']['excerpt']==b['payout']['excerpt'] if both else None
        extra['same_payout_state']=a['payout']['state']==b['payout']['state'] if both else None
    return {**extra,'protocol':'guided-repeat-v1','scope':scope,'bundle_sha256':left['run']['bundle_sha256'],
            'input_skill_version':left['run']['version'],'rounds':[a,b],
            'same_original_wire':it.equal(left['answer']['wire_answer'],right['answer']['wire_answer']),
            'same_review':a['review_sha256']==b['review_sha256'],
            'initial_candidates_both_retained':first,'pending':a['review_pending'] or b['review_pending'],
            'delivered_quote_relation':quotes,
            'same_delivered_wording':x['text']==y['text'] if both else None,
            'same_reviewed_fields':x['reviewed_refs']==y['reviewed_refs'] if both else None,
            'attitude_direction':direction if scope=='attitude' else None,
            'same_fact_selection':a['fact_refs']==b['fact_refs'],
            'same_unknown_codes':a['unknowns']==b['unknowns'],
            'model_calls':0,'independent_runs_verified':False,'semantic_consistency_certified':False}


def guidance(report):
    if report['same_original_wire'] and report['same_review']:
        return '两份原回答及审核内容完全相同。可能是文件副本，不能作为两次独立生成的证据。'
    if report['same_original_wire']:
        return '两轮原回答内容相同，审核记录不同。先核对是否复用了原回答，再检查分歧发生在哪一步。'
    if report['pending']:
        return '先处理待复核的判断。当前只能查看已保留部分。'
    if any(r['first_status']=='lead_only' for r in report['rounds']):
        if dp.version_policy(report['input_skill_version'])==dp.POLICY:
            return '至少一轮的首条关注点只有待核实线索。先看各自的个人依据，再向本人核实，不用后续候选替代。'
        return '至少一轮的首条关注点缺少对应原话。先核实真实取舍，不用后续候选替代它。'
    if not report['initial_candidates_both_retained']:
        if any(r['delivered'] and r['delivered']['original_position']>1 for r in report['rounds']):
            return '有一轮用后续候选递补。先看首条为何被隔离，不要用递补项证明原判断一致。'
        return '至少一轮没有可比的首条判断。先核实资料范围和审核状态，不能将缺失算作一致。'
    if report['attitude_direction']=='different':
        return '两次给出了不同的类别。请核对条件和依据，保留分歧，不能用历史基线替本人表态。'
    if report['delivered_quote_relation']=='same':
        if report['same_delivered_wording']:
            return '两轮用了同样的原话和文字。仍要核实说话人、时间和适用条件，不能把重复表述当作新证据。'
        return '同一组原话带出了不同措辞。请核对具体对象、否定、条件和取舍是否变化，再向本人确认。'
    if report['delivered_quote_relation'] in ('neither','one'):
        return '至少一轮没有直接引用原话。不要用标签和分数替代本人对原因的解释。'
    return '先分别回看两轮采用的原话。核实说的是谁、在何时何种情况下做的选择，避免将不同情境拼成同一件事。'


def render(report, bundle):
    scope = report['scope']
    book = sr.lookup(bundle['evidence'])
    rows = {r['id']:r for r in bundle['evidence']}
    mark = lambda refs:'〔'+'、'.join(refs)+'〕' if refs else '无'
    selected = set()
    lines = ['# 同题复问 · 研究员核对稿','','**问题**　'+plain(bundle['question']),'',
             '两轮使用相同的证据包和题目。以下只对照已核源的'+NAMES[scope]+'，不替本人决定哪一条正确。','',
             '**先核对**　'+guidance(report)]
    if report['pending']:
        lines.extend(['','**审核未完成，待复核的内容已隔离。**'])
    for i,item in enumerate(report['rounds'],1):
        lines.extend(['',f'## 第 {i} 轮','','原始候选　'+STATES[item['first_status']],''])
        if not item['original_structure_pass'] or not item['original_scope_pass'] or not item.get('original_task_pass',True):
            lines.append('- 原回答存在结构或范围问题，仅展示隔离后的可用部分。')
        answer = item['delivered']
        if answer:
            if item.get('reference_warnings'):
                lines.append('- **先核对引用范围**　'+''.join(item['reference_warnings']))
            source = '原第 '+str(answer['original_position'])+' 条'
            if answer['original_position']>1:
                source+='递补'
            if scope!='complaint':
                selected.update(answer['quote_refs'])
            lines.append('- '+source+'　'+plain(answer['text']))
            if scope=='complaint':
                lines.append('- 本轮原话摘录　'+plain(item['payout']['excerpt']))
            lines.append('- 审核引用'+mark(answer['reviewed_refs'])+'。每个分句的依据见本轮访谈。')
        elif scope!='complaint':
            lines.append('- 本轮没有可交付的'+NAMES[scope]+'。')
        if 'forecast_basis' in item:
            lines.append('- '+comparison_note(item['forecast_basis']))
        if 'attitude_sources' in item and answer:
            lines.append('- '+change_notes(item['attitude_sources'],lambda refs:'')[-1])
            lines.extend('- '+note for note in item.get('time_notes',[]))
        if item['fact_refs']:
            lines.append('- 单独列出的历史字段或统计为 '+mark(item['fact_refs'])+'。')
        if scope=='complaint' and not answer:
            lines.append('- 本轮没有可交付的投诉处理自述。无法确认获赔情况与金额。')
        elif item['unknowns']:
            lines.append('- 仍未知　'+' '.join(plain(dp.UNKNOWN[k]) for k in item['unknowns']))
    lines.extend(['','## 两轮差异','', '- '+RELATIONS[report['delivered_quote_relation']]+'。'])
    if scope=='complaint' and report['same_payout_excerpt'] is not None:
        lines.append('- 两轮采用的完整语句'+('相同' if report['same_payout_excerpt'] else '不同')+
                     '。即使字段相同，也要分开核实实际获赔和金额。')
        if not report['same_payout_state']:
            lines.append('- 两轮对获赔或金额的判断不同。请回查完整记录，不取多数或自动补全。')
    if report['same_delivered_wording'] is not None:
        x,y = [set(r['delivered']['quote_refs']) for r in report['rounds']]
        for prefix,refs in (('共同引用',x&y),('仅第一轮引用',x-y),('仅第二轮引用',y-x)):
            if refs:
                lines.append('- '+prefix+'的原话'+mark(sorted(refs))+'。')
        wording='逐字相同' if report['same_delivered_wording'] else '措辞有差别'
        refs='相同' if report['same_reviewed_fields'] else '不同'
        lines.append('- 两轮'+wording+'，审核用到的字段集合'+refs+'。')
        if 'detail_check' in report:
            detail = report['detail_check']
            locators = mark(detail['matched_refs']) if detail['matched_refs'] else ''
            lines.append('- '+DETAILS[detail['state']]+locators)
            lines.append('- 只比各自推断分句和本句所引原话，排除问题及标签已有的连续三字。字面检查无法判定意思是否一致。')
    if scope=='attitude':
        result={'same':'两轮类别相同，正确性未知。','different':'两轮类别不同。','unavailable':'有一轮或两轮未给出类别，不能判定一致。'}
        lines.append('- '+result[report['attitude_direction']])
        if all(r.get('forecast_basis',{}).get('basis')==dp.PERSISTENCE for r in report['rounds']):
            lines.append('- 两轮都直接沿用最近评分。重复应用同一规则不能验证个性化预测能力。')
    if not report['same_fact_selection']:
        lines.append('- 两轮单列的历史字段不同。回查选材范围，不直接判为事实矛盾。')
    if not report['same_unknown_codes']:
        lines.append('- 两轮指出的资料缺口不同，需回看每轮问题边界。')
    if selected:
        lines.extend(['','## 回看实际引用的原话',''])
        for ref in sorted(selected):
            field = book[ref]
            row = rows[field['evidence_id']]
            when = au.date_value(row['date']).date().isoformat()
            lines.append('- **'+ref+'**　'+when+' · '+au.INDUSTRIES[row['industry']]+'　'+plain(field['value']))
    question = {'priority':'能回忆一次实际做选择的经历吗？当时先比较了什么，今天会怎样考虑？',
                'complaint':'当时是怎么处理的？如果有款项，分别是什么用途，哪些已经实际收到？',
                'experience':'可以讲讲当时发生了什么吗？哪些是自己经历的，哪些是听别人说的？',
                'attitude':'今天如果有人问你会不会推荐，你会怎么回答？什么情况会让你改变看法？'}
    lines.extend(['','## 请本人核实','',question[scope],'',
                  '两轮都是 AI 模拟。用词、来源和结论要分别核实。文件校验不能证明独立生成、语义一致或本人意愿。'])
    return '\n'.join(lines)+'\n'


def execute(first, second, output, verify=False):
    paths = [directory(x) for x in (first,second)]
    require(not paths[0].samefile(paths[1]), 'Two different directories are required')
    require(not paths[0].is_relative_to(paths[1]) and not paths[1].is_relative_to(paths[0]),
            'Keep interviews separate')
    dest = separate(output,paths)
    left,right = [verified(p) for p in paths]
    report = compare(left,right)
    text = render(report,left['evidence'])
    synthetic = any(r['answer'].get('synthetic') is True for r in (left,right))
    if synthetic:
        text = '> 包含合成演示回答，不能计入真实效果验证。\n\n'+text
    report['brief_sha256'] = text_digest(text)
    report['synthetic_demo'] = synthetic
    if not verify:
        dest = new_dir(dest)
    it.artifacts(dest,{'comparison.md':text,'comparison.json':report},verify=verify)
    return {'status':'pending' if report['pending'] else 'verified' if verify else 'rendered',
            'scope':report['scope'],'read':'comparison.md','model_calls':0,
            'semantic_consistency_certified':False,'independent_runs_verified':False}


def demo(output):
    root = new_dir(output)
    examples = ROOT/'examples'
    bundle = au.prepare(examples/'profiles','demo-rich','酒店退改和价格透明，你更在意什么？',
                        cutoff='2026-01-01',industry='domestic_hotel')
    a = au.read_object(examples/'answer-decision-demo.json')
    review = au.read_object(examples/'review-decision-demo.txt')
    b = copy.deepcopy(a)
    b['wire_answer']['hypotheses'][0]['text'] = '我可能会注意预订后能否改日期。'
    other = copy.deepcopy(review)
    other['wire_sha256'] = digest(b['wire_answer'])
    other['items'][0]['clauses'][0].update(source_refs=['F004'],reason='原话提到改日期遇到限制，尚不能推断当前排序。')
    other['items'][0]['detail_check']['links']=[dict(clause_index=0,ref='F004',source_span='想改日期才发现有限制',
                                                 answer_span='预订后能否改日期')]
    for name,answer,judge in [('first',a,review),('second',b,other)]:
        job = root/name
        it.start(job,bundle,'priority')
        save(job/'answer.json',answer)
        it.step(job,'review')
        save(job/'review.json',judge)
        require(it.step(job,'finish')['status']=='rendered','Incomplete synthetic example')
    args = (root/'first',root/'second',root/'comparison')
    execute(*args)
    result = execute(*args,verify=True)
    require((root/'comparison/comparison.md').read_bytes()==(ROOT/'examples/repeat-demo.md').read_bytes(),
            'Synthetic comparison differs from the release')
    return dict(result,synthetic=True,read='comparison/comparison.md')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action',required=True)
    for name in ('prepare','compare','verify','demo'):
        p = actions.add_parser(name)
        p.add_argument('--dir',type=Path,required=True)
        if name!='demo':
            p.add_argument('--first',type=Path,required=True)
        if name in ('compare','verify'):
            p.add_argument('--second',type=Path,required=True)
    args=parser.parse_args(argv)
    try:
        if args.action=='demo':
            result=demo(args.dir)
        elif args.action=='prepare':
            result=prepare(args.first,args.dir)
        else:
            result=execute(args.first,args.second,args.dir,verify=args.action=='verify')
        print(json.dumps(result,ensure_ascii=False))
        return 2 if result['status']=='pending' else 0
    except au.InputError as exc:
        if str(exc).startswith('Use the very same'):
            parser.error('两轮的用户、问题、题型、行业、截止时间、版本和证据包必须相同。条件改变时请分别阅读两轮报告。')
        if str(exc).startswith('Expected an alpha.18'):
            parser.error('需要包含逐句核源记录的 alpha.18 或后续兼容版本。请保留旧访谈原件。')
        parser.error('本地文件核验失败。请检查访谈是否完整、输入是否修改和输出目录是否符合要求。')
    except (ValueError, KeyError, OSError, TypeError, IndexError, AttributeError, StopIteration, dp.ProtocolError):
        parser.error('请核对两份访谈是否完整、题目和证据包是否相同、输出目录是否独立。')


if __name__=='__main__':
    raise SystemExit(main())
