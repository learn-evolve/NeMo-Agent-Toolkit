# examples/

NAT-style per-pattern reference configs for the harness.

| Example | What it shows |
|---------|---------------|
| [`minimal_trial/`](minimal_trial/) | One-leaf NAT/LangChain workflow that loads `harness_core.contracts.channels` and verifies required Redis channels. |

Run any example with:

```sh
uv run nat run --config_file=examples/<name>/configs/config.yml --input "..."
```
