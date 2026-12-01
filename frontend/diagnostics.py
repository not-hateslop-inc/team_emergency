"""Local Streamlit UI backed exclusively by saved runs and real event records."""
from pathlib import Path
import json
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import streamlit as st
from config import Settings, ROOT
from knowledge_engine.storage import Store
from knowledge_engine.security import source_key

st.set_page_config(page_title='Organizational Intelligence',layout='wide')
st.title('Organizational Intelligence')
s=Settings();store=Store(s)
view=st.sidebar.radio('화면',['Root URL & API','Discovery Monitor','Source Inventory','Organization Profile',
    'Department Task Inventory','Task Detail','Knowledge Graph','Validation Report','API Usage'])
runs=[row[0] for row in store.db.execute("SELECT id FROM runs WHERE id NOT LIKE 'doctor_%' AND json_extract(value,'$.root_url') IS NOT NULL AND EXISTS(SELECT 1 FROM sources WHERE sources.run=runs.id) ORDER BY rowid DESC")]
preferred=store.latest()
rid=st.sidebar.selectbox('실행 기록',runs,index=runs.index(preferred) if preferred in runs else 0) if runs else None
state=None;docs=[];pending_snapshot=None
if rid:
    store.run_id=rid;state=store.load_run();docs=store.documents()
    st.sidebar.write('상태:',state.get('status','INITIALIZED'))
    st.sidebar.caption(rid)
    if state.get('status')!='COMPLETED' or state.get('queue'):
        st.warning('접근 가능한 저장 자료에 대한 부분 분석입니다. 미수집 자료·DB 전체 행 수·권한 범위가 남아 있어 회사 전체의 완료 결과로 볼 수 없습니다.')
    if state.get('analysis_scope'):
        scope=state['analysis_scope']
        st.caption(f"분석 범위: Root(0)부터 하위 {scope['max_notion_depth']}단계 · Notion {scope['notion_included']}개 · 원본은 보존됩니다.")
    manifest=s.path('OUTPUT_DIR','./outputs')/'extraction_snapshot.json'
    if manifest.exists():
        active=json.loads(manifest.read_text(encoding='utf-8'))
        if active.get('merge_pending') and active.get('parent_run')==rid:
            pending_snapshot=Store(s,active['snapshot_run']).load_run()
            if pending_snapshot:
                st.info(f"연결된 저장 자료 분석: {pending_snapshot['status']} / {pending_snapshot['phase']} · 업무 {len(pending_snapshot['tasks'])}개 · 검토 {len(pending_snapshot['reviews'])}개. 병합 전까지 아래 본 실행 결과와 구분됩니다.")

if view=='Root URL & API':
    url=st.text_input('Root Notion URL',value=s.get('ROOT_URL'))
    st.write('공개 자료의 외부 AI 분석 허용:',s.flag('ALLOW_EXTERNAL_LLM_PROCESSING'))
    st.caption('인증 정보는 로컬 .env에서 관리합니다. 아래 버튼은 실제 명령을 실행합니다.')
    command=st.selectbox('작업',['analyze','discover','resume','validate','recover','doctor','run','mcp-probe','mcp-auth'])
    headed=st.checkbox('Edge 창 표시',value=True)
    live=st.checkbox('API 실제 연결 검사 (doctor)',value=False)
    synthesis_only=False
    if command=='analyze' and state and state.get('task_groups') and state.get('organization'):
        synthesis_only=st.checkbox('저장된 업무 후보 정의·검토 우선',value=True)
        st.caption('선택하면 새 자료 수집·문서 분석·재분류를 생략합니다. 업무 정의와 검토에는 유료 API를 사용하며, 새 자료는 미분석으로 남습니다.')
    if st.button('실행',disabled=bool(pending_snapshot and command in ('run','resume','analyze'))):
        args=[sys.executable,str(ROOT/'main.py'),command]
        if command not in ('doctor','resume','analyze','validate','recover','mcp-probe','mcp-auth'):args+=['--root-url',url]
        if rid and command in ('resume','analyze','validate','recover','mcp-probe','mcp-auth'):args+=['--run-id',rid]
        if headed:args+=['--headed']
        if live:args+=['--live']
        if synthesis_only:args+=['--synthesis-only']
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        with st.status('실제 명령 실행 중',expanded=True) as status:
            proc=subprocess.Popen(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                text=True,encoding='utf-8',errors='replace',creationflags=creationflags)
            log=st.empty();lines=[]
            for line in proc.stdout:
                lines.append(s.redact(line));log.code(''.join(lines[-30:]))
            proc.wait()
            status.update(label=f'명령 종료 (exit {proc.returncode})',state='complete' if proc.returncode==0 else 'error')
    path=s.path('OUTPUT_DIR','./outputs')/'doctor.json'
    if path.exists():st.dataframe(json.loads(path.read_text(encoding='utf-8'))['results'],width='stretch')
