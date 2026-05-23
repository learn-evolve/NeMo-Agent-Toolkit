"""harness_cli: the `harness` command.

Reimplements the legacy `bin/harness` shell verbs in Python with click,
using NAT front-ends where applicable. Phase 1 lands the skeleton +
`harness up`. Subsequent phases add `harness eval`, `harness oe run`,
`harness registry`, etc.
"""

__version__ = "0.2.0"
