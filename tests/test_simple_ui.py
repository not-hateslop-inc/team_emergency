from copy import deepcopy
from frontend.task_table import standard_rows,table_html


def test_standard_table_uses_saved_values_hides_links_and_keeps_missing_fields_unknown():
    fact={'value':'Actual work','status':'FACT','evidence':[]}
    task={key:deepcopy(fact) for key in ('task_name','definition_and_purpose','trigger_and_requirements')}
    task.update(task_id='task_real',department_name=None,owner_roles=[],procedure=[fact],deliverables_and_results=[fact],
        related_internal_data_and_policies=[{'value':'[Policy](https://example.com/policy) https://example.com/raw',
            'status':'FACT','evidence':[]}])
    rows=standard_rows(task);values=dict(rows)
    assert len(rows)==14 and values['소요 시간']=='확인 필요' and values['결과물 사용 주체']=='확인 필요'
    assert values['근거 자료']=='Policy' and values['수행 주체']=='확인 필요'
    html=table_html(rows+[('Unsafe','<script>alert(1)</script>')])
    assert 'https://' not in html and '<script>' not in html and '&lt;script&gt;' in html


def test_collection_launcher_reuses_active_job_and_starts_hidden_worker(tmp_path,monkeypatch):
    from config import Settings
    from types import SimpleNamespace
    from knowledge_engine import mvp_jobs
    settings=Settings(overrides={'DATA_DIR':str(tmp_path)});calls=[]
    monkeypatch.setattr(mvp_jobs,'process_running',lambda pid:True)
    monkeypatch.setattr(mvp_jobs.subprocess,'Popen',lambda args,**kwargs:(calls.append((args,kwargs)) or SimpleNamespace(pid=123)))
    first=mvp_jobs.start_collection(settings,'run');second=mvp_jobs.start_collection(settings,'run')
    assert first==second and len(calls)==1
    assert calls[0][0][-2:]==['--run-id','run'] and 'creationflags' in calls[0][1]


def test_collection_workflow_analyzes_only_new_or_changed_sources(tmp_path,monkeypatch):
    from config import Settings
    from types import SimpleNamespace
    from tools import run_mvp
    real_settings=Settings;calls=[];collected=[]
    monkeypatch.setattr(run_mvp,'Settings',lambda overrides=None:real_settings(overrides={
        'DATA_DIR':str(tmp_path),'SQLITE_PATH':str(tmp_path/'db'),**(overrides or {})}))
    def documents():
        docs=[SimpleNamespace(source_id='unchanged',content_hash='same',access_status='FETCHED')]
        if collected:docs.append(SimpleNamespace(source_id='new',content_hash='newhash',access_status='FETCHED'))
        return docs
    monkeypatch.setattr(run_mvp,'Store',lambda *args:SimpleNamespace(documents=documents))
    class FakeEngine:
        def __init__(self,settings,**kwargs):self.settings=settings
        def run(self,command):
            calls.append((command,self.settings.get('INCREMENTAL_SOURCE_IDS',None),self.settings.flag('LOCAL_ONLY')))
            if command=='discover':collected.append(True)
            return {'run_id':'saved','status':'PARTIAL','tasks':[]}
        def close(self):pass
    monkeypatch.setattr(run_mvp,'Engine',FakeEngine)
    monkeypatch.setattr(run_mvp.sys,'argv',['run_mvp.py','--run-id','saved'])
    run_mvp.main()
    assert calls==[('discover',None,False),('analyze',['new'],True)]
