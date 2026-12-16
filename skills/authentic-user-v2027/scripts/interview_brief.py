#!/usr/bin/env python3
"""Rebuild a reviewed local v5 interview as concise Markdown with a single evidence index."""
import argparse
import html
import json
from pathlib import Path
import re

import authentic_user as au
import decision_protocol as dp
import clause_review as cr
import focus_prompt as fp
import interview_sources as sources
import plan_review as pr
import source_registry as sr
from validation_workflow import require


def plain(value):
    # Quotes are data, never Markdown links, headings or active HTML.
    raw = str(value).replace('\r\n','\n').replace('\r','\n')
    raw = re.sub(r'[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]', '\ufffd', raw)
    return re.sub(r'([\\\[\]()*_!|#~\x60$])',r'\\\1',html.escape(raw,quote=False)).replace('\n',' ↵ ')


def audited(bundle, original, review, final, scope=None):
    scoped, withheld = (fp.enforce(original,scope,bundle['capability']['level']) if scope else (original,[]))
    checked, log = pr.precheck_bundle(bundle, scoped, scope=scope if bundle['skill_version'] in fp.EVIDENCE_FIRST_VERSIONS else None)
    require(checked['protocol_version']==5,'Only decision-bound-v5 is supported')
    wire, trace = sources.assess(bundle,checked['wire_answer'],review,scope=scope)
    result = au.render_bound_answer(bundle, {'bundle_sha256':bundle['bundle_sha256'],
        'answer_mode':original['answer_mode'],'wire_answer':wire})
    require(au.canonical(final)==au.canonical(result),'Supplied final answer differs from source review')
    return result, log['precheck'] | {'withheld':withheld,'trace':trace}, trace['review_decision_counts']


def follow_up(scope, wire, depth):
    """Neutral interview guide. Do not feed these questions back as source material."""
    if scope=='complaint':
        return '你记得当时是怎么处理的吗？如果有款项，分别是什么用途，哪些已经实际收到？'
    if depth in ('insufficient','facts_only'):
        return '能否讲讲你最近一次相关经历？当时发生了什么，哪些细节让你印象最深？'
    if scope=='priority':
        return '如果今天重新选择，你会先比较什么？能讲一次实际做取舍的经历吗？'
    if scope=='attitude':
        return '如果现在有人来问你的意见，你会怎么说？什么情况会改变你的看法？'
    if 'missing_complaint_compensation' in wire['unknowns'] or 'missing_amount' in wire['unknowns']:
        return '当时有没有联系过平台？如果有，对方怎样处理，最后有什么结果？'
    return '这次有哪些细节和你的预期一致，哪些不同？能举一个具体例子吗？'


def comparison_note(basis):
    return {
        'abstained':'本次没有可用的类别估计。下方历史对照不能填补这个缺口。',
        'latest_survey_persistence':'本次直接沿用最近一次同业评分的类别。与脚本对照使用了同一条规则，不能算独立支持。',
        'same_as_latest':'本次与最近评分同类，使用了自写理由。方向相同不能说明提供了额外预测信息。',
        'different_from_latest':'本次与最近评分不同。请核对支持变化的原话、时间和条件，尚不能断言态度已变。',
        'no_comparable_latest':'最近一次同业评分无可比类别。请核对估计依据和记录范围。'
    }[basis['basis']]


