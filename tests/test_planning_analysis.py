from copy import deepcopy
import pytest
from knowledge_engine.automation import scenario_costs as costs
from knowledge_engine.automation import adoption as flow
from test_transition_mvp import system
from test_adoption_flow import prepared,choose


def test_quality_adjusted_monthly_economics():
    r=costs.plan_analysis(costs.PRESETS['hybrid'],costs.PLAN_PRESETS['hybrid'])
    assert r['manual_expected_minutes']==pytest.approx(30.1)
    assert r['assisted_expected_minutes']==pytest.approx(10.32)
    assert r['monthly_manual_krw']==pytest.approx(301000)
    assert r['monthly_assisted_krw']==pytest.approx(125200)
    assert r['monthly_net_krw']==pytest.approx(175800)
    assert r['first_year_net_krw']==pytest.approx(2009600)
    assert r['payback_months']==pytest.approx(100000/175800)
    assert r['final_accuracy'] is None and not r['company_observation']


@pytest.mark.parametrize('key,value',[('monthly_volume',-1),('monthly_volume',1.5),('monthly_volume',True),
    ('initial_cost_krw',float('nan')),('maintenance_krw',float('inf')),('assisted_pass_percent',101),
    ('required_pass_percent',-1),('manual_rework_minutes',-1),('monthly_volume',1e308)])
def test_invalid_planning(key,value):
    plan=deepcopy(costs.PLAN_PRESETS['hybrid']);plan[key]=value
    with pytest.raises(ValueError):costs.plan_analysis(costs.PRESETS['hybrid'],plan)


def test_payback_zero_loss_and_no_initial_investment():
    plan=deepcopy(costs.PLAN_PRESETS['hybrid']);plan['monthly_volume']=0
    r=costs.plan_analysis(costs.PRESETS['hybrid'],plan)
    assert r['payback_months'] is None and r['monthly_net_krw']==-10000
    plan.update(monthly_volume=20,maintenance_krw=185800)
    r=costs.plan_analysis(costs.PRESETS['hybrid'],plan)
    assert r['payback_months'] is None and r['monthly_net_krw']==pytest.approx(0)
    plan.update(maintenance_krw=0,initial_cost_krw=0)
    assert costs.plan_analysis(costs.PRESETS['hybrid'],plan)['payback_months']==0


@pytest.mark.parametrize('key,mode',[('human_favored','HUMAN_ONLY'),('automation_favored','EXPAND_CANDIDATE'),('hybrid','PARTIAL_AUTOMATION')])
def test_three_final_recommendations(key,mode):
    s=flow.SCENARIOS[key]
    assert costs.verdict(s,True,True)['mode']==mode
    assert costs.verdict(s,False,True)['mode']=='HUMAN_ONLY'
    assert costs.verdict(s,True,False)['mode']=='HOLD'


def test_quality_and_cost_can_block_positive_base_savings():
    s=deepcopy(flow.SCENARIOS['automation_favored'])
    s['planning']['assisted_pass_percent']=80
    assert costs.verdict(s,True)['mode']=='HUMAN_ONLY'
    s['planning'].update(assisted_pass_percent=99,maintenance_krw=1e6)
    assert costs.verdict(s,True)['mode']=='HUMAN_ONLY'


def test_saved_planning_invalidates_old_review_and_pins_old_report(system):
    repo,tid=prepared(system);a=flow.evaluate(repo,'fixture',tid);decision=choose(repo,a)
    trial=flow.execute_selected(repo,decision['id']);report=flow.trial_report(repo,trial['id'])
    assert report['final_recommendation']['mode']=='PARTIAL_AUTOMATION'
    assert report['expected_effect']['plan_analysis']['monthly_net_krw']==pytest.approx(175800)
    assert report['human_remaining']
    html=flow.report_html(report)
    assert '最終' not in html and '最終' not in str(report)
    assert '175,800원' in html and '사람이 계속 맡을 일' in html and '월간 경제성' in html
    plan=deepcopy(costs.PLAN_PRESETS['hybrid']);plan['assisted_pass_percent']=70
    flow.select_scenario(repo,'fixture',tid,'hybrid',plan)
    with pytest.raises(ValueError):flow.execute_selected(repo,decision['id'])
    old=flow.trial_report(repo,trial['id'])
    assert old['historical_selection'] and old['expected_effect']==report['expected_effect']
    assert not repo.list('fixture','measurement_records')


def test_first_year_loss_limits_expansion():
    scenario=deepcopy(flow.SCENARIOS['automation_favored'])
    scenario['planning']['initial_cost_krw']=10000000
    result=costs.verdict(scenario,True,True)
    assert result['mode']=='PARTIAL_AUTOMATION'
    assert any('첫해' in reason for reason in result['reasons'])
