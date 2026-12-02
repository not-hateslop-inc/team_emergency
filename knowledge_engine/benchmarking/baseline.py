"""Human records, CSV/XLSX imports and multi-worker phase timers; never synthesize human data."""
import csv
import io
import json
import time
import uuid
from .metrics import labor_cost
from knowledge_engine.automation.schemas import Baseline,Labor
from knowledge_engine.automation.repository import signature
from knowledge_engine.storage import now


def register(repo,snapshot_id,value):
    snapshot=repo.require_current(snapshot_id);baseline=Baseline.model_validate(value)
    for sid in baseline.source_ids:
        if not repo.db.execute('SELECT 1 FROM sources WHERE run=? AND id=?',(snapshot['workspace'],sid)).fetchone():raise ValueError('Unknown baseline evidence source')
    result=repo.put('human_baselines',snapshot['workspace'],baseline.model_dump(),snapshot_id=snapshot_id,
        status='ASSUMPTION' if baseline.evidence_type in ('ESTIMATED','SIMULATED') else 'RECORDED')
    repo.event(snapshot['workspace'],'baseline_registered',{'baseline_id':result['id'],'evidence_type':baseline.evidence_type})
    return result


def import_records(repo,snapshot_id,data,format='csv'):
    """One baseline JSON document in each `record_json` column; explicit units/provenance."""
    if len(data)>2000000:raise ValueError('Import exceeds 2MB')
    if format=='csv':rows=list(csv.DictReader(io.StringIO(data.decode('utf-8-sig'))))
    elif format=='xlsx':
        import openpyxl,zipfile
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist())>20000000:raise ValueError('Expanded XLSX exceeds 20MB')
        workbook=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True)
        try:
            sheet=workbook.active;values=sheet.iter_rows(values_only=True);headers=next(values)
            rows=[dict(zip(headers,row)) for row in values]
        finally:workbook.close()
    else:raise ValueError('Supported imports: csv, xlsx')
    if len(rows)>500:raise ValueError('Import at most 500 baseline records')
    validated=[Baseline.model_validate(json.loads(row['record_json'])).model_dump() for row in rows]
    return [register(repo,snapshot_id,v) for v in validated]


def start_timer(repo,snapshot_id,case_id,role,worker_alias,phase):
    snapshot=repo.require_current(snapshot_id)
    Labor(role=role,worker_alias=worker_alias,phase=phase,seconds=0)
    return repo.put('measurement_records',snapshot['workspace'],{'case_id':case_id,'role':role,'worker_alias':worker_alias,
        'phase':phase,'start_epoch':time.time(),'started_at':now(),'end_epoch':None},status='RUNNING',snapshot_id=snapshot_id,key=uuid.uuid4().hex)


def stop_timer(repo,timer_id):
    timer=repo.require_current(timer_id)
    if timer['status']!='RUNNING':return timer
    payload=dict(timer['payload']);payload['end_epoch']=time.time();payload['ended_at']=now()
    payload['seconds']=max(0,payload['end_epoch']-payload['start_epoch']);payload['evidence_type']='MEASURED'
    from knowledge_engine.automation.repository import encoded
    with repo.db:repo.db.execute("UPDATE extension_records SET payload=?,status='MEASURED' WHERE id=?",(encoded(payload),timer_id))
    return repo.get(timer_id)


def timer_summary(repo,snapshot_id,case_id):
    timers=[t['payload'] for t in repo.list(repo.get(snapshot_id)['workspace'],'measurement_records',snapshot_id=snapshot_id)
        if t['status']=='MEASURED' and t['payload']['case_id']==case_id]
    intervals={}
    for t in timers:
        intervals.setdefault(t['worker_alias'],[]).append((t['start_epoch'],t['end_epoch']))
    for items in intervals.values():
        ordered=sorted(items)
        if any(b[0]<a[1] for a,b in zip(ordered,ordered[1:])):raise ValueError('Same worker has overlapping phase timers; resolve double counting')
    return {'elapsed_seconds':max(t['end_epoch'] for t in timers)-min(t['start_epoch'] for t in timers) if timers else None,
        'labor_seconds':sum(t['seconds'] for t in timers) if timers else None,
        'labor':[{k:t[k] for k in ('role','worker_alias','phase','seconds')} for t in timers],
        'case_id':case_id,'evidence_type':'MEASURED' if timers else 'UNKNOWN'}