elif not state:
    st.info('저장된 실행이 없습니다. Root URL 화면에서 수집을 실행하세요.')
elif view=='Discovery Monitor':
    c1,c2,c3=st.columns(3)
    c1.metric('발견 자료',len({d.source_id for d in docs}|{source_key(i['url']) for i in state['queue']}))
    c2.metric('수집 성공',sum(d.access_status=='FETCHED' for d in docs))
    c3.metric('대기',len(state['queue']))
    st.write('가시 범위 검증',sum(d.metadata.get('completeness',{}).get('status') in ('VISIBLE_CONTENT_COMPLETE','COMPLETE_VERIFIED') for d in docs),
             ' / 분석 완료',sum(d.analysis_status=='ANALYZED' for d in docs))
    st.write('단계:',state.get('phase'))
    from knowledge_engine.requests_control import RequestController
    from knowledge_engine.connector_status import connector_status
    st.subheader('플랫폼별 연결·수집 상태')
    st.dataframe(connector_status(s,store,RequestController(s,store)),width='stretch')
    st.subheader('실제 요청과 제한')
    st.dataframe(RequestController(s,store).snapshot(),width='stretch')
    st.subheader('AI 의미 탐색')
    st.dataframe(state.get('references',[]),width='stretch')
    with st.expander('실제 도구 실행 로그'):st.json(store.events('semantic_tool')[-50:])
    st.dataframe([{**e,'value':json.dumps(e['value'],ensure_ascii=False)} for e in store.events()[-100:]],width='stretch')
    if st.button('새로고침'):st.rerun()
elif view=='Source Inventory':
    search=st.text_input('제목 검색')
    st.dataframe([{'title':d.title,'url':d.url,'platform':d.platform,'access':d.access_status,
        'processing':d.processing_status,'analysis':d.analysis_status,'segments':len(d.segments)} for d in docs if search in d.title],width='stretch')
elif view=='Organization Profile':
    if state.get('organization'):st.json(state['organization'])
    else:st.info('AI 조직 분석이 아직 실행되지 않았습니다.')
