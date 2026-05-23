"""Mid-tier corrector (port of /home/jetson1/agents/mid-corrector).

In the new architecture, corrector is invoked as a sub-step of
experiment_rewriter on captured windows, NOT a standalone 0.05 Hz
tick. The old in-house stale-worker cancellation is replaced by
NAT's async cancellation + RetryMixin.
"""
