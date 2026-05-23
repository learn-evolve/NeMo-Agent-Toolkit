"""
evaluator.py — rubric scorer for narration patches across innate-os.

Modeled after oe-skills/plan and oe-skills/stuck: deterministic, per-file
dimensions plus hard penalties. evaluate(path) scores ONE Python file that
was patched to emit narration; evaluate_all() walks a manifest and reports
combined_score plus the worst-scoring dimension per file.

The scoring is AST + regex over the file source. It does NOT execute the
file (no ROS needed). It checks the patch shape, not the runtime behavior.

Rubric dimensions (each in [0, 1]; combined_score = mean):

  import_present      — module imports Narration (local) and NOT the harness one
  narrator_built      — at least one Narration(...) construction site
  guarded             — all `nar.<method>()` calls are inside `if nar:` or a
                        `(nar and ...)` short-circuit OR file uses a passed-in
                        narration param (look_around pattern: param `narration`)
  start_balanced      — every nar.start() is paired with at least one
                        nar.succeed() or nar.fail() or nar.skip() in the same
                        function body
  cancelled_uses_skip — anywhere `SkillResult.CANCELLED` is returned, the
                        narration call on that path is `skip()` not `fail()`
  tts_polarity        — Pattern A (class X(Skill) with execute) uses tts=False;
                        Pattern B (rclpy.init at module level) may use tts=True
  failure_log_path    — Narration(..., failure_log="/tmp/maurice_failures.jsonl")
  no_harness_import   — file does NOT import harness.narration
  signature_safety    — no new positional/keyword args added to `def execute(`
                        (best-effort heuristic — counts the signature line)

Hard penalties (zero combined_score):
  - imports `harness.narration` — wrong module
  - re-imports `Narration` from anywhere other than the local `narration`
    module via path-insert, OR `from narration import Narration`

Usage:

  python3 evaluator.py <path-to-py-file>        # score one file
  python3 evaluator.py --manifest manifest.txt  # score every line of file paths
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path
from typing import Iterable


CANONICAL_FAILURE_LOG = "/tmp/maurice_failures.jsonl"


def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")


# ---------- dimension scorers ----------

_NAR_METHODS = (
    "announce", "start", "progress", "succeed",
    "fail", "skip", "remark",
)


def _uses_passed_in_narrator(text: str) -> bool:
    """Heuristic: the file accepts `narration` as a function parameter
    (look_around pattern) so it doesn't need to build its own."""
    return bool(re.search(r"def\s+\w+\([^)]*\bnarration\b", text))


def _import_present(text: str) -> float:
    if _uses_passed_in_narrator(text):
        return 1.0  # exempt — caller owns the narrator
    has_local = bool(re.search(r"\bfrom\s+narration\s+import\s+Narration\b", text))
    return 1.0 if has_local else 0.0


def _no_harness_import(text: str) -> float:
    has_harness = bool(re.search(r"\bfrom\s+harness\.narration\s+import\b", text)
                       or re.search(r"\bimport\s+harness\.narration\b", text))
    return 0.0 if has_harness else 1.0


def _narrator_built(text: str) -> float:
    # Either constructs Narration(...) or accepts an existing one as a param.
    if re.search(r"\bNarration\s*\(", text):
        return 1.0
    if re.search(r"\bnarration\s*:\s*Narration\b", text) or \
       re.search(r"def\s+\w+\([^)]*\bnarration\b", text):
        return 1.0  # passed-in narrator (look_around pattern)
    return 0.0


