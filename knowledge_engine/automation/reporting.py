"""On-demand masked reports; no automatic multi-format copies of company source data."""
import csv
import io
import json
from .workflow import mask
from .tools import spreadsheet_safe
from knowledge_engine.storage import now


def summary(repo,workspace):
    current=repo.current(workspace);sids={s['id'] for s in current}
    assessments=[a for a in repo.list(workspace,'task_assessments',10000) if a['snapshot_id'] in sids and a['status']!='STALE']
    latest={}
    for a in assessments:latest.setdefault(a['snapshot_id'],a)
    prototypes=[p for p in repo.list(workspace,'prototypes',10000) if p['snapshot_id'] in sids and p['status']!='STALE']
    metrics=[m for m in repo.list(workspace,'metric_results',10000) if m['snapshot_id'] in sids and m['status']!='STALE']
    decisions=[d for m in metrics for d in m['payload']['decisions'].values()]
    return {'active_tasks':len(current),'assessed_tasks':len(latest),'assessment_complete':sum(a['status']=='ASSESSMENT_COMPLETE' for a in latest.values()),
        'insufficient_tasks':sum(a['status']=='INSUFFICIENT_DATA' for a in latest.values()),
        'prototype_candidates':sum(a['payload']['candidate'].endswith('_AUTOMATION_CANDIDATE') for a in latest.values()),
        'prototypes':len(prototypes),'verified_tasks':len({m['snapshot_id'] for m in metrics if any(d.startswith('VERIFIED_') for d in m['payload']['decisions'].values())}),
        'full_automation_verified':sum(d=='VERIFIED_FULL_AUTOMATION' for d in decisions),
        'hybrid_verified':sum(d=='VERIFIED_HYBRID_AUTOMATION' for d in decisions),
        'assessment_data_coverage':sum(a['payload']['coverage'] for a in latest.values())/len(current) if current else None,
        'annual_labor_saving':None,'fte_saving':None,'cash_saving':None,
        'note':'Verified KPI counts require final benchmark evidence; missing measurements are not zero savings'}


def report_data(repo,workspace,include_outputs=False):
    state=repo.legacy(workspace);records=[]
    for kind in ('task_assessments','prototypes','benchmark_datasets','benchmark_runs','metric_results','scenario_results'):
        for record in repo.list(workspace,kind,10000):
            value=record['payload'].copy()
            if not include_outputs:
                for key in ('output','step_results','input_data','expected'):value.pop(key,None)
            records.append({**record,'payload':value})
    return mask({'generated_at':now(),'root_url':state.get('root_url'),'source_run_id':workspace,
        'original_run_status':state.get('status'),'formula_version':'workload-economics-1','summary':summary(repo,workspace),
        'tasks':[{'snapshot_id':s['id'],'task_id':s['payload']['task']['task_id'],'task_version':s['payload']['task_version'],
            'task_name':s['payload']['task']['task_name']['value'],'review':s['payload']['review'].get('verdict'),
            'source_versions':s['payload']['source_versions']} for s in repo.current(workspace)],
        'records':records,'output_inclusion_confirmed':include_outputs,
        'privacy_note':'Pattern/key masking is not complete DLP. Original documents and credentials are excluded.'},repo.settings)


def export(repo,workspace,format='json',include_outputs=False):
    data=report_data(repo,workspace,include_outputs)
    if format=='json':return json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8')
    if format=='markdown':
        content='# STEP 04–07 실행 보고서\n\n'+f"생성 시각: {data['generated_at']}\n\nRun: {workspace}\n\n"
        content+='저장된 데이터 기준이며 실제 인간 측정·비교 검증이 없는 절감 수치는 미확인입니다.\n\n'
        content+='| 업무 | 버전 | 검토 |\n|---|---|---|\n'
        for task in data['tasks']:content+=f"| {task['task_name'].replace('|','/')} | {task['task_version'][:12]} | {task['review']} |\n"
        content+='\n```json\n'+json.dumps(data,ensure_ascii=False,indent=2)+'\n```\n'
        return content.encode('utf-8')
    rows=[{'record_id':r['id'],'kind':r['kind'],'status':r['status'],'task_snapshot':r['snapshot_id'],
        'created_at':r['created_at'],'details_json':json.dumps(r['payload'],ensure_ascii=False)} for r in data['records']]
    columns=['record_id','kind','status','task_snapshot','created_at','details_json']
    if format=='csv':
        buffer=io.StringIO();writer=csv.DictWriter(buffer,fieldnames=columns);writer.writeheader()
        writer.writerows({k:spreadsheet_safe(v) for k,v in r.items()} for r in rows)
        return buffer.getvalue().encode('utf-8-sig')
    if format=='xlsx':
        import openpyxl
        workbook=openpyxl.Workbook(write_only=True);sheet=workbook.create_sheet('Results');sheet.append(columns)
        for row in rows:sheet.append([spreadsheet_safe(row.get(k)) for k in columns])
        buffer=io.BytesIO();workbook.save(buffer);return buffer.getvalue()
    raise ValueError('Supported exports: json, csv, xlsx, markdown')
