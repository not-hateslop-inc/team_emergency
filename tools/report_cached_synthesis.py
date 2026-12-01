"""Report actual paid resume deltas without issuing API calls."""
import json,sys
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.storage import Store,atomic_json,now
from knowledge_engine.costs import usage_cost


def main():
    s=Settings();out=s.path('OUTPUT_DIR','./outputs')
    before=json.loads((out/'cached_synthesis_baseline.json').read_text(encoding='utf-8'))
    store=Store(s,before['run_id']);state=store.load_run();events=[e for e in store.events() if e['at']>=before['started_at']]
    usage=state['usage'];old=before['usage']
    attempts=[e for e in events if e['kind']=='api_attempt'];responses=[e for e in events if e['kind']=='api_usage']
    purposes=dict(Counter(e['value']['purpose'] for e in attempts))
    prices=json.loads(s.path('MODEL_PRICING_PATH','./config/model_pricing.json').read_text(encoding='utf-8'))['models']
    result={'run_id':store.run_id,'generated_at':now(),'scope':before['scope'],'status':state['status'],'phase':state['phase'],
        'approved_tokens':s.integer('MAX_TOTAL_TOKENS_PER_RUN'),'approved_usd':s.number('MAX_API_COST_USD_PER_RUN'),
        'attempts':len(attempts),'responses_with_usage':len(responses),'by_purpose':purposes,
        'response_input_tokens':sum(e['value']['input_tokens'] for e in responses),
        'response_output_tokens':sum(e['value']['output_tokens'] for e in responses),
        'estimated_response_cost_usd':sum(usage_cost(e['value'],prices[e['value']['model']])[0] for e in responses),
        'reserved_plus_actual_token_delta':usage['input_tokens']+usage['output_tokens']-old['input_tokens']-old['output_tokens'],
        'reserved_plus_actual_cost_delta_usd':usage['estimated_cost_usd']-old['estimated_cost_usd'],
        'tasks_before':before['task_count'],'tasks_after':len(state['tasks']),
        'review_verdicts':dict(Counter(r['verdict'] for r in state['reviews'].values())),
        'extraction_or_reclustering_paid_attempts':sum(purposes.get(k,0) for k in ('document_analysis','organization_analysis','task_clustering','semantic_references')),
        'whole_company_complete':False,'budget_block':state.get('budget_block'),
        'pricing_reconciliation':json.loads((out/'cache_write_pricing_reconciliation.json').read_text(encoding='utf-8')) if (out/'cache_write_pricing_reconciliation.json').exists() else None,
        'note':'Actual continuation, not a controlled before/after quality experiment. The total cost delta includes retrospective cache-write repricing; response cost is recomputed separately for post-resume Usage only. Reservations and response Usage are distinct; costs are conservative estimates, not invoices. Reporting itself makes zero API calls.'}
    atomic_json(out/'cached_synthesis_result.json',result)
    print(json.dumps({k:result[k] for k in ('attempts','responses_with_usage','tasks_before','tasks_after','extraction_or_reclustering_paid_attempts','estimated_response_cost_usd')}))


if __name__=='__main__':main()
