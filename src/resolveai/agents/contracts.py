from enum import StrEnum
from typing import Generic, TypeVar, Annotated

from pydantic import Field, StringConstraints, JsonValue, StrictBool

from resolveai.models.domain import Category, Identifier, Incident, KnowledgeArticle, Model, Priority, Risk, Severity
from resolveai.rag.models import RetrievalResponse
from resolveai.tools.contracts import DiagnosticResult, PolicyDecision, ProposedAction, VerificationResult
from resolveai.agents.gateway import Failure
from resolveai.agents.evidence_assessment import EvidenceAssessment, Hypothesis, Agreement
from resolveai.agents.evidence_requirements import EvidenceConcern

Brief = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Confidence = Annotated[float, Field(strict=True, ge=0, le=1)]


class Disposition(StrEnum):
    CONTINUE = "continue_investigation"
    AWAIT_INFO = "await_information"
    ESCALATE = "escalate"
    AWAIT_APPROVAL = "await_approval"
    PROPOSE = "propose_action"
    RESOLVE = "recommend_resolution"


class AgentContext(Model):
    incident: Incident
    workflow_id: Identifier
    correlation_id: Identifier
    target_type: Category
    target_version: int = Field(ge=0)
    critical_floor: bool = False


class TriageOutput(Model):
    category: Category
    confidence: Confidence
    severity: Severity
    priority: Priority
    symptoms: list[Brief] = Field(max_length=8)
    target_references: list[Identifier] = Field(max_length=3)
    missing_information: list[Brief] = Field(max_length=8)
    clarification_questions: list[Brief] = Field(max_length=5)
    contradictory: StrictBool
    rationale: Brief


class KnowledgeOutput(Model):
    query: str = Field(max_length=4000)
    retrieval: RetrievalResponse
    articles: list[KnowledgeArticle] = Field(max_length=10)


class ToolChoice(Model):
    tool_id: Identifier
    target_id: Identifier | None = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)


class DiagnosticPlan(Model):
    tools: list[ToolChoice] = Field(min_length=1, max_length=4)


class ObservationCitation(Model):
    evidence_id: Identifier
    field: Identifier
    value: JsonValue


class Diagnosis(Model):
    root_cause: Brief
    hypothesis_code: Hypothesis | None = None
    missing_evidence_fields: list[Brief] = Field(default_factory=list, max_length=8)
    confidence: Confidence
    evidence_ids: list[Identifier] = Field(max_length=12)
    support: list[ObservationCitation] = Field(min_length=1, max_length=12)
    alternatives: list[Brief] = Field(max_length=4)
    missing_information: list[Brief] = Field(max_length=5, description="Facts whose absence prevents a probable diagnosis")
    optional_follow_up: list[Brief] = Field(default_factory=list, max_length=5, description="Useful later context that does not prevent the current probable diagnosis")
    contradictory: StrictBool
    rationale: Brief


class DiagnosticOutput(Model):
    observations: list[DiagnosticResult] = Field(max_length=12)
    diagnosis: Diagnosis | None = None
    assessment: EvidenceAssessment | None = None
    agreement: Agreement | None = None
    concerns: list[EvidenceConcern] = Field(default_factory=list)


class Citation(Model):
    article_id: Identifier
    version: int = Field(ge=1)


class AbstentionReason(StrEnum):
    MISSING_EVIDENCE = "missing_evidence"
    CONTRADICTORY_EVIDENCE = "contradictory_evidence"
    UNSUPPORTED_ACTION = "unsupported_action"
    UNRESOLVED_PRECONDITION = "unresolved_precondition"


class ResolutionDraft(Model):
    action: ToolChoice | None
    abstention_reason: AbstentionReason | None = None
    evidence_ids: list[Identifier] = Field(max_length=12)
    article_references: list[Citation] = Field(max_length=10)
    expected_outcome: Brief
    verification_tools: list[Identifier] = Field(max_length=9)
    proposed_risk: Risk
    risks: list[Brief] = Field(max_length=5)
    preconditions: list[Brief] = Field(max_length=5)
    rationale: Brief


class ResolutionOutput(Model):
    concerns: list[EvidenceConcern] = Field(default_factory=list)
    proposal: ProposedAction
    draft: ResolutionDraft
    policy: PolicyDecision


class ValidationOutput(Model):
    verification: VerificationResult
    observations: list[DiagnosticResult] = Field(max_length=12)


T = TypeVar("T")


class AgentResult(Model, Generic[T]):
    agent: Identifier
    status: Annotated[str, StringConstraints(pattern=r"^(OK|FAILED)$")]
    structured: T | None = None
    confidence: Confidence | None = None
    evidence_references: list[Identifier] = Field(default_factory=list, max_length=30)
    rationale: Brief
    disposition: Disposition
    missing_information: list[Brief] = Field(default_factory=list, max_length=8)
    error: Failure | None = None
    security_indicator: bool = False
    duration_ms: int = Field(ge=0)


TriageResult = AgentResult[TriageOutput]
KnowledgeResult = AgentResult[KnowledgeOutput]
DiagnosticAgentResult = AgentResult[DiagnosticOutput]
ResolutionResult = AgentResult[ResolutionOutput]
ValidationAgentResult = AgentResult[ValidationOutput]