def _guarded(text: str) -> float:
    """Every `nar.<method>()` (or `narrator.<method>()` or `self.narrator.<method>()`)
    call must have a non-None guard reachable via an enclosing `if` block.

    Acceptable guard forms:
      - same-line `if nar:` or `if narrator:` or `if self.narrator is not None:`
      - any enclosing `if` whose condition references `nar`/`narrator`
        (e.g. `if self.narrator is not None`, `if nar and ready`).
      - same-line short circuit `nar and nar.foo(...)`.
      - the file uses a passed-in `narration` param (no guard required).
    """
    # Files using a passed-in narration are exempt.
    if re.search(r"def\s+\w+\([^)]*\bnarration\b", text):
        return 1.0

    lines = text.splitlines()
    # Match either `nar.foo(`, `narrator.foo(`, or `self.narrator.foo(`
    method_alt = "|".join(_NAR_METHODS)
    method_re = re.compile(
        r"(?:\bnar(?:rator)?\.|\bself\.narrator\.)"
        r"(?:" + method_alt + r")\(")
    # Guard line mentions nar/narrator as a *condition*
    guard_line_re = re.compile(
        r"\bif\b.*?\b(?:nar(?:rator)?)\b", re.IGNORECASE)

    indents: list[int | None] = []
    for ln in lines:
        stripped = ln.lstrip()
        if not stripped or stripped.startswith("#"):
            indents.append(None)
        else:
            indents.append(len(ln) - len(stripped))

    total = 0
    guarded = 0
    for i, line in enumerate(lines):
        if not method_re.search(line):
            continue
        total += 1
        # Same-line guard or short circuit
        if guard_line_re.search(line) or re.search(
                r"\bnar(?:rator)?\s+and\s+nar(?:rator)?\.", line):
            guarded += 1
            continue
        my_indent = indents[i]
        if my_indent is None:
            continue
        # Walk upward through ALL lower-indent enclosing lines (not just the
        # first) until we leave the function (`def `) or run out.
        for j in range(i - 1, max(-1, i - 200), -1):
            ind = indents[j]
            if ind is None:
                continue
            if ind >= my_indent:
                continue
            line_j = lines[j]
            # Hit the enclosing def — bail.
            if re.match(r"\s*(async\s+)?def\s+\w+", line_j):
                break
            if guard_line_re.search(line_j):
                guarded += 1
                break
            # Keep walking up to outer enclosing levels.
            my_indent = ind

    return 1.0 if total == 0 else guarded / total


