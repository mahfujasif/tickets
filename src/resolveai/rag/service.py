import hashlib
import json
import logging
from pathlib import Path
from time import perf_counter
from typing import Callable

from resolveai.config.settings import Settings
from resolveai.models.domain import Category, utc_now
from resolveai.rag.engine import RetrievalEngine, TfidfEngine, tokenize
from resolveai.rag.models import RetrievalConfig, RetrievalRequest, RetrievalResponse
from resolveai.rag.repository import KnowledgeRepository, KnowledgeRepositoryError, read_corpus
from resolveai.security.redaction import redact


class KnowledgeRetrievalService:
    def __init__(self, path: Path, config: RetrievalConfig, *,
                 engine_factory: Callable[[KnowledgeRepository, RetrievalConfig], RetrievalEngine] = TfidfEngine,
                 logger: logging.Logger | None = None):
        self.path = Path(path)
        self.config = config
        self.engine_factory = engine_factory
        self.logger = logger or logging.getLogger("resolveai.operations")
        self._source_digest = None
        self._engine = None

    @classmethod
    def from_settings(cls, settings: Settings, **kwargs):
        return cls(settings.dataset_path / "knowledge_base" / "articles.json",
                   RetrievalConfig(top_k=settings.retrieval_top_k,
                                   min_score=settings.retrieval_min_score,
                                   category_fallback=settings.retrieval_category_fallback,
                                   include_cross_category=settings.retrieval_cross_category),
                   **kwargs)

    def index_metadata(self):
        return self._refresh().metadata.model_copy(deep=True)

    def _refresh(self):
        try:
            content = read_corpus(self.path)
            digest = hashlib.sha256(content).hexdigest()
            if (self._engine is None or digest != self._source_digest
                    or self._engine.metadata.configuration != self.config):
                repository = KnowledgeRepository.from_bytes(content)
                engine = self.engine_factory(repository, self.config)
                self._engine, self._source_digest = engine, digest
            return self._engine
        except Exception:
            # A failed reload must never return stale evidence.
            self._engine, self._source_digest = None, None
            raise

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        request = RetrievalRequest.model_validate(request.model_dump())
        started = perf_counter()
        limit = min(request.limit or self.config.top_k, self.config.top_k)
        filters = []
        fallback_reason = None
        ranked = []
        metadata = None
        reason = "retrieval_failure"
        try:
            engine = self._refresh()
            metadata = engine.metadata
            if not tokenize(request.query):
                reason = "empty_query"
            elif not metadata.article_count:
                reason = "empty_knowledge_base"
            else:
                candidates = engine.rank(request.query)
                relevant = [item for item in candidates if item.score >= self.config.min_score]
                category = request.predicted_category
                category_mismatch = False
                if category is not None and category != Category.UNKNOWN:
                    filters = [category]
                    if self.config.include_cross_category:
                        filters.append(Category.UNKNOWN)
                    ranked = [item for item in relevant if item.category in filters]
                    if relevant:
                        stronger_global = (bool(ranked) and relevant[0].category not in filters
                                           and relevant[0].score > ranked[0].score + self.config.fallback_margin)
                        if not self.config.category_fallback and stronger_global:
                            ranked = []
                            category_mismatch = True
                    if self.config.category_fallback and relevant:
                        if not ranked:
                            fallback_reason = "below_threshold"
                        elif relevant[0].category not in filters and relevant[0].score > ranked[0].score + self.config.fallback_margin:
                            fallback_reason = "stronger_global_evidence"
                        if fallback_reason:
                            ranked = relevant
                            filters = []
                    # Related supported categories can contribute if their lexical
                    # evidence is nearly as strong as the strongest scoped match.
                    if self.config.include_cross_category and ranked and not fallback_reason:
                        best = ranked[0].score
                        ranked = [item for item in relevant if item.category in filters or item.score >= best]
                        filters = sorted({*filters, *(item.category for item in ranked)}, key=str)
                else:
                    ranked = relevant
                reason = ("relevant" if ranked else "category_mismatch" if category_mismatch
                          else "below_threshold" if candidates else "unknown_vocabulary")
        except KnowledgeRepositoryError:
            reason = "repository_unavailable"
        except Exception:
            reason = "retrieval_failure"
        evidence = [item.model_copy(update={"rank": index}) for index, item in enumerate(ranked[:limit], 1)]
        if reason in ("repository_unavailable", "retrieval_failure"):
            evidence, filters, fallback_reason = [], [], None
        result = RetrievalResponse(correlation_id=request.correlation_id, incident_id=request.incident_id,
            evidence=evidence, knowledge_base_version=metadata.knowledge_base_version if metadata else None,
            index_fingerprint=metadata.fingerprint if metadata else None,
            predicted_category=request.predicted_category, applied_filters=filters,
            fallback_used=fallback_reason is not None, fallback_reason=fallback_reason,
            threshold=self.config.min_score, limit=limit, insufficient_evidence=not evidence,
            reason=reason, duration_ms=(perf_counter()-started)*1000)
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "component": "knowledge_retrieval",
            "correlation_id": redact(result.correlation_id), "ticket_id": redact(result.incident_id) if result.incident_id else None,
            "event_type": "retrieval", "status": "insufficient" if result.insufficient_evidence else "success",
            "reason": result.reason, "duration_ms": result.duration_ms, "method": result.retrieval_method,
            "index_fingerprint": result.index_fingerprint, "result_count": len(result.evidence),
            "fallback_used": result.fallback_used}))
        return result
