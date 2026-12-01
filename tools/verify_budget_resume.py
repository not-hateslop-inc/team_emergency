"""Actual CLI check: unchanged budget must add no OpenAI request."""
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings,ROOT
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.requests_control import RequestController
s=Settings();store=Store(s,'20261127T023017_c616a71e');controller=RequestController(s,store)
block=store.load_run().get('budget_block')
if not block:raise RuntimeError('A saved budget block is required for this no-call check')
if any(s.number(key)>value for key,value in block['approved_limits'].items()):
    raise RuntimeError('The approved allowance increased after this checkpoint; no-call verification would resume paid work and is refused')
before=len(store.events('api_attempt'));network_before=controller.state('openai')['network_requests']
result=subprocess.run([sys.executable,str(ROOT/'main.py'),'analyze','--run-id',store.run_id,'--local-only'],
    cwd=ROOT,capture_output=True,text=True,encoding='utf-8')
after=len(store.events('api_attempt'));network_after=controller.state('openai')['network_requests']
report={'at':now(),'before_paid_attempts':before,'after_paid_attempts':after,
    'openai_network_requests_before':network_before,'openai_network_requests_after':network_after,
    'saved_status':store.load_run()['status'],'phase':store.load_run()['phase'],
    'command_exit':result.returncode,'paid_calls_added':after-before,'output':s.redact(result.stdout)}
atomic_json(s.path('OUTPUT_DIR','./outputs')/'budget_resume_validation.json',report)
assert before==after and network_before==network_after and report['saved_status']=='BLOCKED' and result.returncode==2
print(json.dumps({k:report[k] for k in ('saved_status','command_exit','paid_calls_added')}))
