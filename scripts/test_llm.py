import os
import sys
from pathlib import Path
from time import perf_counter

import requests
from dotenv import load_dotenv


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    started = perf_counter()
    try:
        base_url = os.environ["OLLAMA_BASE_URL"].rstrip("/")
        endpoint = os.environ["OLLAMA_GENERATE_ENDPOINT"]
        model = os.environ["OLLAMA_MODEL"]
        response = requests.post(
            f"{base_url}{endpoint}",
            json={
                "model": model,
                "prompt": "In one short sentence, confirm this synthetic IT test.",
                "stream": False,
            },
            timeout=(5, 45),
            allow_redirects=False,
        )
        elapsed = perf_counter() - started
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError(f"Expected HTTP 200, received {response.status_code}")
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Expected a JSON object from Ollama")
        if payload.get("error"):
            raise ValueError(f"Ollama reported: {payload['error']}")
        generated = payload.get("response")
        if payload.get("done") is not True or not isinstance(generated, str) or not generated.strip():
            raise ValueError("Ollama did not return a completed, non-empty response")
    except (KeyError, ValueError, requests.RequestException) as exc:
        print(f"FAIL generation after {perf_counter() - started:.2f}s: {type(exc).__name__}: {exc}")
        return 1

    print(f"PASS non-streaming generation with {model} in {elapsed:.2f}s")
    print(f"Response: {generated.strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
