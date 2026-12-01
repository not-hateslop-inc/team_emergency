"""Read saved state in all nine views; never click network/action buttons."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest
from knowledge_engine.storage import atomic_json

def main():
    app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/diagnostics.py'),default_timeout=30).run()
    results=[]
    for view in app.sidebar.radio[0].options:
        app.sidebar.radio[0].set_value(view).run()
        results.append({'view':view,'exceptions':[str(e.message) for e in app.exception]})
        if view=='Department Task Inventory' and app.multiselect and app.multiselect[0].options:
            # Exercise editing inputs without clicking the paid action button.
            from config import Settings
            from knowledge_engine.storage import Store
            selected=Store(Settings(),app.sidebar.selectbox[0].value).load_run()
            app.multiselect[0].set_value([selected['tasks'][0]['task_id']]).run()
            app.text_area[0].set_value('기존 근거 범위에서 업무 정의를 검토합니다.').run()
            results[-1]['revision_form_checked_without_api_call']=True
            results[-1]['exceptions'].extend(str(e.message) for e in app.exception)
        if view=='Task Detail':
            selector=next((r for r in app.radio if r.label=='정의 유형'),None)
            if selector is not None:
                selector.set_value('기존 근거 기반 초안').run()
                results[-1]['draft_branch_checked']=True
                results[-1]['exceptions'].extend(str(e.message) for e in app.exception)
    atomic_json('outputs/ui_validation_legacy.json',results)
    print('Views:',len(results),'exceptions:',sum(len(r['exceptions']) for r in results))
    if any(r['exceptions'] for r in results):raise SystemExit(1)

if __name__=='__main__':main()

