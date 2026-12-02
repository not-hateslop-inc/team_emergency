"""Validated measurement, scoring and workflow contracts (seconds, hours, explicit currency)."""
import math
from typing import Literal, Any
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Quantity(Model):
    value: float | None = None
    unit: str
    evidence_type: Literal['MEASURED','RECORDED','USER_PROVIDED','ESTIMATED','SIMULATED','UNKNOWN'] = 'UNKNOWN'
    source_ids: list[str] = Field(default_factory=list)
    method: str = ''
    period: str = ''
    sample_size: int = Field(default=0, ge=0)
    assumptions: list[str] = Field(default_factory=list)
    confidence_interval: tuple[float, float] | None = None
    recorded_at: str = ''
    version: str = '1'

    @model_validator(mode='after')
    def evidence(self):
        if (self.value is None) != (self.evidence_type == 'UNKNOWN'):
            raise ValueError('Missing values must be UNKNOWN; known values require provenance')
        if self.value is not None and self.value < 0:
            raise ValueError('Measurements cannot be negative')
        if self.evidence_type != 'UNKNOWN' and not self.method:
            raise ValueError('A measurement/source method is required')
        if self.evidence_type in ('ESTIMATED','SIMULATED') and not self.assumptions:
            raise ValueError('Estimated/simulated values require assumptions')
        if self.confidence_interval and (self.value is None or not self.confidence_interval[0] <= self.value <= self.confidence_interval[1]):
            raise ValueError('Invalid confidence interval')
        return self


class Labor(Model):
    role: str
    worker_alias: str
    phase: Literal['preparation','search','processing','review','approval','correction','exception','fallback','management']
    seconds: float = Field(ge=0)


class Baseline(Model):
    case_id: str = ''
    elapsed_seconds: Quantity
    labor: list[Labor]
    annual_volume: Quantity
    hourly_rates: dict[str, Quantity] = Field(default_factory=dict)
    currency: str = 'KRW'
    direct_cost: Quantity
    output: Any = None
    source_ids: list[str] = Field(default_factory=list)
    evidence_type: Literal['MEASURED','RECORDED','USER_PROVIDED','ESTIMATED','SIMULATED']
    method: str

    @model_validator(mode='after')
    def units(self):
        if self.elapsed_seconds.unit != 'seconds' or self.annual_volume.unit != 'cases/year' or self.direct_cost.unit != self.currency:
            raise ValueError('Use seconds, cases/year and the declared currency')
        if any(q.unit != self.currency+'/hour' for q in self.hourly_rates.values()):
            raise ValueError('Hourly rates must use currency/hour')
        quantities=[self.elapsed_seconds,self.annual_volume,self.direct_cost,*self.hourly_rates.values()]
        if self.evidence_type not in ('SIMULATED','ESTIMATED') and any(q.evidence_type in ('SIMULATED','ESTIMATED') for q in quantities):
            raise ValueError('Assumed quantities cannot become real baseline data')
        if not self.method:raise ValueError('Baseline provenance is required')
        return self


class Criterion(Model):
    score: float | None = Field(default=None, ge=0, le=100)
    evidence_type: Literal['RECORDED','USER_PROVIDED','ESTIMATED','UNKNOWN'] = 'UNKNOWN'
    rationale: str = ''
    source_ids: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def supported(self):
        if (self.score is None) != (self.evidence_type == 'UNKNOWN'):
            raise ValueError('Unknown criteria cannot have a score')
        if self.score is not None and not self.rationale:raise ValueError('Score justification required')
        return self


class Risk(Model):
    name: str
    probability: float = Field(ge=0,le=1)
    impact: int = Field(ge=1,le=5)
    detectability: float = Field(ge=0,le=1)
    mitigation: str
    residual_risk: str
    human_approval_required: bool = True
    unresolved: bool = True
    evidence: list[str] = Field(default_factory=list)


class Step(Model):
    step_id: str
    tool: str
    execution_type: Literal['DETERMINISTIC_CODE','RULE_BASED_AUTOMATION','LLM_TRANSFORMATION','LLM_REASONING',
        'RETRIEVAL_AUGMENTED_GENERATION','EXTERNAL_TOOL_EXECUTION','HUMAN_APPROVAL','HUMAN_EXECUTION']
    depends_on: list[str] = Field(default_factory=list)
    arguments: dict = Field(default_factory=dict)
    condition: dict | None = None
    retries: int = Field(default=0,ge=0,le=2)


