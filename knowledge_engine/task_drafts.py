"""Zero-call evidence drafts for eligible candidates awaiting full synthesis.

These are projections of already extracted facts, never final task definitions.
Purpose, scope and ownership stay unknown unless independently established.
"""
import copy
import json
from .schemas import TaskDefinition,TASK_FIELDS,TASK_LABELS
from .storage import digest


def build_task_drafts(documents,state):
    docs={d.source_id:d for d in documents};signals={}
    for entry in state.get('analyses',{}).values():
        if entry.get('reused_from'):continue
        for index,signal in enumerate(entry['result'].get('task_signals',[])):
            signals[entry['chunk']+':'+str(index)]=signal
    def citations(values):
        result=[]
        for cite in values:
            doc=docs.get(cite['source_id'])
            text=next((s.text for s in doc.segments if s.location==cite['location']),'') if doc else ''
            allowed=doc.metadata.get('analysis_locations') if doc else None
            if allowed is not None and cite['location'] not in allowed:continue
            if doc and doc.metadata.get('public') and not doc.analysis_status.startswith('EXCLUDED') and cite['quote'] and cite['quote'] in text and cite not in result:result.append(copy.deepcopy(cite))
        return result
    def facts(values):
        result=[];seen=set()
        for item in values:
            if item.get('status')=='UNKNOWN':continue
            proof=citations(item.get('evidence',[]))
            if not proof:continue
            key=item['value']
            if key in seen:continue
            seen.add(key);result.append({**copy.deepcopy(item),'evidence':proof})
        return result
    def unknown(message):return {'value':message,'status':'UNKNOWN','evidence':[]}
    defined={t['task_id'] for t in state.get('tasks',[])};drafts=[]
    for group in state.get('task_groups',[]):
        tid='task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
        review=state.get('task_candidate_reviews',{}).get(tid)
        if not review and state.get('task_portfolio_refinement'):
            review={'decision':'DEFINE','evidence':[]}
        if tid in defined or not review or review['decision']!='DEFINE':continue
        rows=[signals[k] for k in group['signal_ids'] if k in signals]
        activities=facts([s['activity'] for s in rows]);triggers=facts([s['trigger'] for s in rows])
        proof=citations(review.get('evidence',[]))
        trigger=({'value':'자료별 요건 — 통합·충돌 검토 전:\n'+'\n'.join('- '+f['value'] for f in triggers),
            'status':'INFERRED','evidence':citations([c for f in triggers for c in f['evidence']])} if triggers else unknown('발생 조건과 수행 요건 추가 확인 필요'))
        task=TaskDefinition(task_id=tid,department_name=None,owner_roles=[],collaborating_departments=[],task_category=None,
            task_name={'value':group['name'],'status':'INFERRED' if proof else 'UNKNOWN','evidence':proof},
            definition_and_purpose=unknown('통합 업무 정의와 목적은 추가 근거 해석이 필요합니다.'),
            related_internal_data_and_policies=facts([f for s in rows for f in s.get('inputs_and_policies',[])]),
            trigger_and_requirements=trigger,main_activities=activities,
            target_and_scope=unknown('업무의 통합 대상과 적용 범위는 추가 확인이 필요합니다.'),
            procedure=facts([f for s in rows for f in s.get('procedure',[])]),
            deliverables_and_results=facts([f for s in rows for f in s.get('outputs',[])]),
            classification_evidence=[],operational_status='REVIEW',approval_roles=[],review_roles=[],parent_task_id=None,related_task_ids=[],
            missing_information=['추가 API 호출 없이 기존 문서 분석 사실을 모은 초안입니다. 독립 의미 검토를 수행하지 않았습니다.',
                '목적·범위·수행 부서·역할 확인 및 자료별 절차의 통합 순서 검토가 필요합니다.'],unresolved_conflicts=[])
        drafts.append({'task':task.model_dump(),'generation_method':'DETERMINISTIC_PROJECTION_OF_CACHED_ANALYSIS',
            'new_paid_calls':0,'independent_review':'PENDING','source_signal_ids':group['signal_ids'],
            'suggested_departments':sorted({s['department'] for s in rows if s.get('department')}),
            'note':'These department suggestions are unverified extraction signals, not ownership assignments.'})
    return drafts


def draft_markdown(drafts,documents):
    docs={d.source_id:d for d in documents}
    lines=['# 기존 근거 기반 업무 초안','',
        '추가 API 호출 0회. 완료된 업무 정의서가 아니며, 통합 목적·범위·역할·절차와 의미적 지지는 미검증입니다.','']
    for item in drafts:
        task=item['task'];lines.extend(['## '+task['task_name']['value'],'','상태: REVIEW / 독립 검토 PENDING',''])
        for index,(field,label) in enumerate(zip(TASK_FIELDS,TASK_LABELS),1):
            lines.extend([f'### {index}. {label}','']);values=task[field] if isinstance(task[field],list) else [task[field]]
            if not values:lines.extend(['확인 불가 / 자료 부족',''])
            for fact in values:
                lines.extend([fact['value']+' ('+fact['status']+')',''])
                for cite in fact['evidence']:
                    lines.extend(['> '+cite['quote'],'',f"[{cite['location']}]({docs[cite['source_id']].url})",''])
    return '\n'.join(lines)
