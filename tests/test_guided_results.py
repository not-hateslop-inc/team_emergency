"""Definitive operating decisions and non-programmer UI, using only isolated fixture data."""
import json
from copy import deepcopy
from pathlib import Path
import pytest
from test_transition_mvp import system
from knowledge_engine.automation.operational import (evaluate_task,company_documents,complete_company,
    comparison_rows,assessment_rows,export_report,policy,score_components,verify_output)
from knowledge_engine.automation.snapshots import sync
from knowledge_engine.automation.repository import signature


def support_library(repo,state):
    state=deepcopy(state)
    signal=state['analyses']['chunk']['result']['task_signals'][0]
    signal['activity']['value']='교육 자료 분류와 점검'
    signal['activity']['evidence'][0]['quote']='교육 자료 분류와 점검'
    source=json.loads(repo.db.execute("SELECT value FROM sources WHERE id='source'").fetchone()[0])
    source['segments'][0]['text']='Recorded work\n교육 자료 분류와 점검'
    source['normalized_content']=source['raw_content']=source['segments'][0]['text'];source['content_hash']=signature(source['raw_content'])
    with repo.db:
        repo.db.execute('UPDATE runs SET value=? WHERE id=?',(json.dumps(state),'fixture'))
        repo.db.execute("UPDATE sources SET value=? WHERE id='source'",(json.dumps(source),))
    return sync(repo,'fixture')[0]


def test_every_task_gets_concrete_x_score_and_human_mode_even_without_supported_activity(system):
    repo,snapshot,_=system;report=complete_company(repo,'fixture');assessment=assessment_rows(repo,report)[0]['payload'];c=comparison_rows(repo,report)[0]['payload']
    assert assessment['decision']=='X' and isinstance(assessment['score'],(int,float))
    assert assessment['reason'] and assessment['human_remaining']
    assert c['final_mode']=='HUMAN_ONLY' and c['human_analysis']['procedure_steps']>0
    assert not any(report['payload']['missing_results'].values())
    assert report['payload']['execution_count']==0
    assert report['payload']['fte_saving'] is None


def test_actual_safe_activity_is_selected_executed_checked_and_reported(system):
    repo,snapshot,state=system;snapshot=support_library(repo,state)
    first=complete_company(repo,'fixture');a=assessment_rows(repo,first)[0]['payload'];c=comparison_rows(repo,first)[0]['payload']
    assert a['decision']=='X' and a['partial_decision']=='O'
    assert a['activities'][0]['decision']=='O' and a['prototype_targets']
    assert first['payload']['execution_count']>=1 and first['payload']['validated_execution_count']==first['payload']['execution_count']
    assert c['final_mode']=='PARTIAL_AUTOMATION' and c['ai_seconds']>0
    assert c['labor_saving_percent'] is None and c['api_cost_usd']==0
    assert c['human_analysis']['source_count']>0
    second=complete_company(repo,'fixture')
    assert second['id']==first['id']
    assert comparison_rows(repo,second)[0]['payload']['execution_ids']==c['execution_ids']
    third=complete_company(repo,'fixture',force_task_ids={a['task_id']})
    assert comparison_rows(repo,third)[0]['payload']['execution_ids']!=c['execution_ids']


def test_no_valid_exact_citation_cannot_create_o_activity(system):
    repo,snapshot,state=system;snapshot=support_library(repo,state)
    row=repo.get(snapshot['payload']['activity_records'][0]);payload=row['payload'];payload['signal']['activity']['evidence'][0]['quote']='Invented quote'
    with repo.db:repo.db.execute('UPDATE extension_records SET payload=? WHERE id=?',(json.dumps(payload),row['id']))
    result=evaluate_task(repo,snapshot,company_documents(repo,'fixture'))
    assert result['partial_decision']=='X' and not result['prototype_targets']


def test_reference_duration_is_not_human_labor_or_false_saving(system):
    repo,snapshot,state=system;snapshot=support_library(repo,state)
    report=complete_company(repo,'fixture');c=comparison_rows(repo,report)[0]['payload']
    assert c['human_analysis']['labor_seconds'] is None
    assert c['labor_saving_percent'] is None and c['cost_saving_percent'] is None
    assert report['payload']['cash_saving'] is None


