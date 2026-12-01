from typing import Literal
from pydantic import BaseModel, Field, ConfigDict


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Segment(StrictModel):
    location: str
    text: str


class SourceDocument(BaseModel):
    source_id: str
    platform: str
    document_type: str = 'document'
    title: str = ''
    url: str
    parent_id: str | None = None
    discovery_path: list[str] = Field(default_factory=list)
    discovery_method: str = 'explicit_link'
    discovery_evidence: list[dict] = Field(default_factory=list)
    raw_content: str = ''
    normalized_content: str = ''
    segments: list[Segment] = Field(default_factory=list)
    metadata: dict = Field(default_factory=dict)
    relations: list[dict] = Field(default_factory=list)
    outgoing_links: list[str] = Field(default_factory=list)
    created_at: str | None = None
    updated_at: str | None = None
    fetched_at: str = ''
    access_status: str = 'DISCOVERED'
    processing_status: str = 'QUEUED'
    analysis_status: str = 'NOT_TESTED'
    content_hash: str = ''


class Citation(StrictModel):
    source_id: str
    location: str
    quote: str


class Fact(StrictModel):
    value: str
    status: Literal['FACT', 'INFERRED', 'UNKNOWN']
    evidence: list[Citation]


class TaskDefinition(StrictModel):
    task_id: str
    department_name: str | None
    owner_roles: list[str]
    collaborating_departments: list[str]
    task_category: str | None
    # The eight required fields. Every field carries its own citations.
    task_name: Fact
    definition_and_purpose: Fact
    related_internal_data_and_policies: list[Fact]
    trigger_and_requirements: Fact
    main_activities: list[Fact]
    target_and_scope: Fact
    procedure: list[Fact]
    deliverables_and_results: list[Fact]
    classification_evidence: list[Citation]
    operational_status: Literal['OBSERVED', 'REQUIRED', 'PLANNED', 'INFERRED', 'REVIEW']
    missing_information: list[str]
    unresolved_conflicts: list[str]
    approval_roles: list[Fact]
    review_roles: list[Fact]
    parent_task_id: str | None
    related_task_ids: list[str]


TASK_FIELDS = ['task_name', 'definition_and_purpose', 'related_internal_data_and_policies',
               'trigger_and_requirements', 'main_activities', 'target_and_scope', 'procedure',
               'deliverables_and_results']
TASK_LABELS = ['업무명', '업무 정의 및 목적', '관련 사내 데이터 및 규정', '업무 발생 근거 및 수행 요건',
               '주요 업무 내용', '업무 수행 대상 및 범위', '업무 수행 절차', '주요 산출물 및 결과']


class Candidate(StrictModel):
    reference_text: str
    source_location: str
    candidate_title: str | None
    candidate_platform: str | None
    identifiers: list[str]
    suggested_queries: list[str]
    reason_for_discovery: str
    expected_information: str


class ReferenceReport(StrictModel):
    candidates: list[Candidate]


class Signal(StrictModel):
    task_hint: str
    department: str | None
    roles: list[str]
    activity: Fact
    trigger: Fact
    inputs_and_policies: list[Fact]
    procedure: list[Fact]
    outputs: list[Fact]
    operational_status: Literal['OBSERVED', 'REQUIRED', 'PLANNED', 'INFERRED', 'REVIEW']


class DocumentAnalysis(StrictModel):
    summary: str
    document_category: str
    department_candidates: list[Fact]
    role_candidates: list[Fact]
    task_signals: list[Signal]
    semantic_references: list[Candidate]
    missing_information: list[str]


class Department(StrictModel):
    name: str
    purpose: Fact
    responsibilities: list[Fact]
    roles: list[str]
    collaborating_departments: list[str]


class Organization(StrictModel):
    company_name: str | None
    purpose: Fact
    departments: list[Department]
    missing_information: list[str]


class TaskGroup(StrictModel):
    name: str
    signal_ids: list[str]
    merge_reason: str


class TaskGroups(StrictModel):
    groups: list[TaskGroup]
    excluded_signal_ids: list[str]
    exclusion_reason: str


class TaskPartGroup(StrictModel):
    name: str
    part_ids: list[str]
    reason: str


class TaskReplacement(StrictModel):
    source_task_ids: list[str]
    groups: list[TaskPartGroup]
    reason: str


class TaskReorganization(StrictModel):
    replacements: list[TaskReplacement]
    unchanged_reason: str


class StandardTaskProfile(StrictModel):
    task_id: str
    input_data: Fact
    decision_criteria: Fact
    exceptions: Fact
    output_users: Fact
    frequency: Fact
    duration: Fact
    source_materials: Fact


class StandardTaskProfiles(StrictModel):
    profiles: list[StandardTaskProfile]


class StandardProfileFinding(StrictModel):
    task_id: str
    unsupported_fields: list[Literal['input_data','decision_criteria','exceptions','output_users','frequency','duration','source_materials']]
    reason: str


class StandardProfileReview(StrictModel):
    findings: list[StandardProfileFinding]


class TaskCandidateDecision(StrictModel):
    group_id: str
    decision: Literal['DEFINE','NEEDS_EVIDENCE','EXCLUDE']
    reason: str
    evidence: list[Citation]


class TaskCandidateReview(StrictModel):
    decisions: list[TaskCandidateDecision]


class Review(StrictModel):
    verdict: Literal['SUPPORTED', 'PARTIAL', 'UNSUPPORTED', 'CONFLICT']
    field_findings: list[str]
    conflicts: list[str]
    missing_queries: list[str]


class FieldPatch(StrictModel):
    field: Literal['task_name', 'definition_and_purpose', 'related_internal_data_and_policies',
                   'trigger_and_requirements', 'main_activities', 'target_and_scope', 'procedure',
                   'deliverables_and_results']
    facts: list[Fact]


class TaskPatch(StrictModel):
    changes: list[FieldPatch]
    reason: str


class DuplicateTasks(StrictModel):
    task_ids: list[str]
    reason: str


class InventoryReview(StrictModel):
    possible_duplicates: list[DuplicateTasks]
    uncovered_source_ids: list[str]
    classification_findings: list[str]
    missing_queries: list[str]


class HealthResult(BaseModel):
    service: str
    status: str
    detail: str