def brief(bundle, original, review, final, *, include_attitude=False, scope=None):
    require(not include_attitude or scope in (None,'attitude'), 'This interview did not request a forecast')
    rendered, pre, counts = audited(bundle,original,review,final,scope)
    wire=rendered['wire_answer']
    evidence=bundle['evidence']
    rows={r['id']:r for r in evidence}
    book=sr.lookup(evidence)
    selected={}
    lines=['# 模拟访谈 · 研究预览','', '**问题**　'+plain(bundle['question']),'',
           '这是 AI 根据所选历史资料作出的模拟。原话属于历史自述，推断尚待本人确认。']
    depth = bundle['capability']
    payout=pre['trace'].get('reviewed_payout')
    if scope=='complaint':
        lines.extend(['','本题只核对投诉、是否实际获赔和金额。退款、押金和申请金额均不能证明获赔。'])
        if payout:
            lines.extend(['','历史自述仍须本人确认。页面仅摘录审核选定的完整语句，完整字段留在本地供回查。'])
    limit = {'insufficient':'无可用记录，只能说明未知。','facts_only':'仅能列出历史字段，不能模拟个人判断。',
             'limited_attitude':'资料有限，只能尝试有条件的解释。','individual_memory':'这些记录仍不足以代表完整经历。'}
    if scope=='complaint':
        limit.update(facts_only='缺少直接原话，不能确认获赔或具体金额。',
                     limited_attitude='资料有限，只核对本人对这件事的自述。')
    when = ('仅使用北京时间 '+plain(au.date_value(bundle['cutoff_exclusive']).isoformat(sep=' ').removesuffix('+08:00'))+' 之前的资料。') if bundle.get('cutoff_exclusive') else ''
    lines += ['', when+'选中 '+str(depth['survey_records'])+' 条调查记录和 '+str(depth['verbatim_records'])+' 条有效原话。'+limit[depth['level']]]
    if bundle['skill_version'] in fp.WINDOW_VERSIONS:
        available=bundle['selection']['visible_records_available']
        if available>len(evidence):
            lines += ['',f'本次仅选取 {len(evidence)}/{available} 条可用记录。不能用摘录计算全部历史频次。']
        if (scope=='experience' and {'missing_complaint_compensation','missing_amount'}<=set(wire['unknowns'])
                and (wire['facts'] or any(wire[group] for group in dp.GROUPS))):
            lines += ['','下列记录仅供核对，不能据此认定投诉成功或收到赔付。']
    def cite(refs):
        selected.update(dict.fromkeys(refs))
        return ' 〔'+'、'.join(refs)+'〕' if refs else ''
    def section(title,entries):
        if entries:
            lines.extend(['','## '+title,'',*['- '+s for s in entries]])
    atoms=dp.units(evidence,wire,bundle['capability']['level'],bundle.get('industry_filter'))
    confidence={'low':'低','medium':'中'}
    links=pre['trace'].get('reviewed_sources')
    by_path={tuple(link['delivered_path']):link for link in links or []}
    def statement(atom):
        suffix='（置信度'+confidence[atom['confidence']]+'）'
        if links is None:
            return plain(atom['text'])+suffix+cite([k['ref'] for k in atom['anchors']])
        link=by_path[tuple(atom['path'])]
        clauses=link['clauses']
        if all(set(c['source_refs'])==set(link['reviewed_refs']) for c in clauses):
            return plain(atom['text'])+suffix+cite(link['reviewed_refs'])
        # A single trailing reference list could suggest that every field supports every clause.
        parts=[]
        for part,c in zip(cr.clauses(atom['text']),clauses,strict=True):
            span=part.rstrip('，；。、！？\n')
            parts.append(plain(span)+cite(c['source_refs']).lstrip()+plain(part[len(span):]))
        return ''.join(parts)+suffix
    leads=[link for link in links or [] if link.get('support')=='lead_only']
    for kind,title in (('topic_hypothesis','可能的关注点 · AI 推断'),('conditional_forecast','条件反应 · AI 推断'),
                       ('source_summary','对历史记录的概括')):
        section(title,[statement(a) for a in atoms if a['kind']==kind and
                       by_path.get(tuple(a['path']),{}).get('support')!='lead_only'])
    section('仅供核实的线索',[f"候选 {link['delivered_path'][1]+1} 的关注点缺少逐句对应的原话。"
                           '仅回查记录，不能当作本人表达。'+cite(link['reviewed_refs']) for link in leads])
    if include_attitude:
        estimates=[statement(a) for a in atoms if a['kind']=='attitude_estimate']
        if pre.get('estimate_conflict'):
            estimates.append('原回答同时估计类别并表示无法估计，已隔离该预测。')
        section('下次同业评分估计 · 未校准',estimates or ['AI 未给出可交付的类别。'])
        if 'forecast_basis' in pre['trace']:
            basis=pre['trace']['forecast_basis']
            lines+=['', comparison_note(basis),
                    '', f"可见同业评分共 {basis['score_timestamps']} 个时点，"
                        f"相邻有效时点间类别变化 {basis['visible_category_changes']} 次，"
                        f"评分冲突 {basis['conflicted_timestamps']} 个时点。"]
        values=[]
        for label, card in (('沿用最近一次',rendered['baseline']),('采用历史众数',rendered['history_mode'])):
            values.append(label+'的估计为'+dp.DIRECTIONS.get(card['direction'],'未知')+'。'+cite(card['source_refs']))
        section('脚本对照 · 不替代 AI 回答',values)
        lines += ['','众数每个调查时点计一次，剔除同一时点不同分的记录。并列时取最近的类别。']
    # An explicit historical ranking can coexist with uncertainty about the current decision.
    phrasing={'no_clear_priority':'仅凭所选资料，无法确认本人这次会把什么放在第一位。',
              'source_scope_boundary':'所选来源不足以确认相关经历或结果。未确认不等于未发生。'}
    if scope=='complaint':
        phrasing.update(missing_complaint_compensation='本次材料不足以确认本人投诉后实际获得赔付。',
                        missing_amount='本次材料不足以确认实际收到的赔付金额。',
                        source_scope_boundary='本次未取得可交付的投诉获赔判断。获赔情况和金额均待核实。')
    unknowns=[phrasing.get(k,dp.UNKNOWN[k]) for k in wire['unknowns']
              if include_attitude or k!='no_supported_estimate']
    if scope=='priority' and len(wire['hypotheses'])==len(leads) and 'no_clear_priority' not in wire['unknowns']:
        unknowns.insert(0,'当前偏好尚未确认，不能用历史表述代替这次选择。')
    if not unknowns and not selected and not wire['facts']:
        unknowns=['所选资料不足以交付有关本问题的判断。']
    section('仍无法确定',[plain(item) for item in unknowns])
    subject=scope or ('attitude' if include_attitude else
                      'priority' if 'no_clear_priority' in wire['unknowns'] else 'experience')
    section('建议向本人追问',[follow_up(subject,wire,depth['level'])])
    if links and subject=='priority':
        hints=sources.probes(links,book,rows)
        if hints:
            lines.extend(['','## 给访谈员的核实提示','','先听本人自由回忆，再按需核对原话。不要先读出 AI 推断。',''])
            lines.extend('- '+hint for hint in hints)
    selected.update(dict.fromkeys(wire['facts']))
    fields=[]
    for ref in sorted(selected):
        field=book[ref]
        if ref.startswith('T'):
            values=['“'+plain(v['tag'])+'” '+str(v['count'])+' 次（'+', '.join(v['evidence_ids'])+'）'
                    for v in field['values']]
            fields.append('**'+ref+'** 所选调查的标签记录次数。'+'、'.join(values)+'。次数不能证明偏好顺序或独立事件数。')
            continue
        row=rows[field['evidence_id']]
        name={'date':'日期','score':'评分','text':'原话','tags':'标签'}[field['field']]
        source=('调查' if row['kind']=='survey' else '原话记录的')+name if field['field']!='text' else name
        value='、'.join(map(plain,field['value'])) if field['field']=='tags' else plain(field['value'])
        if scope=='complaint':
            require(payout and ref==payout['source_ref'],'Missing reviewed payout excerpt')
            source='原话摘录'
            value=plain(payout['excerpt'])
        when=plain(au.date_value(row['date']).isoformat(sep=' ').removesuffix('+08:00'))
        fields.append('**'+ref+'**　'+row['id']+' · '+when+' · '+au.INDUSTRIES[row['industry']]+
                      ' · '+source+'　'+value)
    if fields and links is not None:
        lines.extend(['','## 历史证据',''])
        if links:
            lines.extend(['判断旁的编号只列审核实际引用的字段。同一句内依据不同的部分分别标注。',''])
        if wire['facts']:
            lines.extend(['单独列示的记录字段或统计为〔'+'、'.join(wire['facts'])+'〕。它们不自动支持上面的推断。',''])
        lines.extend('- '+s for s in fields)
    else:
        section('历史证据',fields)
    if fields:
        lines.extend(['','记录时间按北京时间显示。不同记录即使时间相同，也不能据此认定来自同一次经历。'])
    audit=['预检隔离 '+str(len(pre['component_errors']))+' 条判断和 '+str(len(pre['fact_errors']))+' 个事实字段',
           '语义撤下 '+str(counts['semantic_withdrawal'])+' 条',
           '边界规则撤下 '+str(counts['boundary_policy_withdrawal'])+' 条',
           '待复核 '+str(counts['review_pending'])+' 条']
    if pre['withheld']:
        audit.insert(0,'隔离 '+str(len(pre['withheld']))+' 个题外字段或代码')
    if links is not None:
        extras=sum(len(link['candidate_only_refs']) for link in links)
        if extras:
            audit.append('保留判断中有 '+str(extras)+' 处候选引用未被对应审核使用，已从该判断的标注中移除')
        gaps=sum(e.get('stage')=='reviewed_refs' for e in pre['trace']['review_contract_errors'])
        if gaps:
            audit.append('请核对本人、实际收款、原句和金额。核对前不展示该项' if scope=='complaint' else
                         '其中 '+str(gaps)+' 条待复核判断的实际引用未满足字段要求')
    lines.extend(['','---','', '审核记录　'+'，'.join(audit)+'。以上处理数量不能证明判断正确。'])
    if counts['review_pending']:
        lines.extend(['','**审核尚未完成，待复核部分已隔离。**'])
    return '\n'.join(lines)+'\n',counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('bundle','original','review','final','output'):
        parser.add_argument('--'+flag,required=True,type=Path)
    parser.add_argument('--include-attitude',action='store_true')
    parser.add_argument('--scope',choices=fp.SCOPES)
    args=parser.parse_args()
    try:
        body,counts=brief(*(au.read_object(p) for p in (args.bundle,args.original,args.review,args.final)),
                          include_attitude=args.include_attitude,scope=args.scope)
        au.write_new(args.output,body)
        print(json.dumps({'saved':True, 'pending':counts['review_pending']}))
        return 2 if counts['review_pending'] else 0
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        parser.error(str(exc) if isinstance(exc,(au.InputError,dp.ProtocolError)) else 'Check input and output files')


if __name__=='__main__':
    main()
