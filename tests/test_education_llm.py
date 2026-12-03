from copy import deepcopy
import json
from types import SimpleNamespace
import pytest
from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.education_agent import SESSIONS,execute,history
from knowledge_engine.education_llm import (NoticeDraft,DraftSection,generate_draft,publish_draft,list_drafts,
    draft_errors,draft_messages,facts,save_draft)
from knowledge_engine.providers import BudgetStop,ProcessingDenied,OpenAIProvider
from api_registry import APIRegistry
from test_education_agent import source_documents


@pytest.fixture
def context(tmp_path,monkeypatch):
    settings=Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'outputs'),'ALLOW_EXTERNAL_LLM_PROCESSING':'true','LLM_ANALYSIS_MODEL':'test-model'})
    store=Store(settings,'llm_test')
    for doc in source_documents():store.put(doc)
    store.save_run({'root_url':'https://example.com','tasks':[]})
    calls=[];variant={'mode':'valid'}
    class Provider:
        def __init__(self,settings,proxy,state):self.proxy,self.state=proxy,state
        def structured_generate(self,messages,schema,**kwargs):
            calls.append((messages,schema,kwargs));data=json.loads(messages[1]['content'])
            self.proxy.event('api_attempt',{'reserved_cost_usd':.08})
            if variant['mode']=='failure':raise TimeoutError('do-not-display-secret')
            result=NoticeDraft(session_id=data['session_id'],title='실습 준비 및 제출 안내',
                introduction='아래 준비물과 제출 지침을 확인해 주세요.',
                sections=[DraftSection(field=key,fact_ids=[identity for identity,fact in data['facts'].items() if fact['field']==key])
                    for key in ('date','schedule','preparation','practice','submission')],
                closing='확인이 필요한 사항은 교육 담당자에게 문의해 주세요.')
            if variant['mode']=='wrong_session':result.session_id=SESSIONS[1]
            if variant['mode']=='missing':result.sections.pop()
            if variant['mode']=='foreign':result.sections[0].fact_ids=['practice:0']
            if variant['mode']=='digits':result.introduction='오후 3시 시작합니다'
            if variant['mode']=='url':result.closing='https://example.com/fake를 방문하세요'
            if variant['mode']=='duplicate':result.sections[0].fact_ids*=2
            self.state['usage']={'calls':1,'estimated_cost_usd':.002}
            self.proxy.save_run(self.state)
            self.proxy.event('api_usage',{'input_tokens':100,'output_tokens':50,'estimated_cost_usd':.002})
            return result
    monkeypatch.setattr(APIRegistry,'llm',lambda settings,proxy,state:Provider(settings,proxy,state))
    yield store,calls,variant
    store.db.close()


def test_rendering_does_not_call_model_and_explicit_generation_is_required(context):
    store,calls,_=context
    with pytest.raises(ProcessingDenied):generate_draft(store,SESSIONS[0],team_schedule=True)
    assert calls==[] and list_drafts(store)==[]
    held=generate_draft(store,SESSIONS[0],allow_api=False)
    assert held['status']=='HELD' and held['api']['calls']==0 and calls==[]


def test_valid_draft_records_usage_without_overwriting_parent_and_reuses_cache(context):
    store,calls,_=context;before=deepcopy(store.load_run())
    draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert draft['status']=='REVIEW_REQUIRED' and draft['api']['calls']==1 and draft['api']['cost_usd']==.002
    assert '2026-05-14T10:00:00+09:00' in draft['body'] and 'Fork' in draft['body']
    assert store.load_run()==before
    assert store.db.execute('SELECT count(*) FROM education_llm_usage_state').fetchone()[0]==1
    reused=generate_draft(store,SESSIONS[0],team_schedule=True)
    assert reused['draft_id']==draft['draft_id'] and reused['cache_reused'] and len(calls)==1
    assert history(store)[1]==[]


@pytest.mark.parametrize('mode',['wrong_session','missing','foreign','digits','url','duplicate'])
def test_unsupported_or_omitted_facts_and_new_numeric_claims_are_held(context,mode):
    store,_,variant=context;variant['mode']=mode
    draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert draft['status']=='HELD' and draft['body'] is None and draft['reasons']
    with pytest.raises(ValueError):publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    assert not history(store)[1]


def test_private_evidence_and_external_processing_denial_do_not_reach_provider(context):
    store,calls,_=context
    store.s.values['ALLOW_EXTERNAL_LLM_PROCESSING']='false'
    with pytest.raises(ProcessingDenied):generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    store.s.values['ALLOW_EXTERNAL_LLM_PROCESSING']='true'
    doc=source_documents()[0];doc.metadata['public']=False;store.put(doc)
    assert generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)['status']=='HELD'
    assert calls==[]


def test_original_budget_checkpoint_cannot_be_bypassed(context):
    store,calls,_=context;state=store.load_run();state['budget_block']={'approved_limits':{'MAX_API_COST_USD_PER_RUN':15}}
    store.save_run(state)
    with pytest.raises(BudgetStop):generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert calls==[]


def test_real_provider_stops_at_original_call_limit_before_network(context,tmp_path,monkeypatch):
    store,_,_=context
    price=tmp_path/'prices.json';price.write_text(json.dumps({'models':{'test-model':{'input':1,'output':2,
        'verified_at':'2026-11-30','source_url':'https://example.com/test-price'}}}),encoding='utf-8')
    store.s.values.update({'MODEL_PRICING_PATH':str(price),'MAX_LLM_CALLS_PER_RUN':0,'OPENAI_API_KEY':'test-only-key'})
    sent=[]
    def factory(settings,proxy,state):
        provider=OpenAIProvider(settings,proxy,state)
        monkeypatch.setattr(provider.client.responses,'create',lambda **kwargs:sent.append(kwargs) or (_ for _ in ()).throw(AssertionError('network forbidden')))
        return provider
    monkeypatch.setattr(APIRegistry,'llm',factory)
    draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert draft['status']=='FAILED' and draft['api']['calls']==0 and sent==[]


