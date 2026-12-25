"""Prompt template loader (templates live in ./prompts and mirror ARCHITECTURE.md Appendix B)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


class _Blank(dict):
    def __missing__(self, key: str) -> str:
        return ""


@lru_cache
def template(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


def render(template_name: str, /, **values: Any) -> str:
    return template(template_name).format_map(_Blank({k: ("" if v is None else v) for k, v in values.items()}))


def bullets(lines: list[str]) -> str:
    return "\n".join(f"- {line}" for line in lines) if lines else "- (none)"
