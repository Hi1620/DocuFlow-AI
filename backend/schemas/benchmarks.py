from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

class ManualBenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "record", "complete"]
    sample_document_reference: str
    run_id: str | None = None
    duration_seconds: float | None = Field(default=None, gt=0)
    time_basis: Literal["active_work", "elapsed_wall_clock"] = "elapsed_wall_clock"


class AIBenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["start", "complete"]
    sample_document_reference: str | None = None
    run_id: str | None = None
    document_id: str | None = None
    paired_manual_run_id: str | None = None


class PairBenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manual_run_id: str
    ai_run_id: str
    output_requirements_confirmed: bool = False


class ProjectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    documents_per_day: float = Field(ge=0)
    working_days_per_month: int = Field(ge=0, le=31)
    employee_hourly_cost_inr: float = Field(ge=0)
