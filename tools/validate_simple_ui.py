"""Validate the two-action reader; collection launch is mocked, never paid."""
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
    assert [b.label for b in app.button]==['데이터 수집','정의된 업무 보기']
    assert not app.sidebar.radio and not app.sidebar.selectbox and not app.multiselect and not app.text_area
    app.button[1].click().run()
    assert len(app.expander)==len(state['tasks'])
    tables=[m.value for m in app.markdown if '<table class="task-definition">' in m.value]
    assert len(tables)==len(state['tasks']) and all('<th>정의 항목</th><th>업무 내용</th>' in v for v in tables)
    assert all('https://' not in v and 'http://' not in v for v in tables)
    results.append({'view':'Standard task tables','tables':len(tables),'exceptions':[str(e.message) for e in app.exception]})
    app.button[1].click().run()
    results.append({'view':'Defined tasks button','exceptions':[str(e.message) for e in app.exception]})
    with patch('frontend.simple_app.start_collection',return_value={'status':'RUNNING'}) as launch:
        app.button[0].click().run();assert launch.call_count==1
    results.append({'view':'Collection button (mock launch)','exceptions':[str(e.message) for e in app.exception]})
    assert store.load_run()['usage']['calls']==before
    atomic_json('outputs/ui_validation_improved.json',results)
    print('Two buttons; tables:',len(tables),'exceptions:',sum(len(r['exceptions']) for r in results),'paid calls: 0')
    if any(r['exceptions'] for r in results):raise SystemExit(1)


if __name__=='__main__':main()
