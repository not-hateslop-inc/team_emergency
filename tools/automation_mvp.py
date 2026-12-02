"""STEP 04–07 local entrypoint. Original Run budgets and collection remain unchanged."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.automation.repository import Repository
from knowledge_engine.automation.snapshots import sync
from knowledge_engine.automation.assessment import assess
from knowledge_engine.automation.workflow import create_prototype,suggest_templates,execute
from knowledge_engine.automation.reporting import summary,export
from knowledge_engine.benchmarking.experiment import create_dataset,record_result,compare
from knowledge_engine.automation.schemas import QualityPolicy
from knowledge_engine.automation.repository import signature
from knowledge_engine.automation.tools import TEMPLATES


def demonstrate(repo,workspace):
    """Actual saved-source runs, not synthetic baselines or inferred performance claims."""
    snapshots=sync(repo,workspace);assessments=[assess(repo,s['id']) for s in snapshots];results=[]
    state=repo.legacy(workspace);allowed=set(state.get('analysis_allowed_source_ids',[]))
    sources=[json.loads(r[0]) for r in repo.db.execute('SELECT value FROM sources WHERE run=?',(workspace,))]
    eligible=[d for d in sources if d['access_status']=='FETCHED' and (not allowed or d['source_id'] in allowed)]
    used=set()
    for snap in snapshots:
        for template in suggest_templates(snap):
            if template not in ('library_audit','finance_audit','handover_audit','calendar_audit') or template in used:continue
            if template=='finance_audit':ids=[d['source_id'] for d in eligible if d['platform']=='google_sheets' and not d.get('metadata',{}).get('privacy_mode')][:1]
            elif template=='calendar_audit':ids=[d['source_id'] for d in eligible if d['platform']=='google_calendar'][:2]
            elif template=='library_audit':ids=[d['source_id'] for d in eligible if d['source_id'] in snap['payload']['source_versions']][:20]
            else:ids=[]
            if template in ('library_audit','finance_audit','calendar_audit') and not ids:continue
            a=next(a for a in assessments if a['snapshot_id']==snap['id'])
            inputs={'source_ids':ids};prototype=create_prototype(repo,snap['id'],template,a['id'])
            result=execute(repo,prototype['id'],inputs,'saved_source_demonstration_v1')
            sources=ids or list(snap['payload']['source_versions'])
            dataset=create_dataset(repo,snap['id'],'저장 자료 실증 · '+template,[{'case_id':'saved_sources','split':'VALIDATION',
                'inputs':inputs,'expected':None,'evidence_type':'RECORDED','source_ids':sources,
                'requirements':[TEMPLATES[template]['objective']],'privacy_status':'LOCAL_ONLY'}],
                QualityPolicy(quality_method='human_rubric').model_dump())
            measurement={'input_hash':signature(inputs),'elapsed_seconds':result['payload']['wall_elapsed_seconds'],
                'labor':result['payload']['human_labor'],'rates':{},'currency':'KRW','direct_cost':0,
                'api_cost':0,'compute_cost':None,'external_cost':0,'storage_cost':None,'evidence_type':'MEASURED',
                'status':result['status'] if result['status'] in ('SUCCEEDED','FAILED','TIMEOUT') else 'TOOL_FAILURE',
                'method':'Read-only trusted local tool instrumented wall clock; operator preparation labor not measured',
                'model':'DETERMINISTIC_CODE','prompt_version':'none','operating_conditions':'Saved modeled-company source snapshot; no live enterprise operation'}
            benchmark=record_result(repo,dataset['id'],'saved_sources','AI_ONLY',measurement,
                result['payload']['step_results'],execution_id=result['id'])
            metric=compare(repo,dataset['id'],'VALIDATION',prototype['id'])
            results.append({'template':template,'prototype_id':prototype['id'],'execution_id':result['id'],'status':result['status'],
                'seconds':result['payload']['elapsed_seconds'],'source_ids':ids,'error':result['payload'].get('error'),
                'dataset_id':dataset['id'],'benchmark_id':benchmark['id'],'comparison_id':metric['id']})
            used.add(template)
    from knowledge_engine.organization.scenario import create_scenario
    scenarios=[create_scenario(repo,workspace,kind,[],{'currency':'KRW'}) for kind in
        ('BASELINE','CONSERVATIVE_AI','HUMAN_AI_COLLABORATION','INTEGRATED_ORGANIZATION')]
    return {'source_run':workspace,'summary':summary(repo,workspace),'executions':results,
        'scenarios':[{'id':s['id'],'status':s['status'],'coverage':s['payload']['coverage']} for s in scenarios],
        'paid_calls':0,'human_comparison':'UNKNOWN: actual human baseline unavailable','whole_company_automation_verified':False}


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['sync','assess','demonstrate','status','export'])
    parser.add_argument('--run-id');parser.add_argument('--format',choices=['json','csv','xlsx','markdown'],default='json')
    args=parser.parse_args();repo=Repository(Settings())
    try:
        workspace=args.run_id or repo.latest_workspace()
        if not workspace:raise ValueError('No existing company Run; collect/define work first')
        if args.command=='sync':value={'snapshots':len(sync(repo,workspace))}
        elif args.command=='assess':value={'results':[{'id':r['id'],'status':r['status']} for s in sync(repo,workspace) for r in [assess(repo,s['id'])]]}
        elif args.command=='demonstrate':value=demonstrate(repo,workspace)
        elif args.command=='status':value=summary(repo,workspace)
        else:
            target=Path('outputs')/workspace/('automation_report.'+{'markdown':'md'}.get(args.format,args.format))
            target.write_bytes(export(repo,workspace,args.format));value={'output':str(target)}
        print(json.dumps(value,ensure_ascii=False,indent=2))
    finally:repo.close()


if __name__=='__main__':main()
