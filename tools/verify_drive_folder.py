"""Observe the anonymous folder redirect without following a sign-in redirect."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store,atomic_json
from knowledge_engine.requests_control import RequestController
from knowledge_engine.security import SafeHTTP,PolicyError

def main():
    s=Settings();p=Store(s,'drive_folder_validation')
    url='https://drive.google.com/drive/folders/1JIAfKIVkMXplGrLqzqpyitkVSc6pGLaW'
    result={'url':url,'mode':'anonymous_public_get'}
    try:
        response=SafeHTTP(s,RequestController(s,p)).request('GET',url)
        result.update(http_status=response.status_code,status='HTML_RESPONSE_ONLY_NOT_CONTENT_VALIDATED')
    except PolicyError as exc:
        redirects=p.events('http_redirect')
        result.update(status='WAITING_FOR_AUTH' if redirects and redirects[-1]['value']['target_host']=='accounts.google.com' else 'POLICY_BLOCKED',
            policy_detail=str(exc),redirects=redirects)
    atomic_json('outputs/drive_folder_validation.json',result);print(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':main()
