from copy import deepcopy
import pytest
from knowledge_engine.benchmarking.illustrative import illustrative_comparison,PRESETS


def arguments():
    return {'task_id':'finance-task','prototype_targets':[{'capability':'finance'}]}, {'executions':[
        {'capability':'finance','validated':True,'status':'SUCCEEDED','seconds':12.5,'source_ids':['sheet1'],'execution_id':'e1'},
        {'capability':'calendar','validated':True,'status':'SUCCEEDED','seconds':100,'source_ids':['other'],'execution_id':'e2'}]}


def test_assumptions_are_separate_from_actual_tool_time_and_never_mutate_inputs():
    a,c=arguments();before=deepcopy((a,c));v=illustrative_comparison(a,c,'finance',[5,20,5],[2,6])
    assert (a,c)==before
    assert v['manual_human_seconds']==1800 and v['assisted_human_seconds']==480
    assert v['assumed_human_seconds_difference']==1320 and v['recorded_tool_seconds']==12.5
    assert v['execution_ids']==['e1'] and v['source_ids']==['sheet1']
    assert not v['human_performed'] and not v['company_observation'] and v['kind']=='SIMULATED_HUMAN_TIME'
    assert v['cost'] is None and v['fte'] is None


@pytest.mark.parametrize('manual,assisted',[([-1,2,3],[1,2]),([True,2,3],[1,2]),([1,2,float('nan')],[1,2]),([1,2,3],[float('inf'),2]),([1,2],[1,2]),([1e307,1e307,1e307],[1,2])])
def test_invalid_assumptions_rejected(manual,assisted):
    a,c=arguments()
    with pytest.raises(ValueError):illustrative_comparison(a,c,'finance',manual,assisted)


def test_unrelated_capability_cannot_expand_scope():
    a,c=arguments()
    with pytest.raises(ValueError):illustrative_comparison(a,c,'calendar',[1,2,3],[1,2])


@pytest.mark.parametrize('change',['failed','unvalidated','missing_time','no_execution'])
def test_tool_time_unknown_if_selected_execution_is_not_complete(change):
    a,c=arguments()
    if change=='failed':c['executions'][0]['status']='FAILED'
    elif change=='unvalidated':c['executions'][0]['validated']=False
    elif change=='missing_time':c['executions'][0]['seconds']=None
    else:c['executions']=[]
    assert illustrative_comparison(a,c,'finance',[5,20,5],[2,6])['recorded_tool_seconds'] is None


def test_negative_assumed_difference_is_kept():
    a,c=arguments();v=illustrative_comparison(a,c,'finance',[1,1,1],[10,10])
    assert v['assumed_human_seconds_difference']==-1020


def test_ui_is_opt_in_and_has_no_database_dependency(tmp_path):
    from streamlit.testing.v1 import AppTest
    a,c=arguments();a['prototype_targets'][0]['label']='회계 기록 검증'
    script=tmp_path/'illustration.py';script.write_text('from frontend.illustrative_comparison import render_illustration\nrender_illustration('+repr(a)+','+repr(c)+')',encoding='utf-8')
    app=AppTest.from_file(str(script)).run(timeout=30)
    assert not app.exception and len(app.number_input)==0
    app.checkbox[0].check().run(timeout=30)
    assert not app.exception and len(app.number_input)==5
    assert any('22분' in r.value for r in app.markdown)
    assert any('실제 절감 효과가 아닙니다' in r.value for r in app.warning)
    app.number_input[4].set_value(40)
    app.button[0].click().run()
    assert any('-12분' in r.value for r in app.markdown)