def test_operating_weights_are_real_calculation_and_bounds():
    settings=policy();components={k:{'lower':5,'upper':5} for k in settings['weights']}
    assert score_components(components,settings)['lower']==100
    components['economics']={'lower':0,'upper':5}
    result=score_components(components,settings)
    assert result['lower']==90 and result['upper']==100


def test_output_checks_reject_invented_source_and_missing_inventory():
    d={'source':{'segments':[{'location':'one','text':'Actual words'}]}}
    assert not verify_output('library',{'inventory':[]},d,['source'])['passed']
    output={'records':[{'source_id':'source','location':'one','quote':'Invented'}]}
    assert not verify_output('handover',output,d,['source'])['passed']


def test_record_tools_extract_actual_quotes_and_never_print_secret_values():
    from knowledge_engine.automation.record_tools import records_review,code_policy_audit
    context={'task':{'task_name':{'value':'홍보 문안 작성'}},'documents':[{'source_id':'s','title':'기록','platform':'github',
        'segments':[{'location':'line1','text':'후속 조치: 담당자가 인수인계 자료를 전달한다. 미완료\napi_key="sk-0123456789abcdefghijklmnopqrstuvwxyz"'}]}]}
    result=records_review({'kind':'handover'},context)
    assert result['records'][0]['quote'] in context['documents'][0]['segments'][0]['text']
    code=code_policy_audit({},context)
    assert code['finding_count']>0 and 'sk-012345' not in json.dumps(code)
    from knowledge_engine.automation.workflow import mask
    from config import Settings
    assert 'sk-012345' not in json.dumps(mask(result,Settings()))


def test_human_friendly_export_contains_all_work_without_internal_records(system):
    repo,_,_=system;report=complete_company(repo,'fixture');data=export_report(repo,report,'html').decode()
    assert '<table>' in data and '기업 AI 전환 분석 결과' in data
    assert '교육 자료실' in data and 'extension_records' not in data
    assert export_report(repo,report,'csv').startswith(b'\xef\xbb\xbf')


def test_redaction_preserves_nested_text_quotes_urls_and_windows_paths():
    from config import Settings
    from knowledge_engine.automation.workflow import mask
    value={'draft':'API key 안내 \\n "quoted" https://example.com/?key=private-key\nC:\\source\\work',
        'records':[{'quote':'Bearer "masked-token" and actual note','source_id':'source'}]}
    result=mask(value,Settings())
    assert result['records'][0]['source_id']=='source'
    assert 'private-key' not in result['draft']
    assert isinstance(json.loads(json.dumps(result)),dict)


def test_finance_checks_ids_formats_and_independently_recalculates_totals():
    from knowledge_engine.automation.tools import finance_audit
    docs={'s':{'source_id':'s','platform':'google_sheets','sheet_values':{'거래내역':[
        ['거래 ID','금액','분류'],['T-1',10,'지출'],['T-1',20,'지출'],[None,'bad','지출']]}}}
    context={'documents':list(docs.values())};output=finance_audit({'source_ids':['s']},context)
    types={f['type'] for f in output['findings']}
    assert {'DUPLICATE_RECORD_ID','MISSING_RECORD_ID','AMOUNT_FORMAT_REVIEW'}<=types
    docs['s']['raw_content']=json.dumps({'values':docs['s']['sheet_values']})
    assert verify_output('finance',output,docs,['s'])['passed']
    output['tables'][0]['column_sums']['금액']='999'
    assert not verify_output('finance',output,docs,['s'])['passed']


def test_workspace_labels_and_screens_need_no_code_or_json_entry(system,monkeypatch):
    from streamlit.testing.v1 import AppTest
    from frontend.automation_workspace import PAGES
    repo,_,_=system;complete_company(repo,'fixture')
    monkeypatch.setenv('SQLITE_PATH',str(repo.settings.path('SQLITE_PATH','')))
    monkeypatch.setenv('DATA_DIR',str(repo.settings.path('DATA_DIR','')))
    app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=30).run()
    assert {'데이터 수집','정의된 업무 보기','평가 보기','실행 범위 보기','비교 보기'} <= {b.label for b in app.button}
    assert not app.tabs
    assert not any(label[:1].isdigit() for label in PAGES)
    for page in PAGES[1:]:
        app.radio(key='company_workspace_page').set_value(page).run()
        assert not app.exception and not app.error,page
        assert len(app.text_area)==0 and len(app.text_input)==0 and len(app.json)==0
        assert not any('JSON' in str(item.value) or '미확인' in str(item.value) for item in app.markdown)
