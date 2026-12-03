"""Validate common task actions and definition tables without paid calls."""
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from streamlit.testing.v1 import AppTest
from config import Settings
from knowledge_engine.storage import Store,atomic_json


def main():
    store=Store(Settings());rid=store.latest();store.run_id=rid;state=store.load_run()
    before=state['usage']['calls'];results=[]
    app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'frontend/app.py'),default_timeout=30).run()
    assert {'데이터 수집','정의된 업무 보기','이 업무 검토하기'} <= {b.label for b in app.button}
    assert not app.tabs
    assert len(app.sidebar.radio)==1 and not app.multiselect and not app.text_area
    next(b for b in app.button if b.label=='정의된 업무 보기').click().run()
    assert sum(e.label not in ('개별 활동 실험','자료 관리') for e in app.expander)==len(state['tasks'])
    tables=[m.value for m in app.markdown if '<table class="task-definition">' in m.value]
    assert len(tables)==len(state['tasks']) and all('<th>정의 항목</th><th>업무 내용</th>' in v for v in tables)
    assert all('https://' not in v and 'http://' not in v for v in tables)
    results.append({'view':'Standard task tables','tables':len(tables),'exceptions':[str(e.message) for e in app.exception]})
    next(b for b in app.button if b.label=='정의된 업무 보기').click().run()
    results.append({'view':'Defined tasks button','exceptions':[str(e.message) for e in app.exception]})
    with patch('frontend.simple_app.start_collection',return_value={'status':'RUNNING'}) as launch:
        next(b for b in app.button if b.label=='데이터 수집').click().run();assert launch.call_count==1
    results.append({'view':'Collection button (mock launch)','exceptions':[str(e.message) for e in app.exception]})
    assert store.load_run()['usage']['calls']==before
    atomic_json('outputs/ui_validation_improved.json',results)
    print('Common task actions; tables:',len(tables),'exceptions:',sum(len(r['exceptions']) for r in results),'paid calls: 0')
    if any(r['exceptions'] for r in results):raise SystemExit(1)


if __name__=='__main__':main()
