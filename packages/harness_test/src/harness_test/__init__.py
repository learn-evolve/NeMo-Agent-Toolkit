"""harness_test: shared fixtures.

Phase 1 populates:
    - fake_redis fixture (fakeredis-backed Redis swap-in)
    - replay_trial(path) helper that pumps a runs/<exp>/<trial>/*.jsonl
      directory back onto a fake bus for round-trip contract tests
    - sample workflow YAMLs for bridge tests
"""

__version__ = "0.2.0"
