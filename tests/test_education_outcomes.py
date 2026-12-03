from copy import deepcopy
import json
import pytest
from knowledge_engine.education_outcomes import generation_ledger,task_cost_summary,outcome_summary,report_html,display_number
from knowledge_engine.education_agent import execute,SESSIONS,save_measurement,TASK_ID
from knowledge_engine.education_reporting import comparison,save_report
from test_education_reporting import report_store,observed


def event(kind,identity=None,**values):
    return {'kind':kind,'value':{'purpose':'education_notice_draft',**({'attempt_id':identity} if identity else {}),**values}}


def test_cost_ledger_deduplicates_requests_and_excludes_other_purposes():
    attempts=[event('api_attempt','one',education_draft_id='d1',reserved_cost_usd=.1),
        event('api_usage','one',education_draft_id='d1',estimated_cost_usd=.02),
        event('api_usage','one',education_draft_id='d1',estimated_cost_usd=.02),
        {'kind':'api_usage','value':{'purpose':'document_analysis','estimated_cost_usd':500}}]
    result=generation_ledger(attempts)
    assert result['requests']==1 and result['total_cost_usd']==.02
    assert result['reserved_cost_usd']==.1 and result['unknown_requests']==0


def test_failures_or_orphan_attempts_remain_unknown_not_zero():
    result=generation_ledger([event('api_attempt','failure',reserved_cost_usd=.1),event('api_error','failure'),
        event('api_attempt','success',reserved_cost_usd=.2),event('api_usage','success',estimated_cost_usd=.03)])
    assert result['requests']==2 and result['known_cost_usd']==.03
    assert result['total_cost_usd'] is None and result['unknown_requests']==1
    assert result['reserved_cost_usd']==pytest.approx(.3)


def test_out_of_order_responses_and_legacy_errors_do_not_mix_requests():
    modern=generation_ledger([event('api_attempt','a',reserved_cost_usd=.1),event('api_attempt','b',reserved_cost_usd=.2),
        event('api_usage','b',estimated_cost_usd=.02),event('api_usage','a',estimated_cost_usd=.01)])
    assert modern['requests']==2 and modern['total_cost_usd']==.03
    legacy=generation_ledger([event('api_attempt',education_draft_id='old',reserved_cost_usd=.1),
        event('api_error',education_draft_id='old'),event('api_attempt',education_draft_id='new',reserved_cost_usd=.2),
        event('api_usage',education_draft_id='new',estimated_cost_usd=.03)])
    assert legacy['items'][0]['cost_usd'] is None
    assert legacy['items'][1]['draft_id']=='new' and legacy['items'][1]['cost_usd']==.03


@pytest.mark.parametrize('cost',[None,-1,float('nan'),True])
def test_invalid_cost_values_are_not_reported_as_known(cost):
    result=generation_ledger([event('api_attempt','a',reserved_cost_usd=.1),event('api_usage','a',estimated_cost_usd=cost)])
    assert result['total_cost_usd'] is None and result['unknown_requests']==1


def test_conflicting_duplicate_request_id_is_not_a_confirmed_amount():
    result=generation_ledger([event('api_attempt','a',reserved_cost_usd=.1),
        event('api_usage','a',estimated_cost_usd=.01),event('api_usage','a',estimated_cost_usd=.02)])
    assert result['requests']==1 and result['total_cost_usd'] is None and result['items'][0]['conflict']


def test_source_ledger_ignores_repeated_generation_references_and_captures_unsaved_drafts(report_store):
    store=report_store;record=execute(store,SESSIONS[0],demo=True)
    reused=execute(store,SESSIONS[0],demo=True)
    for item in (record,reused):
        item.update(draft_id='d1',generation_api={'calls':1,'cost_usd':999})
        with store.db:store.db.execute('UPDATE education_executions SET value=? WHERE execution_id=?',
            (json.dumps(item),item['execution_id']))
    for row in [event('api_attempt','one',education_draft_id='d1',reserved_cost_usd=.1),
                event('api_usage','one',education_draft_id='d1',estimated_cost_usd=.02),
                event('api_attempt','orphan',education_draft_id='not-saved',reserved_cost_usd=.2)]:
        store.event(row['kind'],row['value'])
    value=task_cost_summary(store)
    assert value['requests']==2 and value['known_cost_usd']==.02 and value['total_cost_usd'] is None
    assert value['publication']['executions']==2 and value['publication']['known_cost_usd']==0


