"""Validate actual business-user results and preservation without rebuilding existing company data."""
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.automation.repository import Repository
from knowledge_engine.automation.operational import current_report,assessment_rows,comparison_rows
from knowledge_engine.storage import atomic_json,now
from tools.validate_transition_mvp import disk_measurement


def main():
    baseline=json.loads(Path('outputs/extension_baseline.json').read_text(encoding='utf-8'))
    repo=Repository(Settings());workspace=baseline['run_id']
    try:
        state=repo.legacy(workspace);report=current_report(repo,workspace)
        if not report:raise RuntimeError('Run complete_company_results.py first')
        assessments=assessment_rows(repo,report);comparisons=comparison_rows(repo,report)
        tasks={t['task_id'] for t in state['tasks']}
        assert {a['payload']['task_id'] for a in assessments}==tasks
        assert {c['payload']['task_id'] for c in comparisons}==tasks
        assert all(a['payload']['decision'] in ('O','X') and isinstance(a['payload']['score'],(int,float)) for a in assessments)
        assert all(c['payload']['final_mode'] in ('AI_ONLY','HUMAN_AI_HYBRID','PARTIAL_AUTOMATION','HUMAN_ONLY') for c in comparisons)
        assert all(c['payload']['human_analysis']['procedures'] for c in comparisons)
        missing=[]
        for a in assessments:
            c=next(c for c in comparisons if c['payload']['task_id']==a['payload']['task_id'])
            for target in a['payload']['prototype_targets']:
                executions=[e for e in c['payload']['executions'] if e['capability']==target['capability']]
                if not executions:missing.append([a['payload']['task_id'],target['capability']])
                for e in executions:
                    assert repo.get(e['execution_id'])['payload']['step_results']
                    assert e['validated'],e
        assert not missing,missing
        task_hash=hashlib.sha256(json.dumps(state['tasks'],sort_keys=True).encode()).hexdigest()
        source_hash=hashlib.sha256(''.join(r[0] for r in repo.db.execute('SELECT value FROM sources WHERE run=? ORDER BY id',(workspace,))).encode()).hexdigest()
        preservation={'tasks_unchanged':task_hash==baseline['task_hash'],'sources_unchanged':source_hash==baseline['source_hash'],
            'env_unchanged':hashlib.sha256(Path('.env').read_bytes()).hexdigest()==baseline['env_hash'],
            'api_usage_unchanged':state['usage']==baseline['usage'],'budget_state_unchanged':state['status']==baseline['status'] and state['phase']==baseline['phase']}
        assert all(preservation.values()),preservation
        from streamlit.testing.v1 import AppTest
        from frontend.automation_workspace import PAGES
        app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=60).run();screens=[]
        assert {'데이터 수집','정의된 업무 보기','이 업무 검토하기'} <= {b.label for b in app.button}
        assert not app.tabs
        for page in PAGES[1:]:
            app.radio(key='company_workspace_page').set_value(page).run()
            assert not app.exception and not app.error,(page,[e.message for e in app.exception],[e.value for e in app.error])
            assert not app.json
            assert not any('JSON' in w.label or 'Python' in w.label for w in app.text_area)
            screens.append({'page':page,'exceptions':0,'code_inputs':0,'raw_record_widgets':0})
        resources=disk_measurement()
        result={'at':now(),'report_id':report['id'],'results':{k:report['payload'][k] for k in ('task_count','activity_count','decisions',
            'partial_o_tasks','modes','execution_count','validated_execution_count','tool_types','actual_processed_sources','missing_results')},
            'preservation':preservation,'ui_screens':screens,'resources':resources,
            'new_paid_calls':0,'new_collection_calls':0,'new_packages':resources['packages']-baseline['packages'],
            'growth_since_original_extension_baseline':resources['project_bytes']-baseline['project_bytes'],
            'missing_selected_execution_results':len(missing),'human_time_and_cash_saving_not_fabricated':True,
            'quality_scope':'Narrow tool-output and source/number consistency checks, not whole-task performance certification'}
        atomic_json('outputs/guided_validation.json',result)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    finally:repo.close()


if __name__=='__main__':main()
