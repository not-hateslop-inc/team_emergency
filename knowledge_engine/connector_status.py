"""Separate configuration, endpoint reachability and actual content access."""
def connector_status(settings,store,controller):
    import time
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from .requests_control import service_for
    def local_time(value):return datetime.fromtimestamp(value,ZoneInfo('Asia/Seoul')).isoformat() if value else None
    docs=store.documents();services={v['service']:v for v in controller.snapshot()}
    state=store.load_run() or {};queue=state.get('queue',[])
    rows=[]
    for name,platform in [('notion_public','notion'),('github','github'),('google_sheets','google_sheets'),
                          ('google_docs','google_docs'),('google_calendar','google_calendar')]:
        sources=[d for d in docs if d.platform==platform and d.access_status=='FETCHED']
        value=services.get(name,{})
        rows.append({'connector':name,'status':value.get('status','NOT_TESTED'),'circuit':value.get('circuit','CLOSED'),
            'fetched_sources_in_run':len(sources),'next_request_at':value.get('next_request_at'),
            'next_request_time':local_time(value.get('next_request_at')),'restriction':value.get('restriction'),
            'last_failure_time':local_time(value.get('last_failure_at')),
            'pending_sources':sum(service_for(i['url'])==name for i in queue),
            'can_resume':value.get('circuit','CLOSED')=='CLOSED' or bool(value.get('next_request_at') and value['next_request_at']<=time.time()),
            'scope':'public DOM / observed views' if name=='notion_public' else 'observed public resources',
            'full_company_coverage_verified':False})
    token=settings.get('NOTION_API_TOKEN')
    rows.append({'connector':'notion_api','configured':bool(token),'status':services.get('notion_api',{}).get('status','NOT_TESTED') if token else 'WAITING_FOR_AUTH',
        'authenticated_company_access_verified':any(d.metadata.get('connector')=='notion_api' and d.access_status=='FETCHED' for d in docs)})
    stored=settings.path('NOTION_MCP_TOKEN_FILE','./secrets/notion_mcp.dpapi').exists()
    rows.append({'connector':'notion_mcp','enabled':settings.flag('NOTION_MCP_ENABLED'),'token_file_exists':stored,
        'status':'NOT_TESTED' if stored else 'WAITING_FOR_AUTH','endpoint_http_status':services.get('notion_mcp',{}).get('last_status'),
        'authenticated_company_access_verified':any(d.metadata.get('connector')=='notion_mcp' and d.access_status=='FETCHED' for d in docs),
        'full_database_verified':False})
    rows.append({'connector':'google_drive','status':'PUBLIC_FILES_ONLY','fetched_sources_in_run':sum(d.platform in ('image','pdf') and d.access_status=='FETCHED' for d in docs),
        'folder_enumeration_supported':True,'folder_access_status':'NOT_TESTED' if settings.get('GOOGLE_API_KEY') or settings.get('GOOGLE_OAUTH_TOKEN_FILE') or settings.get('GOOGLE_APPLICATION_CREDENTIALS') else 'WAITING_FOR_AUTH',
        'folder_pagination_verified_with_company_data':any(d.metadata.get('connector')=='drive_folder_api' for d in docs)})
    rows.append({'connector':'openai','configured':bool(settings.get('OPENAI_API_KEY') or settings.get('LLM_API_KEY')),
        'status':services.get('openai',{}).get('status','NOT_TESTED'),'responses_with_usage_in_run':len(store.events('api_usage')),
        'circuit':services.get('openai',{}).get('circuit','CLOSED'),'restriction':services.get('openai',{}).get('restriction'),
        'next_request_at':services.get('openai',{}).get('next_request_at'),
        'next_request_time':local_time(services.get('openai',{}).get('next_request_at')),
        'structured_output_failures':len(store.events('structured_error')),'model':settings.model(),'reasoning_effort':settings.get('OPENAI_REASONING_EFFORT')})
    return rows
