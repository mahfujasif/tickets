import json

from resolveai.models.domain import Category, EvaluationCase, IncidentInput, KnowledgeArticle, ScenarioFixture
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.storage.database import Database, Conflict
import pytest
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


def test_lineage_leakage_fixture_and_article_quality(tmp_path):
    from resolveai.services.dataset import RELATED
    manifest = generate(tmp_path)
    metrics = manifest["leakage"]
    assert metrics["family_overlap"] == metrics["lineage_overlap"] == 0
    assert metrics["normalized_description_overlap"] == metrics["near_duplicate_pairs"] == 0
    assert metrics["technical_lineages"] == 50
    assert metrics["distinct_state_patterns"] >= 35
    articles = [KnowledgeArticle.model_validate(row) for row in json.loads((tmp_path / "knowledge_base/articles.json").read_text())]
    assert len({tuple(article.common_causes) for article in articles}) == 50
    assert len({tuple(article.diagnostic_procedures) for article in articles}) == 50
    assert len({tuple(article.resolution_procedures) for article in articles}) >= 45
    adapter = SQLiteIncidentAdapter(Database(tmp_path / "replays.sqlite3"))
    lineage_splits = {}
    for split in manifest["counts"]:
        fixtures = [ScenarioFixture.model_validate(row) for row in json.loads((tmp_path / f"evaluation/{split}_fixtures.json").read_text())]
        labels = {row["ticket_id"]: EvaluationCase.model_validate(row) for row in json.loads((tmp_path / f"evaluation/{split}_labels.json").read_text())}
        assert len(fixtures) == len(labels)
        for fixture in fixtures:
            label = labels[fixture.ticket_id]
            lineage_splits[fixture.lineage] = split
            assert fixture.lineage == label.lineage
            if label.scenario.endswith("failure"):
                assert fixture.failure is not None
                assert fixture.failure.stage == label.scenario.split("-")[0]
            if label.scenario == "missing-information":
                assert fixture.missing_information
            if label.scenario == "duplicate-submission":
                replay = fixture.replay
                assert replay is not None
                first = adapter.create_incident(replay.submissions[0], replay.request_id)
                assert adapter.create_incident(replay.submissions[1], replay.request_id).id == first.id
                with pytest.raises(Conflict):
                    adapter.create_incident(replay.conflicting_submission, replay.request_id)
    for related in RELATED.values():
        assert len({lineage_splits[item] for item in related}) == 1
