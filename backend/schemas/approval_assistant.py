from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


Recommendation = Literal[
    "recommend_approval",
    "request_correction",
    "recommend_rejection",
    "unable_to_verify",
]


class ApprovalAnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision_id: str = Field(min_length=1, max_length=128)


class ApprovalSourceEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_name: str
    value: str
    page_number: int | None = Field(default=None, ge=1)
    excerpt: str | None = Field(default=None, max_length=240)


class ApprovalFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Literal["blocking", "warning", "info"]
    field_name: str | None = None
    line_number: int | None = Field(default=None, ge=1)
    message: str
    original_value: Any | None = None
    submitted_value: Any | None = None
    expected_value: Any | None = None
    evidence: list[ApprovalSourceEvidence] = Field(default_factory=list)
    recommended_correction: str | None = None


class ApprovalAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str
    revision_id: str
    recommendation: Recommendation
    summary: str
    verified_fields: list[str] = Field(default_factory=list)
    unverified_fields: list[str] = Field(default_factory=list)
    blocking_errors: list[ApprovalFinding] = Field(default_factory=list)
    warnings: list[ApprovalFinding] = Field(default_factory=list)
    affected_fields: list[str] = Field(default_factory=list)
    source_document_values: dict[str, Any] = Field(default_factory=dict)
    ai_candidate_values: dict[str, Any] = Field(default_factory=dict)
    original_ai_extracted_values: dict[str, Any] = Field(default_factory=dict)
    employee_submitted_values: dict[str, Any] = Field(default_factory=dict)
    employee_comment: str = Field(default="", max_length=1000)
    manual_corrections: list[dict[str, Any]] = Field(default_factory=list)
    previous_correction_requests: list[dict[str, Any]] = Field(default_factory=list)
    expected_values: dict[str, Any] = Field(default_factory=dict)
    source_evidence: list[ApprovalSourceEvidence] = Field(default_factory=list)
    recommended_corrections: list[str] = Field(default_factory=list)
    employee_feedback_note: str | None = None
    processing_method: str
    analysis_duration_ms: int = Field(ge=0)
    analyzed_at: str
    cache_hit: bool = False
