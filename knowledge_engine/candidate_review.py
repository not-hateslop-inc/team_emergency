"""Screen large candidate inventories before expensive definition/review calls."""
import json
from pathlib import Path
from .schemas import TaskCandidateReview
from .storage import digest


def review_candidates(pipeline,groups,signals,contexts):
    # For a tiny inventory, final task review already provides this check and
    # adding a separate model call would cost more than it saves.
    if len(groups)<pipeline.s.integer('TASK_CANDIDATE_REVIEW_MIN_GROUPS',5):return groups
    docs={d.source_id:d for d in pipeline.store.documents()}
    instruction=(Path(__file__).parent/'prompts/task_candidate_review.md').read_text(encoding='utf-8')
    reviews=pipeline.state.setdefault('task_candidate_reviews',{});pending=[]
    for group in groups:
        tid='task_'+digest('|'.join(sorted(group['signal_ids'])))[:16]
        unique={}
        for key in group['signal_ids']:
            signal=signals[key]
            activity=signal.get('activity',{})
            value={'task_hint':signal['task_hint'],'department':signal.get('department'),
                'activity':{'value':activity.get('value','')[:500],'status':activity.get('status'),
                    'evidence':[{**c,'quote':c['quote'][:200]} for c in activity.get('evidence',[])[:3]]},
                'trigger':signal.get('trigger',{}).get('value','')[:350],
                'outputs':[f['value'][:250] for f in signal.get('outputs',[])[:4]],'status':signal.get('operational_status'),
                'context':contexts[key]}
            unique[digest(json.dumps(value,ensure_ascii=False,sort_keys=True))]=value
        data={'group_id':tid,'name':group['name'],'signals':list(unique.values())}
        fingerprint=digest(json.dumps([data,instruction,pipeline.s.model('validation'),pipeline.s.get('OPENAI_REASONING_EFFORT')],ensure_ascii=False,sort_keys=True))
        if reviews.get(tid,{}).get('fingerprint')!=fingerprint:pending.append((tid,fingerprint,data))
    while pending:
        batch=[];size=0
        while pending and len(batch)<18:
            item=pending[0];length=len(json.dumps(item[2],ensure_ascii=False).encode())
            if batch and size+length>150000:break
            pending.pop(0);batch.append(item);size+=length
        result=pipeline.ask('task_candidate_review',{'groups':[x[2] for x in batch]},TaskCandidateReview,role='validation')
        returned={d.group_id:d for d in result.decisions}
        for tid,fingerprint,data in batch:
            decision=returned.get(tid)
            if decision is None:
                value={'decision':'NEEDS_EVIDENCE','reason':'No valid candidate decision returned','evidence':[]}
            else:
                value=decision.model_dump(exclude={'group_id'})
                valid=bool(decision.evidence)
                for cite in decision.evidence:
                    doc=docs.get(cite.source_id)
                    text=next((s.text for s in doc.segments if s.location==cite.location),'') if doc else ''
                    allowed=doc.metadata.get('analysis_locations') if doc else None
                    valid=valid and bool(doc and doc.metadata.get('public') and not doc.analysis_status.startswith('EXCLUDED') and cite.quote and cite.quote in text and (allowed is None or cite.location in allowed))
                if decision.decision=='DEFINE' and not valid:
                    value.update(decision='NEEDS_EVIDENCE',reason='Candidate proof has missing source/location/quote; original judgement: '+decision.reason)
            reviews[tid]={**value,'fingerprint':fingerprint}
        pipeline.store.event('task_candidate_review',{'groups':len(batch),'decisions':{tid:reviews[tid]['decision'] for tid,_,_ in batch}})
        pipeline.save()
    return [g for g in groups if reviews['task_'+digest('|'.join(sorted(g['signal_ids'])))[:16]]['decision']=='DEFINE']
