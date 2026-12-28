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
import interview_context as ic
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


def lead_note(link):
    pos=str(link['delivered_path'][1]+1)
    if 'personal_gaps' not in link:
        return '候选 '+pos+' 的关注点缺少逐句对应的原话。仅回查记录，不能当作本人表达。'
    labels={'history_only':'本条只复述历史，不能据此确定当前取舍',
            'speaker':'尚难确认是本人表达','scope':'对象、时间或范围仍需核对',
            'mention_only':'仅能确认提到过这个主题','reverse_only':'没有相反条件下的本人回应',
            'unclear':'原话和反应的联系不清','quote':'缺少逐句对应的原话','roles':'条件或推断没有单独核清',
            'grade_origin':'缺少所说变化的评分起点','grade':'没有对应类别的同业评分',
            'priority':'本人没有在所引原话中明确排序','repetition':'重复提及的依据不足',
            'intensity':'需核实本人重视到什么程度','industry':'所引原话来自其他行业',
            'detail_too_general':'解释只保留了话题，须回到原话核对具体条件',
            'detail_unclear':'个人取舍或适用条件仍不清楚',
            'detail_check_qualifier':'需核对解释是否遗漏适用条件或否定',
            'detail_generic_span':'核对的短语太宽泛，尚未定位本人条件',
            'refund':'需要分清退订与实际退款'}
    name='关注点' if link['kind']=='topic_hypothesis' else '条件反应'
    return name+' '+pos+' 暂不作为个人判断。'+'，'.join(labels[k] for k in link['personal_gaps'])+'。'


def change_notes(info,cite):
    change=info['visible_change']
    points=change['points']
    def show(point):
        day=au.date_value(point['date']).isoformat(sep=' ').removesuffix('+08:00')
        if not point['scores']:
            return day+' 缺分'+cite(point['source_refs'])
        score='、'.join(str(v) for v in point['scores'])
        grade=dp.DIRECTIONS.get(point['direction'],'冲突')
        return day+' 的 '+score+' 分（'+grade+'）'+cite(point['source_refs'])
    state=change['state']
    if state=='insufficient':
        text='可比较的同业调查时点不足两个，无法判断最近评分变化。'
    elif state=='missing':
        text='最近的调查时点存在缺分，相邻比较中断。脚本对照仍只取有评分的时点。'
    elif state=='conflict':
        text='相邻时点中存在分数冲突，暂停比较，不跨过冲突连接前后评分。'
    elif state=='same_score':
        text='最近两次分数相同，无法据此认定需求没有变化。'
    elif state=='within_category':
        text='最近两次分数有变化，仍在同一类别。'
    else:
        text='最近两次跨了类别。'
        if change['returned_to_prior_category']:
            text+='本次回到前两次中的较早类别。'
        text+='需要向本人核实哪些经历或判断标准有变化。'
    items=['仅看选中记录。'+text]
    if points:
        items.append(' → '.join(show(p) for p in points)+'。')
    signals={
        'no_comparison':'缺少无冲突的最近同业调查，无法判定预测是否偏离。',
        'same_with_text':'估计与最近类别一致，首句引用了原话。仍需核实这些话今天是否适用。',
        'same_without_text':'估计与最近类别一致，首句没有引用原话，不能据此判断个人原因。',
        'missing_origin':'估计偏离最近类别，但估计首句未引齐最近同业调查分数。仅作探索，不能认定态度转向。',
        'no_recent_quote':'估计偏离最近类别，但估计首句没有引用该时点或之后的本人原话。缺少新的个人依据，不能认定态度转向。',
        'different_with_refs':'估计首句同时引用了最近同业分数和该时点或之后的原话。先核实本人是否明确改口，以及是否有相反表述。'
    }
    if info['comparison'] in signals:
        items.append(signals[info['comparison']])
    return items


