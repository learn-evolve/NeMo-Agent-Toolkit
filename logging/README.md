# harness-logging

JSONL writer + fan-out tee + cloud sinks (W&B, Hugging Face, rosbag/B2) for the learning harness.

Implements planning.md §32 logging templates v2, §39.1 episodes + SFT parquet schemas, §10 publishing gates. All cloud sinks are lazy-imported and degrade to no-ops when credentials or the third-party package are absent.

## Public API

```python
from harness_logging import (
    JsonlWriter, LoggingTee,
    WandbSink, HfSink, RosbagSink,
    build_episodes_parquet, build_sft_parquet,
    LogError,
)
```

## Tests

```
pip install -e .[test]
python -m pytest tests -q
```
