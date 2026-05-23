"""harness_workflows: NAT workflows that the bridge dispatches to.

Each subpackage is one workflow. The shape inside is uniform:

    <workflow>/
      __init__.py           # docstring + register-once import
      register.py           # @register_function + FunctionBaseConfig stubs
      configs/
        config.yml          # NAT YAML wiring up control_flow primitives
      tests/                # Phase 2 - workflow-specific tests

Importing this package imports each subpackage's `register` module so
NAT's GlobalTypeRegistry picks up every @register_function and the
workflow YAMLs can be loaded by `nat run` / `nat serve` / the bridge.
"""

from __future__ import annotations

__version__ = "0.2.0"


def _eager_register() -> None:
    """Trigger @register_function side effects across every workflow."""
    from importlib import import_module

    for name in (
        "nat_smoke",
        "planner",
        "postmortem",
        "corrector",
        "narrator",
        "skill_author",
        "skill_tester",
        "perception_scene_vlm",
        "live_replanner",
        "experiment_rewriter",
    ):
        try:
            import_module(f"harness_workflows.{name}.register")
        except ModuleNotFoundError:
            # Phase 1b: not every subpackage has a register.py yet.
            continue


_eager_register()
