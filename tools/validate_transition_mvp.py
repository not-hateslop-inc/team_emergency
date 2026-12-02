"""Actual saved-source validation plus preservation/resource checks. No paid API requests."""
import hashlib
import importlib.metadata
import json
import os
import shutil
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.automation.repository import Repository
from knowledge_engine.storage import atomic_json,now
from tools.automation_mvp import demonstrate


def disk_measurement():
    root=Path.cwd();totals={}
    for folder,dirs,files in os.walk(root,followlinks=False):
        dirs[:]=[d for d in dirs if not (Path(folder)/d).is_symlink() and not (Path(folder)/d).is_junction()]
        for name in files:
            path=Path(folder)/name
            try:size=path.stat().st_size
            except OSError:continue
            relative=path.relative_to(root);key=relative.parts[0] if len(relative.parts)>1 else '(root)'
            totals[key]=totals.get(key,0)+size
    return {'project_bytes':sum(totals.values()),'directories':totals,'free_bytes':shutil.disk_usage(root).free,
        'db_bytes':Path('data/knowledge.db').stat().st_size,'packages':len(list(importlib.metadata.distributions()))}


def main():
    baseline=json.loads(Path('outputs/extension_baseline.json').read_text(encoding='utf-8'));repo=Repository(Settings());workspace=baseline['run_id']
    try:
        actual=demonstrate(repo,workspace);state=repo.legacy(workspace)
        task_hash=hashlib.sha256(json.dumps(state['tasks'],sort_keys=True).encode()).hexdigest()
        source_hash=hashlib.sha256(''.join(r[0] for r in repo.db.execute('SELECT value FROM sources WHERE run=? ORDER BY id',(workspace,))).encode()).hexdigest()
        preservation={'tasks_unchanged':task_hash==baseline['task_hash'],'sources_unchanged':source_hash==baseline['source_hash'],
            'env_unchanged':hashlib.sha256(Path('.env').read_bytes()).hexdigest()==baseline['env_hash'],
            'usage_unchanged':state['usage']==baseline['usage'],'original_budget_state_unchanged':state['status']==baseline['status'] and state['phase']==baseline['phase'],
            'database_foreign_keys_valid':not bool(repo.db.execute('PRAGMA foreign_key_check').fetchall()),
            'database_quick_check':repo.db.execute('PRAGMA quick_check').fetchone()[0]}
        assert all(v is True or v=='ok' for v in preservation.values()),preservation
        from streamlit.testing.v1 import AppTest
        from frontend.automation_workspace import PAGES
        app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=30).run();screens=[]
        for page in PAGES:
            app.radio(key='company_workspace_page').set_value(page).run()
            entry={'page':page,'exceptions':[e.message for e in app.exception],'errors':[e.value for e in app.error]}
            assert not entry['exceptions'] and not entry['errors'],entry
            screens.append(entry)
        current=disk_measurement();growth=current['project_bytes']-baseline['project_bytes']
        report={'at':now(),'actual_saved_source_demonstration':actual,'preservation':preservation,'screens':screens,
            'resources':{'before':{k:baseline[k] for k in ('project_bytes','free_bytes','db_bytes','packages')},
                'after':current,'project_growth_bytes':growth,'db_growth_bytes':current['db_bytes']-baseline['db_bytes'],
                'min_observed_free_bytes':min(baseline['free_bytes'],current['free_bytes']),
                'new_libraries':0,'backup_bytes':Path('data/backups/step04_07/knowledge_before.sqlite').stat().st_size,
                'growth_includes_backup':True,'instantaneous_peak_not_continuously_measured':True},
            'new_paid_calls':0,'new_tokens':0,'new_api_cost_usd':0,'network_collection_calls':0,
            'human_baseline_real_validation':'BLOCKED_MISSING_HUMAN_MEASUREMENTS','company_fte_real_validation':'BLOCKED_MISSING_VOLUME_COST_AND_VERIFIED_COMPARISON'}
        atomic_json('outputs/transition_validation.json',report)
        print(json.dumps({'report':'outputs/transition_validation.json','preservation':preservation,'screens':len(screens),
            'actual_tool_types':len(actual['executions']),'growth_bytes':growth,'free_bytes':current['free_bytes']},ensure_ascii=False,indent=2))
    finally:repo.close()


if __name__=='__main__':main()