def test_summary_separates_observation_and_input_assumptions_and_flags_quality(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    record['demo']=False;record['input_snapshot']['team_schedule']=True
    observation=observed(report_store,record,correct_items=7)
    result=comparison(record,observation);summary=result['outcome_summary']
    assert summary['input_basis']=='저장 자료 + 팀 시연시간'
    assert '사용자 입력' in summary['observation_basis'] and summary['code']=='QUALITY_REGRESSION'
    assert summary['adoption_decision']=='확인 필요' and summary['headcount_reduction'] is None


def test_missing_data_is_partial_and_unknown_or_reused_results_are_pending(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    partial=save_measurement(report_store,record['execution_id'],{'manual_seconds':60,'ai_human_seconds':10},
        '관측',scope='동일 범위',same_scope_confirmed=True)
    result=comparison(record,partial)
    assert result['outcome_summary']['code']=='PARTIAL'
    assert '동일 범위 원화 총비용 비교' in result['outcome_summary']['missing']
    assert comparison(record)['outcome_summary']['code']=='WAITING'
    full=observed(report_store,record)
    assert comparison({**record,'reused_post':True},full)['outcome_summary']['code']=='WAITING'
    assert comparison(record,{**full,'kind':'synthetic_example'})['demo']


def test_summary_flags_increased_effort_and_learning_effect_without_adoption_score(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    observation=observed(report_store,record,manual_seconds=60,ai_human_seconds=120,
                         manual_correct_items=9,correct_items=9,manual_handled_exceptions=3,ai_handled_exceptions=3)
    observation['prior_viewed_automated_notice']=True
    summary=comparison(record,observation)['outcome_summary']
    assert summary['code']=='HIGHER_EFFORT_OR_COST'
    assert any('학습 효과' in text for text in summary['limitations'])
    assert any('증가' in text for text in summary['findings'])


def test_report_snapshot_and_html_are_safe_and_preserve_old_reports(report_store):
    record=execute(report_store,SESSIONS[0],demo=True);observation=observed(report_store,record)
    saved=save_report(report_store,record['execution_id'],observation['measurement_id'],30,1600)
    assert saved['outcome_summary'] and saved['linked_api_cost'] and saved['task_api_cost_snapshot']
    changed=deepcopy(saved);changed['measurement_snapshot']['note']='<script>alert(1)</script>'
    changed['execution_snapshot']['input_snapshot']['fields']['date'][0]['evidence'][0]['url']='javascript:alert(1)'
    html=report_html(changed)
    assert '<script>' not in html and '&lt;script&gt;' in html and 'href="javascript:' not in html
    assert '실제 감축 인원' in html and '원화 총비용' in html and '합성 입력' in html
    old=deepcopy(saved)
    for field in ('outcome_summary','linked_api_cost','task_api_cost_snapshot'):old.pop(field)
    before=deepcopy(old);assert '저장 당시 전체 API 집계 없음' in report_html(old)
    assert old==before


def test_tiny_nonzero_cost_is_not_rounded_to_zero():
    assert display_number(.000003,' USD')!='0 USD'
    assert display_number(None)=='미측정'
    assert display_number(0)=='0'


def test_original_app_exposes_outcome_and_html_download(report_store,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    state=report_store.load_run();state['tasks']=[{'task_id':TASK_ID,'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},'department_name':'교육·지식관리부'}]
    report_store.save_run(state)
    record=execute(report_store,SESSIONS[0],demo=True);observation=observed(report_store,record)
    save_report(report_store,record['execution_id'],observation['measurement_id'])
    monkeypatch.setattr(ui,'Settings',lambda:report_store.s);monkeypatch.setattr(ui,'read_job',lambda settings:{})
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception
    assert any('교육 자동화 API 비용 원장' in exp.label for exp in app.expander)
    assert any('이번 관측 요약' in value.value for value in app.markdown)
    assert any('HTML 보고서' in value.proto.label for value in app.get('download_button'))


def test_unmeasured_publication_cost_keeps_combined_total_unknown(report_store):
    record=execute(report_store,SESSIONS[0],demo=True);record['api']['cost_usd']=None
    with report_store.db:report_store.db.execute('UPDATE education_executions SET value=? WHERE execution_id=?',
        (json.dumps(record),record['execution_id']))
    result=task_cost_summary(report_store)
    assert result['total_cost_usd']==0
    assert result['publication']['unknown_executions']==1
    assert result['combined']['total_cost_usd'] is None and result['combined']['unknown_items']==1


def test_zero_changes_are_not_called_improvement_and_fully_known_gain_is_one_observation(report_store):
    record=execute(report_store,SESSIONS[0],demo=True)
    same=observed(report_store,record,manual_seconds=120,ai_human_seconds=120,
        manual_cost_krw=400,ai_cost_krw=400,manual_correct_items=9,correct_items=9,
        manual_handled_exceptions=3,ai_handled_exceptions=3)
    assert comparison(record,same)['outcome_summary']['code']=='NO_CHANGE'
    improved=observed(report_store,record)
    summary=comparison(record,improved)['outcome_summary']
    assert summary['code']=='OBSERVED_IMPROVEMENT' and summary['adoption_decision']=='확인 필요'
