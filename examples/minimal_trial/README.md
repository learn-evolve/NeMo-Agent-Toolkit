# minimal_trial

The smallest end-to-end harness smoke test. One NAT workflow leaf
(`harness_contract_summary`) loads `contracts/channels.yaml` and emits
a JSON summary confirming every required Redis channel is declared.

## Run

```sh
uv run nat run \
  --config_file=examples/minimal_trial/configs/nat_langchain_smoke.yml \
  --input "warmup"
```

Expected output (truncated): a JSON blob with
`{"ok": true, "channel_count": N, "missing_channels": []}`.

## Why it lives in `harness_workflows`

The `harness_contract_summary` function lives in
`packages/harness_workflows/src/harness_workflows/nat_smoke.py`. It is
registered via the `harness_workflows` `nat.components` entry point so
`nat run` picks it up without any extra environment.
