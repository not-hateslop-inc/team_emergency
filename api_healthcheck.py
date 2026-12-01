"""No company text is used in capability probes. Missing settings never imply READY."""
import json
from knowledge_engine.schemas import HealthResult, StrictModel
from knowledge_engine.storage import Store, now, atomic_json
from knowledge_engine.security import SafeHTTP, FetchError
from api_registry import APIRegistry


class Probe(StrictModel):
    answer: str


def error_status(exc):
    status=getattr(exc,'status_code',None)
    code=getattr(exc,'code','')
    if status==401:return 'INVALID_CREDENTIALS'
    if status==403:return 'ACCESS_DENIED'
    if status==404:return 'MODEL_NOT_AVAILABLE'
    if status==429:return 'QUOTA_EXCEEDED' if code=='insufficient_quota' else 'RATE_LIMITED'
    if isinstance(exc,FetchError):return exc.status
    if type(exc).__name__ in ('APIConnectionError','APITimeoutError'):return 'NETWORK_ERROR'
    return 'NOT_TESTED'


def doctor(s,live=False):
    rows=[]
    def add(name,status,detail):rows.append(HealthResult(service=name,status=status,detail=s.redact(detail)).model_dump())
    store=Store(s,'doctor_'+now().replace(':',''))
    state={'run_id':store.run_id,'phase':'CONFIG_CHECK'}
    provider=None
    if s.get('LLM_PROVIDER','openai')!='openai':add('llm','UNSUPPORTED','Only OpenAI adapter implemented')
    elif not (s.get('OPENAI_API_KEY') or s.get('LLM_API_KEY')):add('llm','NOT_CONFIGURED','Set OPENAI_API_KEY in .env')
    elif not s.model():add('llm','NOT_CONFIGURED','Set LLM_DEFAULT_MODEL; OPENAI_MODEL is preserved as fallback')
    elif not live:add('llm','NOT_TESTED','Run doctor --live for authentication and capability probes')
    else:
        try:
            provider=APIRegistry.llm(s,store,state)
            provider.healthcheck();add('llm','READY','Authenticated model lookup succeeded')
        except Exception as exc:add('llm',error_status(exc),str(exc))
    for feature in ('structured_output','tool_calling','embedding','vision'):
        if not live or not provider:
            add(feature,'NOT_TESTED','No live capability probe');continue
        try:
            if feature=='structured_output':
                provider.structured_generate([{'role':'user','content':'Return answer: ok'}],Probe,purpose='health_structured',company_data=False)
            elif feature=='tool_calling':
                tool={'type':'function','name':'health_probe','description':'Return diagnostic result',
                      'parameters':{'type':'object','properties':{},'required':[],'additionalProperties':False},'strict':True}
                r=provider.call_tools([{'role':'user','content':'Call health_probe'}],[tool],company_data=False,
                    purpose='health_tools',tool_choice={'type':'function','name':'health_probe'})
                if not any(x.type=='function_call' for x in r.output):raise RuntimeError('No tool call returned')
            elif feature=='embedding':
                # Synthetic text only. Public-processing consent still required by embedding adapter.
                provider.embed(['diagnostic synthetic text'])
            elif feature=='vision':
                add(feature,'NOT_TESTED','Automatic image probe deferred; analyze_image interface implemented');continue
            add(feature,'READY','Live synthetic capability probe succeeded')
        except Exception as exc:add(feature,error_status(exc),str(exc))
    http=SafeHTTP(s)
    if not s.get('NOTION_API_TOKEN'):add('notion_api','NOT_CONFIGURED','Public browser is available independently; API requires shared integration access')
    elif not live:add('notion_api','NOT_TESTED','Token exists; root access untested')
    else:
        try:
            from knowledge_engine.connectors import NotionAPIConnector
            from knowledge_engine.security import notion_id
            NotionAPIConnector(s,http).api('pages/'+notion_id(s.get('ROOT_URL')))
            add('notion_api','READY','Root page read succeeded')
        except Exception as exc:add('notion_api',error_status(exc),str(exc))
    add('notion_browser','NOT_TESTED','Use tools/diagnose_access.py or main.py discover --headed to verify actual DOM')
    for name in ('google_sheets','google_docs','google_calendar','google_drive'):
        add(name,'NOT_TESTED','Resource-level tests occur during discovery; public Sheets/Docs exports do not require API keys')
    if live:
        try:
            h={'Authorization':'Bearer '+s.get('GITHUB_TOKEN')} if s.get('GITHUB_TOKEN') else {}
            http.request('GET','https://api.github.com/rate_limit',headers=h)
            add('github','READY','Rate-limit endpoint reachable; repository permissions verified during fetch')
        except Exception as exc:add('github',error_status(exc),str(exc))
    else:add('github','NOT_TESTED','No live request')
    from knowledge_engine.mcp_connector import WindowsTokenStorage
    token_path=s.path('NOTION_MCP_TOKEN_FILE','./secrets/notion_mcp.dpapi')
    add('mcp','NOT_TESTED' if token_path.exists() else 'WAITING_FOR_AUTH',
        'Streamable HTTP + SDK PKCE/OAuth adapter implemented. Run main.py mcp-auth to authorize; workspace access/full DB coverage unverified.')
    result={'at':now(),'live':live,'results':rows,'usage':state.get('usage',{})}
    atomic_json(s.path('OUTPUT_DIR','./outputs')/'doctor.json',result)
    return result
