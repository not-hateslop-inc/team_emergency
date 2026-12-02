"""Generate definitive saved-company results without input code, new collection or paid calls."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from config import Settings
from knowledge_engine.automation.repository import Repository
from knowledge_engine.automation.operational import complete_company,export_report


def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    repo=Repository(Settings())
    try:
        workspace=repo.latest_workspace()
        report=complete_company(repo,workspace,progress=lambda i,n,name:print(f'{i}/{n} {name}',flush=True))
        path=Path('outputs')/workspace/'company_transformation_report.md';path.write_bytes(export_report(repo,report))
        p=report['payload'];print(json.dumps({k:p[k] for k in ('task_count','activity_count','decisions','partial_o_tasks','modes','execution_count',
            'validated_execution_count','tool_types','missing_results','runtime_seconds','api_cost_usd')},ensure_ascii=False,indent=2))
    finally:repo.close()


if __name__=='__main__':main()
