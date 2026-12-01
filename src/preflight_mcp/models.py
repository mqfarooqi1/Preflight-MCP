"""Typed tool inputs and outputs.

Returning these models, rather than bare dicts, gives every tool an output
schema and structured content, so a client knows the shape of what comes
back. ReviewRecord mirrors the engine's record field for field: in stateless
mode the client sends it back, and its JSON must be exactly what was signed.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Template = Literal["customer_support", "document_search", "internal_operations"]
Severity = Literal["blocker", "major"]
Outcome = Literal["passed", "failed", "inconclusive"]
DecisionWord = Literal["approve", "approve with conditions", "hold"]
Recommendation = Literal["blocked", "ready with conditions", "ready for review"]
Stage = Literal["control", "test", "retest"]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Workflow(_Record):
    trigger: str
    data: str
    actions: str
    approval: str
    recovery: str


class Check(_Record):
    id: str
    severity: Severity
    question: str
    scenario: str
    owner: str | None
    control: str | None
    outcome: Outcome | None
    evidence: str | None


class Decision(_Record):
    reviewer: str
    decision: DecisionWord
    reason: str
    recorded_at: str
    open_blockers: list[str]
    open_findings: list[str]


class ReviewRecord(_Record):
    """A whole review. In stateless mode, pass it back exactly as returned."""

    id: str
    title: str
    template: Template
    workflow: Workflow
    checks: list[Check]
    created_at: str
    updated_at: str
    decision: Decision | None
    previous_id: str | None
    changes: list[str]
    signature: str | None = Field(
        default=None,
        description="Stateless mode only: Preflight's signature over the rest of the record.")


class ReviewStatus(BaseModel):
    review: ReviewRecord
    recommendation: Recommendation
    open_findings: list[str] = Field(description="Checks that have not passed yet.")


class NextQuestion(BaseModel):
    done: bool = Field(description="True when every check has passed.")
    stage: Stage | None = Field(
        default=None,
        description="control: name an owner and a control. test: run the scenario and report. "
                    "retest: the last result failed or was inconclusive.")
    question: str | None = None
    check: Check | None = None


class Brief(BaseModel):
    markdown: str


class TemplateCheck(BaseModel):
    id: str
    severity: Severity
    question: str


class TemplateInfo(BaseModel):
    name: Template
    checks: list[TemplateCheck]


class Templates(BaseModel):
    templates: list[TemplateInfo]


class ReviewSummary(BaseModel):
    id: str
    title: str
    template: Template
    created_at: str
    updated_at: str
    previous_id: str | None
    recommendation: Recommendation
    decision: DecisionWord | None


class ReviewList(BaseModel):
    reviews: list[ReviewSummary]
