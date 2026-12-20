"""Workspace entry point for the src-layout package without installation."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[1] / "src" / "resolveai")]
