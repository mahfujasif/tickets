import json

from resolveai.models.domain import Category, EvaluationCase, IncidentInput, KnowledgeArticle
from resolveai.services.dataset import generate


def test_dataset_reproducibility(tmp_path):
    first = generate(tmp_path / "one")
    second = generate(tmp_path / "two")
    assert first == second
    assert first["counts"] == {"development": 350, "heldout": 150}
    assert len(first["knowledge_article_versions"]) == 50
    families = []
    ids = set()
    for split in first["counts"]:
        root = tmp_path / "one"
        labels = [EvaluationCase.model_validate(row) for row in json.loads((root / f"evaluation/{split}_labels.json").read_text())]
        families.append({row.family for row in labels})
        assert {row.category for row in labels} == set(Category)
        inputs = json.loads((root / f"tickets/{split}.json").read_text())
        for row in inputs:
            assert row["ticket_id"] not in ids
            ids.add(row["ticket_id"])
            assert set(row) == {"ticket_id", "input"}
            IncidentInput.model_validate(row["input"])
    assert not families[0] & families[1]
    articles = [KnowledgeArticle.model_validate(row) for row in json.loads((root / "knowledge_base/articles.json").read_text())]
    for category in set(Category) - {Category.UNKNOWN}:
        assert sum(article.category == category for article in articles) >= 6
