from copy import deepcopy
import json
import pytest
from test_education_agent import saved_store,source_documents
from knowledge_engine.education_agent import apply_team_schedule,extract_inputs,execute,history,SESSIONS,validate
from knowledge_engine.education_reporting import readiness,comparison


def test_team_time_is_explicit_keeps_original_and_publishes_once(saved_store):
    source=extract_inputs(saved_store.documents())[SESSIONS[0]];before=deepcopy(source)
    packet=apply_team_schedule(source,saved_store.s)
    assert source==before and packet['source_schedule']==before['fields']['schedule']
    schedule=packet['fields']['schedule'][0]
    assert schedule['value']=='2026-05-14T10:00:00+09:00' and schedule['end']=='2026-05-14T18:00:00+09:00'
    assert schedule['origin']=='team_setting' and '공식 시각 아님' in schedule['evidence'][0]['title']
    assert readiness(source)['satisfied']==4 and readiness(packet)['satisfied']==5
    assert not validate(packet,packet)
    first=execute(saved_store,SESSIONS[0],team_schedule=True)
    second=execute(saved_store,SESSIONS[0],team_schedule=True)
    assert first['status']=='READY' and first['post_id']==second['post_id']
    post=history(saved_store)[1][0]
    assert '[팀 설정 시연시간 적용]' in post['body'] and '10:00:00+09:00' in post['body']
    assert comparison(first)['demo']
    assert execute(saved_store,SESSIONS[0])['status']=='HELD'


def test_team_policy_never_replaces_official_timed_schedule(saved_store):
    for doc in source_documents(True):saved_store.put(doc)
    source=extract_inputs(saved_store.documents())[SESSIONS[0]]
    assert apply_team_schedule(source,saved_store.s)==source
    result=execute(saved_store,SESSIONS[0],team_schedule=True)
    assert result['status']=='READY' and not result['input_snapshot'].get('team_schedule')
    assert result['input_snapshot']['fields']['schedule'][0]['value'].endswith('T14:00:00+09:00')


def test_date_conflict_missing_calendar_and_other_session_are_not_bypassed(saved_store):
    packets=extract_inputs(saved_store.documents());source=packets[SESSIONS[0]]
    missing=deepcopy(source);missing['fields']['schedule']=[]
    assert apply_team_schedule(missing,saved_store.s)==missing
    conflict=deepcopy(source);conflict['fields']['schedule'][0]['end']='2026-05-17'
    assert apply_team_schedule(conflict,saved_store.s)==conflict
    packet=apply_team_schedule(source,saved_store.s)
    packet['fields']['practice']=packets[SESSIONS[1]]['fields']['practice']
    result=execute(saved_store,SESSIONS[0],team_schedule=True,packet=packet)
    assert result['status']=='HELD' and any('다른 회차' in r for r in result['reasons'])


def test_invalid_policy_and_metadata_tampering_fail(saved_store,tmp_path):
    source=extract_inputs(saved_store.documents())[SESSIONS[0]]
    trusted=apply_team_schedule(source,saved_store.s)
    packet=deepcopy(trusted);packet['team_schedule_policy']['basis']='원문 공식 시간'
    assert any('설정' in r for r in validate(packet,trusted))
    policy=dict(trusted['team_schedule_policy'],start='18:00',end='10:00')
    path=tmp_path/'policy.json';path.write_text(json.dumps(policy),encoding='utf-8')
    saved_store.s.values['EDUCATION_OPERATION_PATH']=str(path)
    with pytest.raises(ValueError):apply_team_schedule(source,saved_store.s)
