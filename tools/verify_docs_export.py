"""Compare a saved public text export with one authorized HTML export."""
import json,re,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bs4 import BeautifulSoup
from config import Settings
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.security import SafeHTTP
from knowledge_engine.requests_control import RequestController

def main():
    s=Settings();parent=Store(s,'20261127T023017_c616a71e');audit=Store(s,'docs_export_validation')
    http=SafeHTTP(s,RequestController(s,audit));results=[]
    folder=s.path('DATA_DIR','./data')/'artifacts'/'docs_validation';folder.mkdir(parents=True,exist_ok=True)
    for doc in parent.documents():
        if doc.platform!='google_docs' or not doc.metadata.get('public'):continue
        sid=re.search(r'/d/([^/]+)',doc.url)[1]
        response=http.request('GET',f'https://docs.google.com/document/d/{sid}/export',params={'format':'html'},redirect_suffixes=('googleusercontent.com',))
        path=folder/(sid+'.html');path.write_bytes(response.content)
        soup=BeautifulSoup(response.content,'html.parser')
        for tag in soup(['script','style']):tag.decompose()
        plain=''.join(''.join(p.text.split()).lstrip('\ufeff') for p in doc.segments)
        rendered=''.join(soup.get_text().split()).lstrip('\ufeff')
        results.append({'source_id':doc.source_id,'url':doc.url,'verified_at':now(),'http_status':response.status_code,
            'artifact':str(path),'tables':len(soup.select('table')),'images':len(soup.select('img')),
            'hyperlinks':[a['href'] for a in soup.select('a[href]')],
            'all_saved_text_present_in_html':plain in rendered,'html_extra_text':len(rendered)-len(plain),
            'text_scope_only':True})
    atomic_json(s.path('OUTPUT_DIR','./outputs')/'docs_export_validation.json',results)
    print(json.dumps(results,ensure_ascii=True))

if __name__=='__main__':main()