def _start_balanced(text: str) -> float:
    """Per file: count of narration start() vs (succeed+fail+skip).

    Only counts `.start()` calls that take a string positional argument
    (narration's signature). This excludes threading.Thread.start(),
    sounddevice.Stream.start(), etc. — they take no args."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0.0

    starts = 0
    closes = 0
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)):
            continue
        name = node.func.attr
        if name == "start":
            # Narration's start(label, expects=…) always has a positional arg.
            if node.args and isinstance(
                    node.args[0], (ast.Constant, ast.JoinedStr, ast.Name)):
                starts += 1
        elif name in ("succeed", "fail", "skip"):
            if node.args:
                closes += 1
    if starts == 0:
        return 1.0
    return min(1.0, closes / starts)


def _cancelled_uses_skip(text: str) -> float:
    """If SkillResult.CANCELLED is returned, prefer skip() over fail() near it."""
    lines = text.splitlines()
    cancel_idx = [
        i for i, line in enumerate(lines) if "SkillResult.CANCELLED" in line
    ]
    if not cancel_idx:
        return 1.0
    good = 0
    for idx in cancel_idx:
        # Look at a window of 8 lines above for a narration call.
        window = "\n".join(lines[max(0, idx - 8):idx + 1])
        if re.search(r"\bnar(?:rator)?\.skip\(", window):
            good += 1
        elif re.search(r"\bnar(?:rator)?\.fail\(", window):
            # Found a fail just before a CANCELLED return — wrong.
            pass
        else:
            good += 1  # no narration in window → not a violation
    return good / len(cancel_idx)


_SKILL_BASE_RE = re.compile(r"class\s+\w+\([^)]*\bSkill\b[^)]*\)\s*:")
_RCLPY_INIT_RE = re.compile(r"^\s*rclpy\.init\(", re.MULTILINE)


def _is_pattern_a(text: str) -> bool:
    """Pattern A: class X(Skill) — runs inside action server, no rclpy.init."""
    return bool(_SKILL_BASE_RE.search(text)) and not _RCLPY_INIT_RE.search(text)


def _tts_polarity(text: str) -> float:
    """Pattern A → tts=False expected; Pattern B → either is acceptable.
    Files using a passed-in narrator are exempt (caller decided)."""
    if _uses_passed_in_narrator(text):
        return 1.0
    matches = re.findall(
        r"Narration\s*\(\s*[^)]*?\btts\s*=\s*(True|False)", text)
    if not matches:
        m = re.search(r"Narration\s*\([^)]{0,400}?\btts\s*=\s*(True|False)",
                      text, re.DOTALL)
        if m:
            matches = [m.group(1)]
    if not matches:
        return 0.5  # built but tts unspecified → partial credit
    if _is_pattern_a(text):
        return 1.0 if all(v == "False" for v in matches) else 0.0
    return 1.0  # Pattern B — caller's choice


def _failure_log_path(text: str) -> float:
    if _uses_passed_in_narrator(text):
        return 1.0  # caller owns the narrator
    if CANONICAL_FAILURE_LOG in text:
        return 1.0
    if re.search(r"failure_log\s*=", text):
        return 0.5  # custom path — odd but not wrong
    return 0.0


def _signature_safety(text: str) -> float:
    """Heuristic: count of execute() definitions whose param list now contains
    a `nar` or `narrator` positional arg (would break callers)."""
    bad = 0
    for m in re.finditer(r"def\s+execute\s*\(([^)]*)\)", text):
        params = m.group(1)
        # narration as a kwarg with default is acceptable; positional is not.
        if re.search(r"^\s*nar(?:rator)?\s*(?:,|$)", params) or \
           re.search(r",\s*nar(?:rator)?\s*(?:,|$)", params):
            bad += 1
    return 0.0 if bad else 1.0


# ---------- top-level ----------

DIMENSIONS = (
    ("import_present",      _import_present),
    ("no_harness_import",   _no_harness_import),
    ("narrator_built",      _narrator_built),
    ("guarded",             _guarded),
    ("start_balanced",      _start_balanced),
    ("cancelled_uses_skip", _cancelled_uses_skip),
    ("tts_polarity",        _tts_polarity),
    ("failure_log_path",    _failure_log_path),
    ("signature_safety",    _signature_safety),
)


def evaluate(program_path: str) -> dict:
    text = _read(program_path)
    metrics: dict = {}
    for name, fn in DIMENSIONS:
        metrics[name] = fn(text)
    # Hard penalty: harness narration import is fatal.
    if metrics["no_harness_import"] == 0.0:
        metrics["combined_score"] = 0.0
    else:
        vals = [v for k, v in metrics.items() if k != "no_harness_import"]
        metrics["combined_score"] = sum(vals) / len(vals)
    return metrics


def evaluate_all(paths: Iterable[str]) -> dict:
    out: dict[str, dict] = {}
    for p in paths:
        out[p] = evaluate(p)
    # Aggregate
    if out:
        agg = {}
        for name, _ in DIMENSIONS:
            agg[name] = sum(out[p][name] for p in out) / len(out)
        agg["combined_score"] = sum(
            out[p]["combined_score"] for p in out) / len(out)
        return {"files": out, "aggregate": agg}
    return {"files": {}, "aggregate": {}}


def _print_report(report: dict) -> None:
    files = report["files"]
    # Worst-dimension-per-file table
    print(f"{'file':<70} {'score':>6}  worst")
    print("-" * 110)
    for path, m in sorted(files.items()):
        worst = min(
            ((k, v) for k, v in m.items()
             if k not in ("combined_score",)),
            key=lambda kv: kv[1],
        )
        rel = str(Path(path).relative_to('/home/jetson1'))
        print(f"{rel:<70} {m['combined_score']:>6.2f}  "
              f"{worst[0]}={worst[1]:.2f}")
    print("-" * 110)
    agg = report["aggregate"]
    print(f"{'AGGREGATE':<70} {agg['combined_score']:>6.2f}")
    for k, v in agg.items():
        if k != "combined_score":
            print(f"  {k:<24} {v:>5.2f}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--manifest":
        with open(sys.argv[2]) as f:
            paths = [ln.strip() for ln in f if ln.strip()
                     and not ln.strip().startswith("#")]
        report = evaluate_all(paths)
        if "--json" in sys.argv:
            print(json.dumps(report, indent=2))
        else:
            _print_report(report)
    else:
        print(json.dumps(evaluate(sys.argv[1]), indent=2))
