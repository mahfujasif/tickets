import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from resolveai.models.domain import KnowledgeArticle
from resolveai.rag.models import Evidence, IndexMetadata, RetrievalConfig
from resolveai.rag.repository import KnowledgeRepository, fingerprint
from resolveai.security.redaction import redact

TOKENISATION = "NFKC-casefold-technical-compounds-v1"
FIELD_WEIGHTS = {
    "title": 3, "category": 1, "symptoms": 3, "common_causes": 2,
    "diagnostic_procedures": 1, "resolution_procedures": 1,
    "preconditions": 1, "verification_steps": 1, "escalation_criteria": 1,
}
STOP_WORDS = frozenset("a an and are as at be but by for from has have in is it of on or that the to was were with".split())


def tokenize(text: str) -> tuple[str, ...]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    tokens = []
    for term in re.findall(r"[^\W_]+(?:[-_.][^\W_]+)*", normalized):
        if term not in STOP_WORDS:
            tokens.append(term)
        for component in re.split(r"[-_.]", term):
            if component != term and component not in STOP_WORDS:
                tokens.append(component)
    return tuple(tokens)


@dataclass(frozen=True)
class Document:
    article: KnowledgeArticle
    sections: tuple[tuple[str, str], ...]


def document(article: KnowledgeArticle) -> Document:
    sections = []
    for field in FIELD_WEIGHTS:
        value = getattr(article, field)
        for text in value if isinstance(value, list) else [str(value)]:
            sections.append((field, text))
    return Document(article, tuple(sections))


class RetrievalEngine(Protocol):
    metadata: IndexMetadata

    def rank(self, query: str) -> list[Evidence]: ...


class TfidfEngine:
    def __init__(self, repository: KnowledgeRepository, config: RetrievalConfig):
        self.documents = [document(article) for article in repository.list_articles()]
        counts = []
        frequency = Counter()
        for doc in self.documents:
            terms = Counter()
            for section, text in doc.sections:
                for term in tokenize(text):
                    terms[term] += FIELD_WEIGHTS[section]
            counts.append(terms)
            frequency.update(terms.keys())
        self.idf = {term: math.log((1 + len(counts))/(1 + count)) + 1 for term, count in sorted(frequency.items())}
        self.vectors = [self._vector(terms) for terms in counts]
        identity = {"knowledge_base_version": repository.version, "method": "tfidf-cosine-v1",
                    "configuration": config.model_dump(mode="json"), "tokenisation": TOKENISATION,
                    "field_weights": FIELD_WEIGHTS}
        self.metadata = IndexMetadata(**identity, fingerprint=fingerprint(identity),
            article_count=len(counts), vocabulary_size=len(self.idf))

    def _vector(self, counts):
        weighted = {term: (1 + math.log(count))*self.idf[term] for term, count in sorted(counts.items())
                    if term in self.idf}
        norm = math.sqrt(math.fsum(value*value for value in weighted.values()))
        return {term: value/norm for term, value in weighted.items()} if norm else {}

    def rank(self, query: str) -> list[Evidence]:
        vector = self._vector(Counter(tokenize(query)))
        if not vector:
            return []
        scored = []
        for doc, indexed in zip(self.documents, self.vectors):
            score = min(1.0, math.fsum(value*indexed.get(term, 0.0) for term, value in vector.items()))
            if score > 0:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1].article.article_id, -item[1].article.version))
        results = []
        for rank, (score, doc) in enumerate(scored, 1):
            section, excerpt = max(doc.sections, key=lambda pair: math.fsum(
                vector.get(term, 0.0) for term in sorted(set(tokenize(pair[1])))))
            article = doc.article
            results.append(Evidence(article_id=article.article_id, version=article.version,
                title=redact(article.title)[:4000], category=article.category, risk=article.risk, section=section,
                excerpt=redact(excerpt)[:600], score=score, rank=rank))
        return results
