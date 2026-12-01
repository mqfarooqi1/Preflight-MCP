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
Stage = Literal["control", "test", "remediation", "retest"]
State = Literal["open", "decided", "closed"]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Workflow(_Record):
    trigger: str
    data: str
    actions: str
    approval: str
    recovery: str


class WorkflowChange(_Record):
    before: str
    after: str


class TestAttempt(_Record):
    owner: str
    control: str
    outcome: Outcome
    evidence: str
    control_version: int | None = Field(default=None, ge=0)
    recorded_at: str | None = None
    withdrawn_at: str | None = Field(
        default=None, description="When the result was withdrawn. A withdrawn result does not "
                                  "count, but stays in the history.")
    withdrawal_reason: str | None = None


class Check(_Record):
    id: str
    severity: Severity
    question: str
    scenario: str
    owner: str | None
    control: str | None
    outcome: Outcome | None
    evidence: str | None
    custom: bool = False
    control_version: int = Field(default=0, ge=0, description="The version of the current control.")
    attempts: list[TestAttempt] = Field(default_factory=list)


class Decision(_Record):
    reviewer: str
    decision: DecisionWord
    reason: str
    recorded_at: str
    open_blockers: list[str]
    open_findings: list[str]


class Closure(_Record):
    reviewer: str
    reason: str
    closed_at: str


class OmittedCustomCheck(_Record):
    id: str
    question: str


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
    workflow_diff: dict[str, WorkflowChange] | None = None
    revision_reason: str | None = None
    omitted_custom_checks: list[OmittedCustomCheck] = Field(default_factory=list)
    closed: Closure | None = Field(
        default=None, description="Set when the review was closed without a decision.")
    signature: str | None = Field(
        default=None,
        description="Stateless mode only: Preflight's signature over the rest of the record.")


class Progress(BaseModel):
    total: int
    open: int
    passed: int
    failed: int
    inconclusive: int
    untested: int


class ReviewStatus(BaseModel):
    review: ReviewRecord
    state: State = Field(
        description="open, decided (frozen by a decision) or closed (frozen without one).")
    recommendation: Recommendation
    open_findings: list[str] = Field(description="Checks that have not passed yet.")
    open_blockers: list[str] = Field(description="Blocker checks that have not passed yet.")
    progress: Progress


class NextQuestion(BaseModel):
    done: bool = Field(description="True when every check has passed.")
    stage: Stage | None = Field(
        default=None,
        description="control: name an owner and a control. test: run the scenario and report. "
                    "remediation: update a failed control. retest: test again after remediation "
                    "or an inconclusive result.")
    question: str | None = None
    check: Check | None = None
    deferred_check_ids: list[str] = Field(default_factory=list)
    blocked_by_deferral: bool = Field(
        default=False, description="True when deferral hides every remaining open check.")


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
    state: State
    recommendation: Recommendation
    decision: DecisionWord | None


class ReviewList(BaseModel):
    reviews: list[ReviewSummary]
