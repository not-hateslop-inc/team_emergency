"""Report bounded collection scope and actual department-task redefinition."""
import json,sys,sqlite3
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store,atomic_json,now,digest
from knowledge_engine.analysis import validate_tasks


def main():
    s=Settings();store=Store(s,'20261127T023017_c616a71e');state=store.load_run();docs=store.documents()
    auth=[e for e in store.events('budget_authorization') if e['value'].get('new_cost_ceiling_usd')==15][-1]
    events=[e for e in store.events() if e['at']>=auth['at']]
    attempts=[e['value'] for e in events if e['kind']=='api_attempt'];usage=[e['value'] for e in events if e['kind']=='api_usage']
    checks=validate_tasks(state['tasks'],docs);defined={t['task_id'] for t in state['tasks']};redirects=state.get('task_group_redirects',{})
    out=s.path('OUTPUT_DIR','./outputs')
    baseline=json.loads((out/'task_focus_baseline.json').read_text(encoding='utf-8'))
    old=sqlite3.connect('file:'+str(Path(baseline['backup_path'])/'knowledge.db').replace('\\','/')+'?mode=ro',uri=True)
    current={d.source_id:d.raw_content for d in docs};preserved=0;total=0
    for sid,value in old.execute('SELECT id,value FROM sources WHERE run=?',(store.run_id,)):
        total+=1;preserved+=current.get(sid)==json.loads(value)['raw_content']
    old.close()
    pending=[g['name'] for g in state.get('task_groups',[]) if 'task_'+digest('|'.join(sorted(g['signal_ids'])))[:16] not in defined|set(redirects)]
    block=state.get('budget_block')
    budget_active=bool(block and all(s.number(key)<=value for key,value in block['approved_limits'].items()))
    result={'generated_at':now(),'run_id':store.run_id,'status':state['status'],'phase':state['phase'],
        'saved_budget_checkpoint_active':budget_active,
        'approved_usd':s.number('MAX_API_COST_USD_PER_RUN'),'approved_tokens':s.integer('MAX_TOTAL_TOKENS_PER_RUN'),
        'scope':state.get('analysis_scope'),'task_focus':state.get('task_focus_scope'),
        'defined_tasks':len(state['tasks']),'pending_definitions':pending,
        'departments':dict(Counter(t.get('department_name') or '미분류' for t in state['tasks'])),
        'reviews':dict(Counter(state['reviews'].get(t['task_id'],{}).get('verdict','PENDING') for t in state['tasks'])),
        'quote_issues':sum(len(v['issues']) for c in checks for v in c['fields'].values()),
        'metadata_issues':sum(len(c['metadata_issues']) for c in checks),
        'paid_attempts_since_authorization':len(attempts),'usage_responses_since_authorization':len(usage),
        'purposes':dict(Counter(x['purpose'] for x in attempts)),'response_input_tokens':sum(x['input_tokens'] for x in usage),
        'response_output_tokens':sum(x['output_tokens'] for x in usage),
        'estimated_response_cost_usd':sum(x['estimated_cost_usd'] for x in usage),
        'company_fetches_since_authorization':sum(e['kind']=='fetch_start' for e in events),
        'run_usage':state['usage'],'historical_task_versions':len(state.get('task_history',[])),
        'raw_preservation_against_pre_scope_backup':{'total':total,'identical_raw_sources':preserved},'whole_company_complete':False,
        'note':'Task definitions, independent semantic verdicts, deterministic quote checks and raw collection coverage are separate. Existing model and reasoning retained. Scope excludes deeper sources; raw data remains stored.'}
    atomic_json(out/'task_focus_result.json',result)
    atomic_json(out/'root_depth_scope.json',{'metadata':{'run_id':store.run_id,'generated_at':now(),'policy':state.get('analysis_scope')},
        'sources':[{'source_id':d.source_id,'title':d.title,'url':d.url,'analysis_status':d.analysis_status,
            **d.metadata.get('analysis_scope',{})} for d in docs]})
    atomic_json(out/store.run_id/'task_portfolio_refinement.json',state.get('task_portfolio_refinement'))
    atomic_json(out/store.run_id/'task_revision_history.json',{'task_versions':state.get('task_history',[]),'edits':state.get('task_revisions',[]),'redirects':redirects})
    print(json.dumps({k:result[k] for k in ('defined_tasks','departments','reviews','paid_attempts_since_authorization','company_fetches_since_authorization','quote_issues')}))


if __name__=='__main__':main()
