"""harness_eval: convert runs/<exp>/<trial>/ into ATIF trajectories."""

__version__ = "0.2.0"

from harness_eval.ingest import TrialIngestResult, ingest_trial_dir

__all__ = ["TrialIngestResult", "ingest_trial_dir"]
