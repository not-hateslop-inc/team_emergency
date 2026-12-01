"""Present saved definitions as the user's standard work-definition table."""
import html
import re


def clean_text(value):
    text=str(value or '').strip()
    text=re.sub(r'!?\[([^\]]+)\]\(https?://[^\s)]+\)',r'\1',text)
    text=re.sub(r'https?://[^\s<>]+','',text)
    return text.strip(' \n:：·-') or '확인 필요'


def fact_text(value):
    if isinstance(value,list):
        return '\n'.join(fact_text(fact) for fact in value) or '확인 필요'
    if not value or value.get('status')=='UNKNOWN':return '확인 필요'
    return clean_text(value.get('value'))


def standard_rows(task,profile=None):
    profile=profile or {}
    roles=[clean_text(role) for role in task.get('owner_roles',[])]
    department=task.get('department_name')
    prefix=[department] if department and not any(department in role for role in roles) else []
    owner=' · '.join(prefix+roles) or '확인 필요'
    return [
        ('업무 ID',task['task_id']),
        ('업무명',fact_text(task.get('task_name'))),
        ('업무 목적',fact_text(task.get('definition_and_purpose'))),
        ('수행 주체',owner),
        ('발생 조건',fact_text(task.get('trigger_and_requirements'))),
        ('입력 데이터',fact_text(profile.get('input_data') or task.get('related_internal_data_and_policies'))),
        ('수행 과정',fact_text(task.get('procedure'))),
        ('판단 기준',fact_text(profile.get('decision_criteria'))),
        ('예외 상황',fact_text(profile.get('exceptions'))),
        ('결과물',fact_text(task.get('deliverables_and_results'))),
        ('결과물 사용 주체',fact_text(profile.get('output_users'))),
        ('업무 빈도',fact_text(profile.get('frequency'))),
        ('소요 시간',fact_text(profile.get('duration'))),
        ('근거 자료',fact_text(profile.get('source_materials') or task.get('related_internal_data_and_policies'))),
    ]


def table_html(rows):
    def escaped(text):return html.escape(str(text)).replace('\n','<br>')
    return '<table class="task-definition"><thead><tr><th>정의 항목</th><th>업무 내용</th></tr></thead><tbody>'+''.join(
        '<tr><td>'+escaped(label)+'</td><td>'+escaped(value)+'</td></tr>' for label,value in rows)+'</tbody></table>'
