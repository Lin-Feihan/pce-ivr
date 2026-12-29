"""Phase 1 contracts. Runtime requests deliberately exclude evaluation labels."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Precision(Model):
    mode: Literal["exact", "half_up", "half_even"] = "exact"
    places: int = Field(0, ge=0, le=18)
    allow_approx: bool = False


class FinancialFact(Model):
    value: str | None = None
    direction: Literal["increase", "decrease", "flat"] | None = None
    entity: str | None = None
    role: str | None = None
    concept: str | None = None
    scope: str | None = None
    period: (
        Literal["FY", "CY", "Q", "YTD", "TTM", "LTM", "instant", "interval"] | None
    ) = None
    start: date | None = None
    end: date | None = None
    unit: str | None = None
    currency: str | None = None
    scale: Literal["one", "thousand", "million", "billion"] = "one"
    approximate: bool = False
    disclosed_places: int | None = Field(None, ge=0, le=18)
    kind: Literal["historical", "forecast", "assumption"] = "historical"
    share_class: str | None = None
    prices: Literal["nominal", "real"] | None = None
    tax: Literal["pre", "post"] | None = None
    ownership: Literal["firm", "equity"] | None = None
    measure: str | None = None
    # Explicit earnings/flow basis, separate from the reported observation date.
    measurement_period: Literal["FY", "CY", "Q", "YTD", "TTM", "LTM"] | None = None


class Evidence(Model):
    text: str
    source: str
    extraction: str
    verified_by: str | None = None
    independent: bool | None = None
    document: str | None = None
    version: str | None = None
    supersedes: str | None = None
    published: datetime | None = None
    kind: str | None = None
    url: str | None = None
    http_status: int | None = None
    facts: dict[str, FinancialFact] = {}


class Reference(Model):
    evidence: str
    document: str | None = None
    quote: str | None = None
    offset: int | None = Field(None, ge=0)


class Binding(Model):
    evidence: str
    field: str
    attribution_confirmed: bool = False
    used_version: str | None = None


class CalculationPolicy(Model):
    definition_source: str | None = None
    baseline: date | None = None
    adjustments: dict[str, Literal[-1, 1]] | None = None
    adjustments_complete: bool = False
    variant: str | None = None
    valuation_date: date | None = None
    output_participants: dict[str, str] = Field(default_factory=dict)
    schedules: dict[str, list[str]] = Field(default_factory=dict)


class Calculation(CalculationPolicy):
    formula: str
    observed: str | None = None
    inputs: dict[str, str]
    result: FinancialFact


class Claim(Model):
    id: str
    conditions: list[str] = Field(default_factory=list)
    version: int = Field(0, ge=0)
    text: str
    extraction: str
    facts: dict[str, FinancialFact] = {}
    bindings: dict[str, Binding] = {}
    citations: list[Reference] = []
    calculation: Calculation | None = None
    downstream: list[str] = []


class CertificationProfile(Model):
    name: str
    required: list[str]
    optional: list[str] = []


class VerificationContext(Model):
    case_id: str
    synthetic: bool
    level: Literal[1, 2] = 1
    claim: Claim
    evidence: dict[str, Evidence]
    profiles: list[CertificationProfile]
    aliases: dict[str, str] = {}
    precision: dict[str, Precision] = {}
    cutoff: datetime | None = None
    allowed_sources: list[str] | None = None
    versions: dict[str, str] = {}
    require_links: bool = False
    check_http: bool = False
    allow_mixed_versions: bool = False
    max_repairs: int = Field(2, ge=0, le=2)

    @model_validator(mode="after")
    def unique(self):
        if not self.profiles or len({p.name for p in self.profiles}) != len(
            self.profiles
        ):
            raise ValueError("Specify unique profiles")
        if any(v in self.aliases for v in self.aliases.values()):
            raise ValueError("Map aliases directly to canonical IDs")
        return self


class RuleSpec(Model):
    id: str
    name: str
    active: bool
    dependencies: list[str] = []
    version: str = "1.0"
    method: str = "D"


class VerificationResult(Model):
    evidence_ids: list[str] = []
    rule: str
    target: str
    verdict: Literal["PASS", "FAIL", "UNRESOLVED"] | None = None
    status: Literal["COMPLETED", "N/A", "NOT_EVALUATED", "BLOCKED", "SYSTEM_ERROR"] = (
        "COMPLETED"
    )
    code: str
    feedback: str
    root: list[str] = []
    expected: str | None = None
    native_bool: bool | None = None
    decision_method: str = "D"
    extraction_method: list[str] = []


class CertificationResult(Model):
    issues: list[str]
    decision: Literal["CERTIFIED", "REJECTED", "UNRESOLVED", "SUSPENDED"]
    required: list[str]
    completed: list[str]
    uncovered: list[str]
    failed: list[str]


class Attempt(Model):
    claim: Claim
    results: list[VerificationResult]
    decisions: dict[str, CertificationResult]


class RepairRecord(Model):
    actions: list[str]
    candidate: Claim
    affected_claims: list[str]
    text_status: str = "UNCHANGED_ORIGINAL_TEXT_REVIEW_REQUIRED"
    independent_evaluation: str = "PENDING"


class VerificationHistory(Model):
    run_id: str
    timestamp: datetime
    runtime: dict[str, str]
    request: VerificationContext
    rules: list[RuleSpec]
    attempts: list[Attempt] = []
    repairs: list[RepairRecord] = []
    repair_rounds: int = 0
    technical_retries: int = 0
    stop_reason: str = ""
    final: dict[str, CertificationResult] = {}
    scope: str = "Structured fields only; no certification of narrative text."
