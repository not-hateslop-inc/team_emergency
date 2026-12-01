"""Real saved-corpus CLI replay; unchanged results must make zero paid requests."""
import subprocess,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import ROOT,Settings
from knowledge_engine.storage import Store,atomic_json,now


def main():
    s=Settings();store=Store(s,'20261127T023017_c616a71e');before=store.load_run()['usage']['calls']
    result=subprocess.run([sys.executable,str(ROOT/'main.py'),'analyze','--run-id',store.run_id,'--synthesis-only'],
        cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace')
    after=store.load_run()
    proof={'at':now(),'exit_code':result.returncode,'paid_calls_before':before,'paid_calls_after':after['usage']['calls'],
        'new_paid_calls':after['usage']['calls']-before,'tasks':len(after['tasks']),
        'standard_profiles':len(after.get('standard_task_profiles',{})),'company_collection':False}
    atomic_json('outputs/simple_mvp_cache_resume.json',proof)
    print(proof)
    if result.returncode or proof['new_paid_calls']:raise RuntimeError('Saved portfolio replay did not reuse all completed work')


if __name__=='__main__':main()