def attitude_prompts(info,basis):
    """Ask for evidence that could overturn the estimate without revealing it."""
    change=info['visible_change']
    if change['state'] in ('missing','conflict','insufficient'):
        return ['能否分开讲讲最近几次经历？每次评价的是哪件事，当时怎样考虑？']
    if change['returned_to_prior_category']:
        return ['能按先后讲讲最近三次经历吗？每次评价时，哪些考虑相同，哪些不同？']
    if change['state']=='category_change' or (
            basis['latest'] in dp.DIRECTIONS and basis['mode'] in dp.DIRECTIONS and basis['mode']!=basis['latest']):
        return ['回想最近两次经历，你当时各用什么标准来评价？现在还会这样考虑吗？']
    if basis['latest']=='promoter':
        return ['最近哪些地方符合你的预期？有没有想改进的地方？如果再选一次，你会怎样权衡？']
    return ['两次评价时考虑的事情一样吗？能各讲一个细节吗？']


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
    if bundle['skill_version'] in au.TIME_SOURCE_VERSIONS and (
            bundle.get('industry_filter')=='rental' or any(r['industry']=='rental' for r in evidence)):
        lines += ['', '租车文字只按已核对的问卷原字段纳入。旧档案可能混有交易评价，未纳入不代表本人没说过。']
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
    context=pre['trace'].get('interview_context')
    checks={tuple(c['path']): c for c in context['components']} if context else {}
    shown_quotes=set()
    by_path={tuple(link['delivered_path']):link for link in links or []}
    def sentence(atom):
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
    def statement(atom):
        line=sentence(atom)
        if not context:
            return line
        path=tuple(atom['path'])
        check=checks[path]
        alerts=ic.warnings(check)
        if alerts:
            line='**先核对引用范围**　'+''.join(alerts)+'\n  - 待核实的原判断　'+line
        if atom['kind'] in ('topic_hypothesis','conditional_forecast'):
            link=by_path[path]
            for ref in link.get('reviewed_text_refs',[]):
                if ref in shown_quotes:
                    line+='\n  - 所引原话见上文 〔'+ref+'〕。'
                    continue
                row=rows[book[ref]['evidence_id']]
                when=plain(au.date_value(row['date']).isoformat(sep=' ').removesuffix('+08:00'))
                line+='\n  - 历史原话 〔'+ref+'〕　'+when+'　'+plain(book[ref]['value'])
                shown_quotes.add(ref)
        return line
    update = pre['trace'].get('experience_update')
    leads=[link for link in links or [] if link.get('support')=='lead_only']
    for kind,title in (('topic_hypothesis','可能的关注点 · AI 推断'),('conditional_forecast','条件反应 · AI 推断'),
                       ('source_summary','对历史记录的概括')):
        section(title,[statement(a) for a in atoms if a['kind']==kind and
                       by_path.get(tuple(a['path']),{}).get('support')!='lead_only'])
    section('仅供核实的线索',[lead_note(link)+cite(link['reviewed_refs']) for link in leads])
    if include_attitude:
        restricted=(bundle['skill_version'] in au.DEPTH_GUIDANCE_VERSIONS
                    and depth['level']!='individual_memory')
        show_history = not restricted or depth['level']!='insufficient'
        info=pre['trace'].get('attitude_sources')
        estimates=[statement(a) for a in atoms if a['kind']=='attitude_estimate']
        if pre.get('estimate_conflict'):
            estimates.append('原回答同时估计类别并表示无法估计，已隔离该预测。')
        title='下次同业评分估计 · 未校准'
        if info and info['comparison'] in ('missing_origin','no_recent_quote'):
            title='偏离最近类别的估计 · 个人依据不足，仅供核对'
        if (context and info and info['comparison']=='different_with_refs'
                and (not context['estimate']['includes_origin'] or
                     not context['estimate']['cited_by_estimate']['later'])):
            title='偏离最近类别的估计 · 缺少起点或更晚的引用，仅供核对'
        if restricted:
            section('下次同业评分未知', [{
                'insufficient':'没有可用记录，无法判断下次类别。',
                'facts_only':'只有历史字段，无法判断下次类别。下方脚本只描述过去的调查。',
                'limited_attitude':'可核对过去的评价和有依据的条件反应，无法判断下次类别。下方脚本只描述过去的调查。'
            }[depth['level']]])
        else:
            section(title,estimates or ['AI 未给出可交付的类别。'])
        if 'forecast_basis' in pre['trace']:
            basis=pre['trace']['forecast_basis']
            if info:
                visible=info['visible_change']
                description=(f"同业调查有分 {basis['score_timestamps']} 个时点，其中分数冲突 "
                             f"{basis['conflicted_timestamps']} 个。另有 {visible['unscored_timestamps']} 个缺分时点。"
                             f"相邻类别变化 {visible['comparable_changes']} 次，不跨过缺分或冲突时点。")
            else:
                description=(f"可见同业评分共 {basis['score_timestamps']} 个时点，"
                             f"相邻有效时点间类别变化 {basis['visible_category_changes']} 次，"
                             f"评分冲突 {basis['conflicted_timestamps']} 个时点。")
            if not restricted:
                lines+=['', comparison_note(basis)]
            if show_history:
                lines+=['',description]
        values=[]
        if show_history and 'attitude_sources' in pre['trace']:
            notes=change_notes(pre['trace']['attitude_sources'],cite)
            selection=bundle['selection']
            if selection['visible_records_available']>len(evidence):
                notes.insert(0,'资料有截取。相邻只指选中时点，可能遗漏中间的调查和反馈。')
            if selection.get('context_audit',{}).get('latest_survey_context',{}).get('status')=='budget_excluded':
                notes.insert(0,'最新调查超出本次材料上限，不能把选中记录的末次评分当作用户最近的实际评分。')
            section('近期同业调查评分变化',notes)
            if context:
                section('有没有更晚的本人表态',ic.time_notes(context))
        if show_history:
            labels = ('所选最近一次有分调查的类别','所选调查的历史众数') if restricted else ('沿用最近一次的估计','采用历史众数的估计')
            for label, card in zip(labels,(rendered['baseline'],rendered['history_mode'])):
                values.append(label+'为'+dp.DIRECTIONS.get(card['direction'],'未知')+'。'+cite(card['source_refs']))
            section('脚本对照 · 仅描述历史' if restricted else '脚本对照 · 不替代 AI 回答',values)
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
    lead_count=sum(l['kind']=='topic_hypothesis' for l in leads)
    if scope=='priority' and len(wire['hypotheses'])==lead_count and 'no_clear_priority' not in wire['unknowns']:
        unknowns.insert(0,'当前偏好尚未确认，不能用历史表述代替这次选择。')
    if not unknowns and not selected and not wire['facts']:
        unknowns=['所选资料不足以交付有关本问题的判断。']
    section('仍无法确定',[plain(item) for item in unknowns])
    subject=scope or ('attitude' if include_attitude else
                      'priority' if 'no_clear_priority' in wire['unknowns'] else 'experience')
    questions=[follow_up(subject,wire,depth['level'])]
    if subject=='attitude' and include_attitude and info and show_history:
        questions+=attitude_prompts(info,pre['trace']['forecast_basis'])
    section('建议向本人追问',questions)
    if (bundle['skill_version'] in au.DETAIL_VERSIONS and depth['level']=='limited_attitude'
            and scope in ('priority','attitude')):
        from personal_detail import followups
        section('按原话核对选择条件',followups(wire['facts'],links,book))
    if links and subject=='priority':
        hints=sources.probes(links,book,rows)
        extra=ic.priority_probe(links) if context else None
        if extra:
            hints.append(extra)
        if hints:
            lines.extend(['','## 给访谈员的核实提示','','先听本人自由回忆，再按需核对原话。不要先读出 AI 推断。',''])
            lines.extend('- '+hint for hint in hints)
    if update:
        from experience_update import interview_notes
        section('核对新增经历与个人条件', interview_notes(update))
    if pre['trace'].get('personal_memory'):
        import personal_memory as memory
        prompts = memory.notes(pre['trace']['personal_memory'])
        if prompts:
            section('按已核实引文追问', prompts)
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
        if ref in shown_quotes:
            value='原文见上方首次引用处。'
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
            if bundle['skill_version'] in au.TIME_SOURCE_VERSIONS and scope != 'complaint':
                messages = {
                    "uncited_locator": "核对正文点名但本句没有引用的编号",
                    "missing_latest_scores": "核对所称最近几次调查的逐期评分引用",
                    "too_few_score_times": "核对概括次数和独立评分时点数",
                    "incomplete_score_time": "核对同刻缺分、冲突或未引全的调查",
                    "stated_score_differs": "核对正文分值与原始调查分值",
                }
                for code, hint in messages.items():
                    if any(e.get("stage") == "reviewed_refs" and code in e.get("error","")
                           for e in pre['trace']['review_contract_errors']):
                        audit.append(hint)
    if bundle['skill_version'] in au.DETAIL_VERSIONS:
        chosen=[l['detail_check']['state'] for l in links or [] if 'detail_check' in l]
        if chosen:
            audit.append(f"核对个人条件 {len(chosen)} 条，其中 {chosen.count('retained')} 条可回查对应短语")
        if any('detail' in e.get('error','').lower() for e in pre['trace']['review_contract_errors']):
            audit.append("请核对解释与本句原话的对应片段")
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
