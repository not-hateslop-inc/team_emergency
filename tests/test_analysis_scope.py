from config import Settings
from knowledge_engine.storage import Store
from knowledge_engine.schemas import SourceDocument,Segment
from knowledge_engine.security import source_key
from knowledge_engine.analysis_scope import observed_depths,apply_analysis_scope
from knowledge_engine.analysis import validate_tasks


def test_three_hop_scope_uses_shortest_observed_path_preserves_raw_and_excludes_gateway(tmp_path):
    s=Settings(overrides={'SQLITE_PATH':str(tmp_path/'db'),'DATA_DIR':str(tmp_path/'data'),
        'OUTPUT_DIR':str(tmp_path/'out'),'NOTION_MAX_LINK_DEPTH':'3'})
    store=Store(s,'scope');urls=['https://fixture.notion.site/'+str(i)*32 for i in range(1,7)]
    external='https://github.com/company/repo'
    docs=[]
    for i,url in enumerate(urls):
        links=[urls[i+1]] if i<5 else [external]
        doc=SourceDocument(source_id=source_key(url),url=url,platform='notion',access_status='FETCHED',
            analysis_status='ANALYZED',raw_content='original '+str(i),metadata={'public':True},
            segments=[Segment(location='block',text='observed')],outgoing_links=links)
        store.put(doc);docs.append(doc)
    other=SourceDocument(source_id=source_key(external),url=external,platform='github',analysis_status='ANALYZED')
    store.put(other)
    state={'root_url':urls[0],'edges':[],'grants':{},'queue':[{'url':urls[4]}]}
    # A historic fake depth=0 grant is not a Root path.
    state['grants'][source_key(urls[4])]={'parent':None,'depth':0}
    assert observed_depths(urls[0],docs,state)[source_key(urls[4])]==4
    apply_analysis_scope(s,store,state)
    current={d.url:d for d in store.documents()}
    assert all(current[u].analysis_status=='ANALYZED' for u in urls[:4])
    assert all(current[u].analysis_status=='EXCLUDED_DEPTH' for u in urls[4:])
    assert current[external].analysis_status=='EXCLUDED_DEPTH'
    assert current[urls[4]].raw_content=='original 4' and state['queue']==[] and len(state['scope_excluded_queue'])==1
    # A later observed shorter path makes the same source eligible again.
    state['edges'].append({'source':source_key(urls[0]),'target':source_key(urls[4]),'type':'LINKS_TO','original':True,'inferred':False})
    apply_analysis_scope(s,store,state)
    current={d.url:d for d in store.documents()}
    assert current[urls[4]].analysis_status=='ANALYZED'
    assert current[external].analysis_status=='ANALYZED'
