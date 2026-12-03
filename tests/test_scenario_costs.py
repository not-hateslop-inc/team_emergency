from copy import deepcopy
import pytest
from knowledge_engine.automation import scenario_costs as costs
from knowledge_engine.automation import adoption as flow
from test_transition_mvp import system
from test_adoption_flow import prepared,choose


@pytest.mark.parametrize('key,manual,assisted,manual_cost,ai_cost',[
    ('human_favored',15,20,7500,10600),
    ('automation_favored',45,3,22500,1900),
    ('hybrid',30,10,15000,5600)])
def test_full_presets(key,manual,assisted,manual_cost,ai_cost):
    s=flow.SCENARIOS[key];r=costs.calculate(s['assumptions'])
    assert (r['manual_minutes'],r['assisted_minutes'])==(manual,assisted)
    assert (r['manual_total_krw'],r['assisted_total_krw'])==(manual_cost,ai_cost)
    assert r['difference_krw']==manual_cost-ai_cost
    assert not r['company_observation'] and r['basis']=='SIMULATED'
    assert (s['manual_minutes'],s['assisted_minutes'])==(manual,assisted)
    assert len(costs.settings_rows(s['assumptions']))==10


@pytest.mark.parametrize('value',[-1,True,float('nan'),float('inf'),1e308])
def test_invalid_costs(value):
    values=deepcopy(costs.PRESETS['hybrid']);values['hourly_krw']=value
    with pytest.raises(ValueError):costs.calculate(values)


def test_zero_and_tradeoffs():
    values={k:0 for k in costs.LABELS};r=costs.calculate(values)
    assert r['time_difference_percent'] is None and r['cost_difference_percent'] is None
    assert '같습니다' in costs.conclusion(r)
    values.update(manual_process=10,assisted_review=5,api_krw=500)
    r=costs.calculate(values)
    assert r['difference_minutes']==5 and r['difference_krw']==-500
    assert '엇갈리거나' in costs.conclusion(r)
    del values['api_krw']
    with pytest.raises(ValueError):costs.calculate(values)


def test_report_pins_full_assumptions_without_writing_measurements(system):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    trial=flow.execute_selected(repo,decision['id']);report=flow.trial_report(repo,trial['id'])
    assert report['simulation']['difference_krw']==9400
    assert report['expected_effect']['assumptions']['assisted_review']==6
    html=flow.report_html(report)
    assert '9,400원' in html and 'API 비용' in html and '30,000원' in html
    assert report['actual_cost_saving'] is None and not repo.list('fixture','measurement_records')
    flow.select_scenario(repo,'fixture',tid,'human_favored')
    assert flow.trial_report(repo,trial['id'])['simulation']==report['simulation']
