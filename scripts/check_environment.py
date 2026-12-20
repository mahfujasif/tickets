import importlib
import sys
from importlib.metadata import version
from pathlib import Path


PACKAGES = {
    "requests": "requests",
    "langchain": "langchain",
    "langgraph": "langgraph",
    "langchain-ollama": "langchain_ollama",
    "streamlit": "streamlit",
    "python-dotenv": "dotenv",
    "pytest": "pytest",
}


def main():
    print(f"Python {sys.version.split()[0]} ({sys.executable})")
    expected_venv = Path(__file__).resolve().parents[1] / ".venv"
    failed = Path(sys.prefix).resolve() != expected_venv
    if failed:
        print(f"FAIL: expected the virtual environment at {expected_venv}")
    for distribution, module in PACKAGES.items():
        try:
            importlib.import_module(module)
            print(f"PASS {distribution} {version(distribution)}")
        except Exception as exc:
            failed = True
            print(f"FAIL {distribution}: {type(exc).__name__}: {exc}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