def test_failed_attempt_keeps_unknown_cost_and_reservation_without_error_details(context):
    store,_,variant=context;variant['mode']='failure'
    draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert draft['status']=='FAILED' and draft['api']['cost_usd'] is None and draft['api']['reserved_cost_usd']==.08
    assert 'do-not-display-secret' not in json.dumps(draft)


def test_review_required_publication_and_generation_usage_reference(context):
    store,_,_=context;draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    with pytest.raises(ValueError):publish_draft(store,draft['draft_id'],'검토자')
    result=publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    assert result['status']=='READY' and result['generator']=='existing_llm' and result['draft_id']==draft['draft_id']
    assert result['api']['calls']==0 and result['generation_api']['cost_usd']==.002
    assert result['human_interventions'][0]['reviewer']=='검토자'
    assert result['human_interventions'][0]['active_seconds'] is None
    assert '[LLM 초안 검토 후 로컬 게시]' in history(store)[1][0]['body']
    assert list_drafts(store)[0]['status']=='PUBLISHED'
    other=Store(store.s,'other_run')
    try:
        with pytest.raises(ValueError):publish_draft(other,draft['draft_id'],'검토자',confirmed=True)
    finally:other.db.close()


def test_existing_notice_is_not_overwritten_and_valid_draft_is_reusable(context):
    store,calls,_=context;execute(store,SESSIONS[0],team_schedule=True);before=deepcopy(history(store)[1])
    draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    result=publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    assert result['status']=='HELD' and history(store)[1]==before
    assert list_drafts(store)[0]['status']=='PUBLISH_HELD'
    assert generate_draft(store,SESSIONS[0],team_schedule=True)['draft_id']==draft['draft_id'] and len(calls)==1


def test_changed_input_and_tampered_draft_cannot_publish(context):
    store,_,_=context;draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    doc=source_documents()[0];doc.segments[0].text=doc.segments[0].text.replace('노트북','노트북 두 대');store.put(doc)
    result=publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    assert result['status']=='HELD' and not history(store)[1]
    fresh=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    fresh['body']+='tampered';save_draft(store,fresh)
    assert publish_draft(store,fresh['draft_id'],'검토자',confirmed=True)['status']=='HELD'


def test_original_streamlit_can_generate_review_and_publish_with_offline_provider(context,monkeypatch):
    from streamlit.testing.v1 import AppTest
    import frontend.simple_app as ui
    store,calls,_=context;state=store.load_run();state['tasks']=[{'task_id':'task_c5b4fb62c1c4235d',
        'task_name':{'value':'사내 AI 정기 교육 및 실습 운영','status':'FACT'},'department_name':'교육·지식관리부'}];store.save_run(state)
    monkeypatch.setattr(ui,'Settings',lambda:store.s);monkeypatch.setattr(ui,'read_job',lambda settings:{})
    app=AppTest.from_file('frontend/app.py',default_timeout=30).run()
    app.button(key='open_education_lab').click().run()
    assert not app.exception and calls==[]
    app.button(key='llm_generate').click().run()
    assert not app.exception and len(calls)==1
    draft=list_drafts(store)[0];identity=draft['draft_id']
    app.text_input(key='llm_reviewer_'+identity).set_value('오프라인 테스트 검토자')
    app.checkbox(key='llm_confirm_'+identity).check()
    next(button for button in app.button if button.label=='검토한 초안을 로컬 게시').click().run()
    assert not app.exception and list_drafts(store)[0]['status']=='PUBLISHED'


def test_same_parent_lock_prevents_concurrent_paid_requests(context):
    from knowledge_engine.run_lock import RunLock,RunBusy
    store,calls,_=context
    lock=RunLock(store.s.path('DATA_DIR','./data')/'locks'/(store.run_id+'.lock')).acquire()
    try:
        with pytest.raises(RunBusy):generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
        assert calls==[]
    finally:lock.release()


def test_explicit_retry_after_rejected_output_changes_prompt_without_automatic_retries(context):
    store,calls,variant=context;variant['mode']='digits'
    first=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert first['status']=='HELD' and len(calls)==1
    variant['mode']='valid'
    second=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert second['status']=='REVIEW_REQUIRED' and len(calls)==2
    assert '직전 초안 검증 실패' in calls[1][0][-1]['content']
    assert calls[0][0]!=calls[1][0]


def test_user_rejection_saves_feedback_without_call_and_explicit_regeneration_uses_it(context):
    from knowledge_engine.education_llm import reject_draft
    store,calls,_=context;draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    rejected=reject_draft(store,draft['draft_id'],'검토자','공식 일정처럼 표현하지 말고 시연 안내로 설명해 주세요')
    assert rejected['status']=='REJECTED' and len(calls)==1
    with pytest.raises(ValueError):publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    fresh=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    assert fresh['draft_id']!=draft['draft_id'] and len(calls)==2
    assert '시연 안내' in calls[-1][0][-1]['content']


def test_published_draft_cannot_be_rejected_or_mutated(context):
    from knowledge_engine.education_llm import reject_draft
    store,_,_=context;draft=generate_draft(store,SESSIONS[0],team_schedule=True,allow_api=True)
    publish_draft(store,draft['draft_id'],'검토자',confirmed=True)
    before=deepcopy(history(store)[1])
    with pytest.raises(ValueError):reject_draft(store,draft['draft_id'],'검토자','변경')
    assert history(store)[1]==before
