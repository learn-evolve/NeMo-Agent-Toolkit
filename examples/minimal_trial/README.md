# minimal_trial

The smallest end-to-end harness smoke test. One NAT workflow leaf
(`harness_contract_summary`) loads `contracts/channels.yaml` and emits
a JSON summary confirming every required Redis channel is declared.

This is the Phase 1b acceptance test for `harness up`.

## Run

```sh
nat run \
  --config_file=examples/minimal_trial/configs/nat_langchain_smoke.yml \
  --input "warmup"
```

Expected output (truncated): a JSON blob with
`{"ok": true, "channel_count": N, "missing_channels": []}`.

## Why it lives in `harness_workflows`

The `harness_contract_summary` function lives at
`packages/harness_core/src/harness_core/_dev/smoke.py` (Phase 1b moved
it there from `harness_workflows`). It is registered via
`harness_workflows`'s `nat.components` entry-point so `nat run` picks
it up without any extra environment.
