import argparse

from resolveai.config.settings import load_settings
from resolveai.services.dataset import generate
from resolveai.storage.database import Database


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["init-db", "generate-data", "check-config"])
    args = parser.parse_args()
    settings = load_settings()
    if args.command == "init-db":
        Database(settings.database_path).initialize()
        print("SQLite initialized")
    elif args.command == "generate-data":
        manifest = generate(settings.dataset_path, settings.generation_seed)
        print(manifest["counts"], len(manifest["knowledge_article_versions"]), "articles")
    else:
        print("Configuration valid:", settings.incident_backend)


if __name__ == "__main__":
    main()
