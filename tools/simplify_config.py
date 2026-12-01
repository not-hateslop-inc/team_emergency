"""Move ordinary settings out of .env; preserve credentials and user-selected model/effort."""
from pathlib import Path
import json
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dotenv import dotenv_values

def main():
    root=Path(__file__).resolve().parents[1]
    defaults=dict(dotenv_values(root/'.env.example'));existing=dict(dotenv_values(root/'.env'))
    basic={'OPENAI_API_KEY','OPENAI_MODEL','OPENAI_REASONING_EFFORT'}
    def credential(k):return any(x in k for x in ('API_KEY','API_TOKEN','ACCESS_TOKEN','GITHUB_TOKEN','SECRET','CREDENTIALS','OAUTH_TOKEN_FILE','MCP_TOKEN_FILE'))
    defaults.update({k:v for k,v in existing.items() if k not in basic and not credential(k)})
    defaults={k:v for k,v in defaults.items() if k not in basic and not credential(k)}
    defaults.update({'BROWSER_HEADLESS':'false','NOTION_MIN_PAGE_INTERVAL_SECONDS':'8',
        'REQUEST_BACKOFF_SECONDS':'60','REQUEST_MAX_BACKOFF_SECONDS':'3600',
        'HTTP_CACHE_TTL_SECONDS':'300','MAX_RETRIES':'2','LLM_TIMEOUT_SECONDS':'180',
        'ANALYSIS_CHUNK_CHARACTERS':'6000','MAX_VALIDATION_ROUNDS':'2','MAX_MISSING_QUERIES_PER_TASK':'3',
        'NOTION_MCP_URL':'https://mcp.notion.com/mcp','NOTION_MCP_ENABLED':'false',
        'MCP_READ_ONLY_TOOLS':['notion-fetch','notion-search'],'MCP_AUTH_TIMEOUT_SECONDS':'180'})
    path=root/'config/system.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(defaults,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    original=(root/'.env').read_text(encoding='utf-8-sig')
    keep=[]
    for line in original.splitlines():
        m=re.match(r'^([A-Za-z_][A-Za-z_0-9]*)=(.*)$',line)
        if m and (m[1] in basic or (credential(m[1]) and existing.get(m[1]))):keep.append(line)
    for key in basic:
        if not any(line.startswith(key+'=') for line in keep):keep.append(key+'=')
    (root/'.env').write_text('# Credentials and existing model selection only. General settings: config/system.json\n'+'\n'.join(keep)+'\n',encoding='utf-8')
    (root/'.env.example').write_text('OPENAI_API_KEY=\nOPENAI_MODEL=\nOPENAI_REASONING_EFFORT=\n',encoding='utf-8')
    print('General configuration migrated; credential/model values retained without displaying them.')

if __name__=='__main__':main()
