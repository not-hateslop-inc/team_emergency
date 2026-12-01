"""Reproducible local Windows HTTP/Edge diagnostics. No authentication needed."""
import argparse
import json
import os
from pathlib import Path
import platform
import sys
import time
from urllib.parse import urlsplit
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding='utf-8',errors='replace')
import requests
from playwright.sync_api import sync_playwright
from config import Settings
from knowledge_engine.storage import atomic_json, now
from knowledge_engine.security import source_key


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--url')
    parser.add_argument('--headless',action='store_true')
    args=parser.parse_args()
    s=Settings()
    url=args.url or s.get('ROOT_URL')
    out=s.path('OUTPUT_DIR','./outputs')/'access_diagnostics'/source_key(url)
    out.mkdir(parents=True,exist_ok=True)
    report={'at':now(),'url':url,'python':sys.executable,'platform':platform.platform(),
            'proxy_env_names':[k for k in os.environ if 'proxy' in k.lower()], 'http':[]}
    for label,trust,headers in [('requests_default',True,{}),('requests_direct',False,{}),
                                ('requests_browser_headers',False,{'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0','Accept-Language':'ko-KR,ko;q=0.9,en;q=0.8','Accept':'text/html,application/xhtml+xml'})]:
        sess=requests.Session(); sess.trust_env=trust
        try:
            r=sess.get(url,headers=headers,timeout=35)
            (out/f'{label}.html').write_text(r.text,encoding='utf-8')
            item={'mode':label,'status':r.status_code,'final_url':r.url,
                  'redirects':[{'status':x.status_code,'url':x.url,'location':x.headers.get('Location')} for x in r.history],
                  'headers':{k:s.redact(v) for k,v in r.headers.items() if k.lower() not in ('set-cookie',)},
                  'body_bytes':len(r.content),'body_excerpt':r.text[:1200]}
        except Exception as exc:
            item={'mode':label,'error':s.redact(str(exc))}
        report['http'].append(item)
        print(json.dumps({k:v for k,v in item.items() if k not in ('headers','body_excerpt')},ensure_ascii=False),flush=True)
        atomic_json(out/'report.json',report)
    browser_report={'channel':'msedge','headless':args.headless,'responses':[],'failed_requests':[], 'console':[], 'page_errors':[]}
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=args.headless)
            context=browser.new_context(locale='ko-KR',service_workers='block')
            page=context.new_page()
            page.on('console',lambda m:browser_report['console'].append({'type':m.type,'text':m.text[:1000]}) if m.type=='error' else None)
            page.on('pageerror',lambda e:browser_report['page_errors'].append(str(e)))
            page.on('response',lambda r:browser_report['responses'].append({'status':r.status,'url':r.url,'type':r.request.resource_type}) if r.request.resource_type in ('document','xhr','fetch','script') else None)
            page.on('requestfailed',lambda r:browser_report['failed_requests'].append({'url':r.url,'failure':r.failure}))
            response=page.goto(url,wait_until='domcontentloaded',timeout=90000)
            page.wait_for_timeout(15000)
            for _ in range(6):
                page.evaluate('window.scrollBy(0, Math.max(window.innerHeight,1000))')
                page.wait_for_timeout(1000)
            text=page.locator('body').inner_text()
            links=page.locator('a[href]').evaluate_all('(es)=>es.map(e=>({text:e.innerText,url:e.href}))')
            blocks=page.locator('[data-block-id]').count()
            browser_report.update(status=response.status if response else None,final_url=page.url,title=page.title(),
                body_chars=len(text),notion_blocks=blocks,links=links,body_excerpt=text[:4000])
            browser_report['company_dom_present']=blocks>0 and len(text)>100
            (out/'edge_rendered.html').write_text(page.content(),encoding='utf-8')
            (out/'edge_text.txt').write_text(text,encoding='utf-8')
            page.screenshot(path=str(out/'edge.png'),full_page=True)
            browser.close()
    except Exception as exc:
        browser_report['error']=s.redact(str(exc))
    report['browser']=browser_report
    atomic_json(out/'report.json',report)
    print(json.dumps({k:v for k,v in browser_report.items() if k not in ('responses','failed_requests','body_excerpt','links')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    main()
