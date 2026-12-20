import hashlib
import json
from pathlib import Path

from pydantic import ValidationError

from resolveai.models.domain import Category, KnowledgeArticle, Risk


class KnowledgeRepositoryError(RuntimeError):
    """Safe error message for a missing or invalid knowledge corpus."""


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


class KnowledgeRepository:
    def __init__(self, articles: list[KnowledgeArticle]):
        try:
            records = [KnowledgeArticle.model_validate(article.model_dump()) for article in articles]
        except (ValidationError, AttributeError, TypeError):
            raise KnowledgeRepositoryError("Invalid knowledge article") from None
        self._articles = {(article.article_id, article.version): article for article in records}
        if len(self._articles) != len(records):
            raise KnowledgeRepositoryError("Duplicate article ID and version")
        self.version = fingerprint([article.model_dump(mode="json") for article in self.list_articles(latest_only=False)])

    @classmethod
    def from_bytes(cls, content: bytes):
        try:
            raw = json.loads(content.decode("utf-8-sig"), object_pairs_hook=unique_keys)
            if not isinstance(raw, list):
                raise ValueError
            return cls([KnowledgeArticle.model_validate(item) for item in raw])
        except (ValueError, TypeError, UnicodeError):
            raise KnowledgeRepositoryError("Invalid knowledge corpus") from None

    @classmethod
    def load(cls, path: Path):
        return cls.from_bytes(read_corpus(path))

    def get(self, article_id: str, version: int | None = None) -> KnowledgeArticle:
        records = [article for (identifier, revision), article in self._articles.items()
                   if identifier == article_id and (version is None or revision == version)]
        if not records:
            raise KnowledgeRepositoryError("Article unavailable")
        return max(records, key=lambda article: article.version).model_copy(deep=True)

    def list_articles(self, category: Category | None = None, risk: Risk | None = None,
                      *, latest_only: bool = True) -> list[KnowledgeArticle]:
        records = sorted(self._articles.values(), key=lambda article: (article.article_id, -article.version))
        if latest_only:
            latest = {}
            for article in records:
                latest.setdefault(article.article_id, article)
            records = list(latest.values())
        return [article.model_copy(deep=True) for article in records
                if (category is None or article.category == category) and (risk is None or article.risk == risk)]


def read_corpus(path: Path) -> bytes:
    try:
        resolved = path.resolve()
        if not resolved.is_relative_to(Path.cwd().resolve()) or "knowledge_base" not in resolved.parts:
            raise KnowledgeRepositoryError("Knowledge path outside configured corpus")
        with resolved.open("rb") as handle:
            content = handle.read(5_000_001)
        if len(content) > 5_000_000:
            raise KnowledgeRepositoryError("Knowledge corpus exceeds size limit")
        return content
    except OSError:
        raise KnowledgeRepositoryError("Knowledge corpus unavailable") from None


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key] = value
    return result
