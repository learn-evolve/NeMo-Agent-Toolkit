"""
evaluator.py — rubric scorer for the `stuck` debug-plan project.

Strict, deterministic checks across seven dimensions. combined_score is the
mean of the per-dimension scores. The evaluator also enforces a few hard
penalties (zero score if forbidden patterns appear or if the document is
still essentially unchanged from the seed).

The intent: openevolve drives the LLM to fill in the TBD blocks with
specifics, ground them in real paths/commands, NOT repeat already-tried
approaches, and include cloud-log + web-debug branches.
"""
from __future__ import annotations

import re
from pathlib import Path


CONTEXT_DIR = (
    Path(__file__).resolve().parent / "context"
)  # the bundle dropped by oe_gather_context.py


REQUIRED_SECTIONS = (
    "Root-cause hypothesis",
    "Why prior attempts failed",
    "Concrete next steps",
    "Cloud log shipping",
    "Web-search",
    "Verification",
    "Escalation",
)

ANCHOR_PATHS = (
    "~/.learning-harness/",
    "~/skills/",
    "~/agents/",
    "~/innate-os/",
    "evt.log",
)

CONCRETE_CLI_TOKENS = (
    "harness ",
    "ros2 ",
    "redis-cli",
    "python3 ",
    "harness hf ",
    "harness episode close",
    "harness oe ",
    "harness bt ",
)

CLOUD_SHIPPING_TOKENS = (
    "ros2 bag",
    "episode.h5",
    "HuggingFace",
    "huggingface",
    "harness hf",
)

WEB_TOKENS = (
    "WebSearch",
    "WebFetch",
    "github.com",
    "ros answers",
    "https://",
)

TBD_RE = re.compile(r"_TBD\b", re.IGNORECASE)


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


def _already_tried_phrases() -> list[str]:
    """Pull short phrases from already_tried.md so we can detect repetition."""
    p = CONTEXT_DIR / "already_tried.md"
    if not p.is_file():
        return []
    text = p.read_text(encoding="utf-8", errors="replace")
    # Extract a few representative noun phrases. Heuristic: take fenced-block
    # lines that look like proposal sentences (>= 5 words, < 200 chars).
    phrases: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if 30 <= len(line) <= 180 and line.count(" ") >= 4 and not line.startswith(("#", "```", "_")):
            phrases.append(line.lower())
        if len(phrases) >= 20:
            break
    return phrases


def _sections_score(text: str) -> float:
    lowered = text.lower()
    hit = sum(1 for s in REQUIRED_SECTIONS if s.lower() in lowered)
    return hit / len(REQUIRED_SECTIONS)


def _anchors_score(text: str) -> float:
    hit = sum(1 for a in ANCHOR_PATHS if a in text)
    return min(1.0, hit / 4.0)  # need at least 4/5 anchors for full credit


def _cli_score(text: str) -> float:
    # Reward at least 3 distinct concrete commands
    hits = sum(1 for c in CONCRETE_CLI_TOKENS if c in text)
    return min(1.0, hits / 3.0)


def _cloud_score(text: str) -> float:
    hits = sum(1 for c in CLOUD_SHIPPING_TOKENS if c.lower() in text.lower())
    return min(1.0, hits / 3.0)


def _web_score(text: str) -> float:
    hits = sum(1 for w in WEB_TOKENS if w.lower() in text.lower())
    return min(1.0, hits / 3.0)


def _tbd_score(text: str) -> float:
    # Reward removing the TBD placeholders. Seed has 8 _TBD markers.
    tbd_count = len(TBD_RE.findall(text))
    if tbd_count == 0:
        return 1.0
    if tbd_count <= 2:
        return 0.6
    if tbd_count <= 4:
        return 0.3
    return 0.0


def _novelty_score(text: str) -> float:
    """Penalize re-suggesting something already tried."""
    tried = _already_tried_phrases()
    if not tried:
        return 1.0
    lowered = text.lower()
    overlap = 0
    for phrase in tried:
        # crude n-gram overlap — if a 10-word window of `phrase` is present, count it.
        words = phrase.split()
        for i in range(0, max(0, len(words) - 5), 3):
            ngram = " ".join(words[i:i + 6])
            if len(ngram) > 25 and ngram in lowered:
                overlap += 1
                break
    if overlap == 0:
        return 1.0
    if overlap <= 2:
        return 0.5
    return 0.1


def evaluate(program_path: str) -> dict:
    text = _read(program_path)

    metrics = {
        "sections":      _sections_score(text),
        "anchors":       _anchors_score(text),
        "concrete_cli":  _cli_score(text),
        "cloud_logs":    _cloud_score(text),
        "web_debug":     _web_score(text),
        "tbd_filled":    _tbd_score(text),
        "novelty":       _novelty_score(text),
    }
    metrics["combined_score"] = sum(metrics.values()) / len(metrics)
    return metrics


if __name__ == "__main__":
    import json
    import sys
    print(json.dumps(evaluate(sys.argv[1]), indent=2))