elif view=='Department Task Inventory':
    departments=sorted({t.get('department_name') or '미분류' for t in state['tasks']})
    department=st.selectbox('부서',['전체']+departments)
    filtered=[t for t in state['tasks'] if department=='전체' or (t.get('department_name') or '미분류')==department]
    categories=sorted({t.get('task_category') or '검토 필요' for t in filtered})
    category=st.selectbox('업무 영역',['전체']+categories)
    st.dataframe([{'task_id':t['task_id'],'task':t['task_name']['value'],'department':t.get('department_name'),
        'roles':', '.join(t['owner_roles']),'status':t['operational_status'],
        'category':t.get('task_category'),'review':state.get('reviews',{}).get(t['task_id'],{}).get('verdict','PENDING')}
        for t in filtered if category=='전체' or (t.get('task_category') or '검토 필요')==category],width='stretch')
    with st.expander('업무 수정·통합 후 재정의'):
        st.write('한 업무를 선택하면 수정하고, 여러 업무를 선택하면 공통 목적과 산출물을 기준으로 통합합니다. 이전 정의와 검토는 이력에 보존합니다.')
        chosen=st.multiselect('수정·통합할 업무',[t['task_id'] for t in state['tasks']],
            format_func=lambda key:next(t['task_name']['value'] for t in state['tasks'] if t['task_id']==key))
        instruction=st.text_area('재정의 요청',placeholder='업무를 합칠 이유, 바꿀 범위나 담당 역할을 적어 주세요. 새로운 사실은 원문 근거가 필요합니다.',max_chars=6000)
        st.caption('재정의와 독립 검토는 기존 모델의 유료 API를 사용합니다. 승인된 Run 예산을 확인하고 원문 근거를 검증합니다.')
        if st.button('선택 업무 재정의',disabled=not chosen or not instruction.strip() or bool(pending_snapshot)):
            import uuid
            path=s.path('DATA_DIR','./data')/'revision_requests'/(uuid.uuid4().hex+'.txt')
            path.parent.mkdir(parents=True,exist_ok=True);path.write_text(instruction,encoding='utf-8')
            args=[sys.executable,str(ROOT/'main.py'),'redefine','--run-id',rid,'--task-ids',*chosen,'--instruction-file',str(path)]
            with st.status('업무 재정의·근거 검토 중',expanded=True) as progress:
                proc=subprocess.run(args,cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                st.code(s.redact(proc.stdout+proc.stderr))
                progress.update(label='저장 완료' if proc.returncode==0 else '중단됨: 기존 정의 또는 체크포인트를 확인하세요',state='complete' if proc.returncode==0 else 'error')
            if proc.returncode==0:st.rerun()
elif view=='Task Detail':
    from knowledge_engine.schemas import TASK_FIELDS,TASK_LABELS
    available_tasks=state['tasks']
    draft_path=s.path('OUTPUT_DIR','./outputs')/rid/'task_drafts.json'
    draft_values=json.loads(draft_path.read_text(encoding='utf-8'))['data'] if draft_path.exists() else []
    if draft_values:
        kind=st.radio('정의 유형',['AI 생성·검토 업무','기존 근거 기반 초안'])
        if kind=='기존 근거 기반 초안':
            st.warning('추가 API 호출 없이 기존 분석 사실을 모은 초안입니다. 목적·범위·역할·절차와 의미적 지지를 검증해야 합니다.')
            available_tasks=[item['task'] for item in draft_values]
    if not available_tasks:st.info('생성된 업무 정의서가 없습니다.')
    else:
        task=st.selectbox('업무',available_tasks,format_func=lambda t:t['task_name']['value'])
        review=state.get('reviews',{}).get(task['task_id'])
        deterministic=next((v for v in state.get('evidence_validation',[]) if v['task_id']==task['task_id']),{})
        issues=any(v.get('issues') for v in deterministic.get('fields',{}).values()) or deterministic.get('metadata_issues')
        if not review or review['verdict']!='SUPPORTED' or issues:
            st.warning('검토가 완료되지 않았거나 근거가 부족한 업무 후보입니다. 검증 보고서를 함께 확인하세요.')
        if review:
            with st.expander('독립 검토 결과'):st.json(review)
        with st.expander('담당·승인·검토 역할 및 업무 관계'):
            st.json({key:task.get(key) for key in ('department_name','owner_roles','collaborating_departments',
                'approval_roles','review_roles','parent_task_id','related_task_ids','missing_information','unresolved_conflicts')})
        for i,(field,label) in enumerate(zip(TASK_FIELDS,TASK_LABELS),1):
            st.subheader(f'{i}. {label}')
            facts=task[field] if isinstance(task[field],list) else [task[field]]
            if not facts:st.write('확인 불가 / 자료 부족')
            for fact in facts:
                st.write(fact['value']);st.caption(fact['status'])
                for citation in fact['evidence']:
                    doc=next((d for d in docs if d.source_id==citation['source_id']),None)
                    st.text(citation['quote'])
                    if citation['location'].startswith('computed:'):st.caption('Python으로 원본 시트에서 계산한 집계 근거입니다.')
                    if doc:st.link_button(citation['location'],doc.url)
elif view=='Knowledge Graph':
    from knowledge_engine.graph import build_graph
    graph=build_graph(docs,state)
    nodes='\n'.join(json.dumps(n['id'])+' [label='+json.dumps(str(n.get('label',n['id']))[:50])+'];' for n in graph['nodes'])
    edges='\n'.join(json.dumps(e['source'])+' -> '+json.dumps(e['target'])+' [label='+json.dumps(e['type'])+'];' for e in graph['edges'])
    st.graphviz_chart('digraph G {\n'+nodes+'\n'+edges+'\n}')
elif view=='Validation Report':
    from collections import Counter
    st.write('수집 상태',dict(Counter(d.access_status for d in docs)))
    st.write('본문 완전성',dict(Counter(d.metadata.get('completeness',{}).get('status','UNKNOWN') for d in docs)))
    st.write('분석 상태',dict(Counter(d.analysis_status for d in docs)))
    st.json({'limitations':state['limitations'],'reviews':state['reviews'],
             'citations':state.get('evidence_validation',[]),'unresolved_references':state['references'],
             'task_inventory_review':state.get('task_inventory_review')})
elif view=='API Usage':
    usage=state.get('usage',{})
    total=usage.get('input_tokens',0)+usage.get('output_tokens',0)
    st.write('예약 포함 토큰 / 승인 상한',f"{total:,} / {s.integer('MAX_TOTAL_TOKENS_PER_RUN'):,}")
    st.write('예약 포함 추정 비용 / 승인 상한',f"${usage.get('estimated_cost_usd',0):.4f} / ${s.number('MAX_API_COST_USD_PER_RUN'):.2f}")
    if state.get('budget_block'):
        st.caption('저장된 예산 차단 이력: '+state['budget_block']['reason'])
    st.caption('API 계정의 남은 크레딧을 조회한 수치가 아닙니다. 실패·결과 미확인 요청의 예약을 포함합니다.')
    st.json(state.get('usage',{}))
    st.write('추가 API 호출 없이 재사용한 분석 청크',sum(bool(a.get('reused_from')) for a in state.get('analyses',{}).values()))
    st.write('복구한 업무 분류 배치',len(store.events('clustering_cache_recovered')))
    st.caption('로컬 요금표 기반 추정치입니다. 제공자의 실제 청구액과 다를 수 있습니다.')
    st.dataframe(store.events('api_usage'),width='stretch')
