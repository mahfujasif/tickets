from typing import Annotated, Literal

from pydantic import ConfigDict, Field, StringConstraints, model_validator

from resolveai.models.domain import Category, Identifier, Model, Risk, new_id

Limit = Annotated[int, Field(strict=True, ge=1, le=10)]
Score = Annotated[float, Field(ge=0, le=1)]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
METHOD = "tfidf-cosine-v1"


class RetrievalConfig(Model):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    top_k: Limit = 3
    min_score: Annotated[float, Field(gt=0, le=1)] = 0.40
    category_fallback: bool = True
    include_cross_category: bool = True
    fallback_margin: Score = 0.10


class RetrievalRequest(Model):
    query: Annotated[str, StringConstraints(max_length=4000)]
    incident_id: Identifier | None = None
    predicted_category: Category | None = None
    limit: Limit | None = None
    correlation_id: Identifier = Field(default_factory=new_id)


class Evidence(Model):
    article_id: Identifier
    version: int = Field(ge=1)
    title: Annotated[str, StringConstraints(min_length=1, max_length=4000)]
    category: Category
    risk: Risk
    section: str
    excerpt: Annotated[str, StringConstraints(min_length=1, max_length=600)]
    score: Score
    rank: int = Field(ge=1)
    retrieval_method: Literal["tfidf-cosine-v1"] = METHOD


class IndexMetadata(Model):
    method: Literal["tfidf-cosine-v1"] = METHOD
    knowledge_base_version: Fingerprint
    fingerprint: Fingerprint
    article_count: int = Field(ge=0)
    vocabulary_size: int = Field(ge=0)
    tokenisation: str
    field_weights: dict[str, int]
    configuration: RetrievalConfig


class RetrievalResponse(Model):
    correlation_id: Identifier
    incident_id: Identifier | None
    evidence: list[Evidence] = Field(max_length=10)
    retrieval_method: Literal["tfidf-cosine-v1"] = METHOD
    knowledge_base_version: Fingerprint | None
    index_fingerprint: Fingerprint | None
    predicted_category: Category | None
    applied_filters: list[Category]
    fallback_used: bool
    fallback_reason: Literal["below_threshold", "stronger_global_evidence"] | None = None
    threshold: Annotated[float, Field(gt=0, le=1)]
    limit: Limit
    insufficient_evidence: bool
    reason: Literal["relevant", "empty_query", "empty_knowledge_base", "unknown_vocabulary",
                    "below_threshold", "category_mismatch", "repository_unavailable", "retrieval_failure"]
    duration_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def consistent(self):
        if self.insufficient_evidence != (not self.evidence) or (self.reason == "relevant") != bool(self.evidence):
            raise ValueError("Evidence and coverage status disagree")
        if len(self.evidence) > self.limit or any(item.score < self.threshold for item in self.evidence):
            raise ValueError("Evidence exceeds retrieval bounds")
        if [item.rank for item in self.evidence] != list(range(1, len(self.evidence)+1)):
            raise ValueError("Evidence ranks must be consecutive")
        if self.fallback_used != bool(self.fallback_reason):
            raise ValueError("Fallback reason must match fallback status")
        return self
