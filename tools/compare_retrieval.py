"""Offline replay of real historical queries against the same saved source.

Counts embedding invocations with saved real vectors. No API calls, no generated
vectors, and no claim that invocation counts equal billed HTTP requests.
"""
import importlib.util
import json
from pathlib import Path
import sys
import time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import ROOT,Settings
from knowledge_engine.storage import Store,digest,atomic_json
from knowledge_engine.retrieval import HybridSearch
from knowledge_engine.providers import OpenAIProvider

def main():
    s=Settings(overrides={'ANALYSIS_CHUNK_CHARACTERS':'1200'})
    store=Store(s,'20261127T024548_b4584ffa');state=store.load_run()
    spec=importlib.util.spec_from_file_location('knowledge_engine.baseline_retrieval',ROOT/'data/backups/20261127T030459Z/knowledge_engine/retrieval.py')
    old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    queries=[e['value']['query'] for e in store.events('additional_retrieval')]
    class Replay:
        calls=0;texts=0
        def embed(self,texts):
            self.calls+=1;self.texts+=len(texts);values=[]
            safe=OpenAIProvider.sanitize(type('Sanitizer',(),{'s':s})(),texts)
            for text in safe:
                key='embedding:v2:'+digest(json.dumps([s.get('EMBEDDING_MODEL'),s.get('LLM_BASE_URL'),text],ensure_ascii=False))
                value=store.cache_get(key)
                if value is None:
                    key=digest(json.dumps(['embedding',s.get('EMBEDDING_MODEL'),s.get('LLM_BASE_URL'),[text]],ensure_ascii=False))
                    result=store.cache_get(key);value=result[0] if result else None
                if value is None:raise RuntimeError('A historical vector is unavailable; no replacement/API request allowed')
                values.append(value)
            return values
    results={}
    for label,cls in [('baseline',old.HybridSearch),('improved',HybridSearch)]:
        started=time.perf_counter();provider=Replay();search=cls(s,store,{'edges':state['edges']},provider)
        search.index();counts=[]
        for query in queries:
            if label=='improved':
                found=search.search(query,embedding=False)
                if not found:found=search.search(query)
            else:found=search.search(query)
            counts.append(len(found))
        results[label]={'embedding_method_invocations':provider.calls,'embedding_text_inputs':provider.texts,
            'query_count':len(queries),'queries_with_matches':sum(bool(c) for c in counts),
            'replay_seconds':time.perf_counter()-started}
    results.update(mode='OFFLINE_REAL_VECTOR_REPLAY',network_requests=0,paid_calls=0,
        controls='Identical source, 1200-character chunks, query order, models and real saved vectors. Keyword-first differs by design. Match counts do not establish semantic accuracy.')
    atomic_json(ROOT/'outputs/retrieval_replay.json',results)
    print(json.dumps(results))

if __name__=='__main__':main()
