"""Derive local interview citations from accepted clauses, retaining the v5 wire for audit."""
import authentic_user as au
import decision_review as dr
import decision_protocol as dp
import focus_prompt as fp
import interview_context as ic

# Compatibility for local, read-only alpha.18–19 citation audits.
_source_link = dr._source_link
_check_subset = dr._check_subset
CONTINUATION = dr.CONTINUATION


def assess(bundle, checked, review, *, scope=None):
    version = bundle['skill_version']
    wire, audit = dr.assess(bundle['evidence'], checked, review, bundle['capability']['level'],
                     bundle.get('industry_filter'), citations=version in fp.CITATION_VERSIONS,
                     evidence_first=version in fp.EVIDENCE_FIRST_VERSIONS, payout=scope=='complaint',
                     personal=dp.version_policy(version)==dp.POLICY,
                     survey_scope=version in au.TIME_SOURCE_VERSIONS, details=version in au.DETAIL_VERSIONS)
    if version in au.REPORT_CONTEXT_VERSIONS and scope != 'complaint':
        audit['interview_context'] = ic.context(bundle, wire, audit['reviewed_sources'])
    if version in au.UPDATE_VERSIONS and scope in ('priority', 'attitude', None):
        from experience_update import reviewed_details
        audit['experience_update'] = reviewed_details(bundle, wire, audit['reviewed_sources'])
        if version in au.MEMORY_VERSIONS:
            import personal_memory as memory
            audit['personal_memory'] = memory.reviewed(bundle, audit['experience_update'])
    return wire, audit


def probes(links, book, rows):
    """Private interviewer notes. Refer only to quotes cited for that particular hypothesis."""
    prompts = []
    for link in links:
        if link['kind'] != 'topic_hypothesis':
            continue
        number = link['delivered_path'][1]+1
        label = '第'+str(number)+'条推断'
        references = [r for r in link['reviewed_refs'] if book[r]['field']=='text']
        if not references:
            prompts.append(label+'的审核未引用原话。请本人回忆一次实际选择，不提示标签或评分。')
            continue
        if link.get('support')=='lead_only':
            note='的个人依据仍待核对。' if 'personal_gaps' in link else '的推断与原话尚未逐句对应。'
            prompts.append(label+note+'请本人先自由回忆，核实后再讨论条件。')
            continue
        by_date = {}
        for ref in references:
            row = rows[book[ref]['evidence_id']]
            day = au.date_value(row['date']).date()
            by_date.setdefault(day,[]).append(ref)
        marks = '、'.join(day.isoformat()+'〔'+'、'.join(by_date[day])+'〕' for day in sorted(by_date))
        if len(by_date)>1:
            question = '这些反馈分别说的是谁的需求？当时各自在意什么，今天有哪些相同或不同？'
        else:
            question = '这里说的是谁的需求？当时发生了什么，今天会怎样考虑？'
        prompts.append(label+'可回看 '+marks+'。可问“'+question+'”')
    return prompts
