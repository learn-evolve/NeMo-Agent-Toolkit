"""NAT runtime <-> Redis bridge.

The bridge subscribes ctl.agent.<name>.invoke / .buffer envelopes,
translates them into NAT `run_workflow` calls in a dedicated asyncio
loop thread, and publishes results back on the documented output
channels with trace_id preserved.

It also subscribes NAT's IntermediateStepManager stream and mirrors
spans to evt.llm.span.<agent>.

Phase 1 implements the skeleton. Phase 2 wires each ported workflow.
"""