class Prototype(Model):
    template: str
    objective: str
    activity_ids: list[str]
    workflow_steps: list[Step]
    input_schema: dict
    output_schema: dict
    required_tools: list[str]
    required_permissions: list[str] = Field(default_factory=lambda:['local_read'])
    validation_rules: list[str] = Field(default_factory=list)
    quality_requirements: dict = Field(default_factory=dict)
    exception_handlers: list[str] = Field(default_factory=lambda:['stop_and_record'])
    human_approval_points: list[str] = Field(default_factory=list)
    timeout_seconds: float = Field(default=30,gt=0,le=300)
    budget_limit_usd: float = Field(default=0,ge=0)
    max_input_bytes: int = Field(default=500000,gt=0,le=2000000)
    max_output_bytes: int = Field(default=1000000,gt=0,le=4000000)
    security_constraints: list[str] = Field(default_factory=lambda:['read_only','allowlisted_tools','no_generated_code'])
    test_cases: list[dict] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    version: str = '1'
    implementation_version: str = ''
    source_scope: Literal['legacy_analysis','stored_company'] = 'legacy_analysis'

    @model_validator(mode='after')
    def dag(self):
        ids=[s.step_id for s in self.workflow_steps]
        if not ids or len(ids)!=len(set(ids)):raise ValueError('Unique nonempty workflow required')
        remaining={s.step_id:set(s.depends_on) for s in self.workflow_steps};done=set()
        if any(not v<=set(ids) for v in remaining.values()):raise ValueError('Unknown dependency')
        while remaining:
            ready={k for k,v in remaining.items() if v<=done}
            if not ready:raise ValueError('Workflow contains a cycle')
            done |= ready;remaining={k:v for k,v in remaining.items() if k not in ready}
        if set(self.required_tools)!={s.tool for s in self.workflow_steps}:raise ValueError('Tool manifest mismatch')
        return self


class QualityPolicy(Model):
    min_quality: float = Field(default=0.95,ge=0,le=1)
    min_acceptance: float = Field(default=0.95,gt=0,le=1)
    min_cases: int = Field(default=30,ge=2)
    noninferiority_margin: float = Field(default=0.02,ge=0,le=1)
    required_gates: list[str] = Field(default_factory=lambda:['no_sensitive_leak','no_critical_error','complete_output','permission_compliant'])
    quality_method: Literal['exact','numeric','classification','human_rubric','llm_rubric'] = 'exact'
    absolute_tolerance: float = Field(default=0,ge=0)
    relative_tolerance: float = Field(default=0,ge=0)


class Case(Model):
    case_id: str
    split: Literal['DEVELOPMENT','VALIDATION','FINAL']
    case_type: Literal['NORMAL_CASE','COMPLEX_CASE','EDGE_CASE','MISSING_DATA_CASE','CONFLICTING_DATA_CASE',
        'INVALID_INPUT_CASE','POLICY_VIOLATION_CASE','TOOL_FAILURE_CASE'] = 'NORMAL_CASE'
    inputs: dict
    expected: Any = None
    requirements: list[str] = Field(default_factory=list)
    evidence_type: Literal['RECORDED','USER_PROVIDED','SIMULATED']
    source_ids: list[str] = Field(default_factory=list)
    frequency_weight: float = Field(default=1,gt=0)
    difficulty: dict = Field(default_factory=dict)
    risk_level: str = 'UNKNOWN'
    privacy_status: Literal['MASKED','PUBLIC','LOCAL_ONLY'] = 'LOCAL_ONLY'


class Capacity(Model):
    role: str
    department: str
    workdays: float = Field(gt=0,le=366)
    hours_per_day: float = Field(gt=0,le=24)
    leave_training_hours: float = Field(default=0,ge=0)
    fixed_hours: float = Field(default=0,ge=0)
    utilization: float = Field(gt=0,le=1)
    reserve_fraction: float = Field(default=0,ge=0,lt=1)
    minimum_fte: float = Field(default=0,ge=0)
    available_fte: float | None = Field(default=None,ge=0)
    peak_fte: float = Field(default=0,ge=0)
    compatible_roles: list[str] = Field(default_factory=list)
    evidence_type: Literal['RECORDED','USER_PROVIDED','ESTIMATED','SIMULATED'] = 'USER_PROVIDED'
    source: str

    @model_validator(mode='after')
    def positive(self):
        if self.effective_hours<=0:raise ValueError('Effective hours must be positive')
        return self

    @property
    def effective_hours(self):
        return (self.workdays*self.hours_per_day-self.leave_training_hours-self.fixed_hours)*self.utilization*(1-self.reserve_fraction)
