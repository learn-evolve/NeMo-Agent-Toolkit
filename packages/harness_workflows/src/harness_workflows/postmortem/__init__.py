"""Postmortem workflow — parallel analyzers + aggregator.

Triggered by ctl.trial.stop. Four analyzers run concurrently via
NAT's ``parallel_executor`` and an aggregator fuses their blocks into
a narrated postmortem summary.

  - ``trajectory_analyzer``  highlights deviations from expected.
  - ``failure_classifier``    categorizes the failure mode.
  - ``skill_proposer``        suggests skill rewrites.
  - ``narrator_recap``        produces a J-3SO-voiced summary.
"""
