import argparse

from resolveai.config.settings import load_settings
from resolveai.models.domain import Category
from resolveai.rag.models import RetrievalRequest
from resolveai.rag.service import KnowledgeRetrievalService
from resolveai.services.dataset import generate
from resolveai.services.logging import configure_logging
from resolveai.storage.database import Database


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "generate-data", "check-config", "check-knowledge", "retrieve"])
    parser.add_argument("--query")
    parser.add_argument("--category", choices=[category.value for category in Category])
    args = parser.parse_args()
    settings = load_settings()
    if args.command == "init-db":
        Database(settings.database_path).initialize()
        print("SQLite initialized")
    elif args.command == "generate-data":
        manifest = generate(settings.dataset_path, settings.generation_seed)
        print(manifest["counts"], len(manifest["knowledge_article_versions"]), "articles")
    elif args.command in ("check-knowledge", "retrieve"):
        service = KnowledgeRetrievalService.from_settings(settings, logger=configure_logging(settings.log_path))
        if args.command == "check-knowledge":
            print(service.index_metadata().model_dump_json(indent=2))
        else:
            if args.query is None:
                parser.error("retrieve requires --query")
            response = service.retrieve(RetrievalRequest(query=args.query, predicted_category=args.category))
            print(response.model_dump_json(indent=2))
    else:
        print("Configuration valid:", settings.incident_backend)


if __name__ == "__main__":
    main()
