from __future__ import annotations

import os
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
HOME = Path.home()


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HARNESS_ROOT"] = str(ROOT)
    env["PYTHONPATH"] = f"{ROOT / 'pylib'}:{env.get('PYTHONPATH', '')}"
    return subprocess.run(args, cwd=ROOT, env=env, text=True, capture_output=True, timeout=10)


def test_llm_shim_command_and_codex_alias_help() -> None:
    llm = _run(str(ROOT / "bin/harness"), "llm-shim", "--help")
    codex = _run(str(ROOT / "bin/harness"), "codex-shim", "--help")

    assert llm.returncode == 0
    assert codex.returncode == 0
    assert "harness llm-shim" in llm.stderr
    assert "harness llm-shim" in codex.stderr


def test_llm_shim_binary_is_model_agnostic() -> None:
    result = _run(str(ROOT / "bin/llm-shim"), "--help")
    alias = _run(str(ROOT / "bin/codex-shim"), "--help")

    assert result.returncode == 0
    assert alias.returncode == 0
    assert "usage: llm-shim" in result.stdout
    assert "usage: llm-shim" in alias.stdout
    assert "--codex-bin" in result.stdout


def test_stack_launchers_exist_for_declared_components() -> None:
    assert (ROOT / "cmd/stack/llm_shim.sh").is_file()
    assert (ROOT / "cmd/stack/codex_shim.sh").is_file()
    assert (ROOT / "cmd/stack/codex_agent.sh").is_file()


def test_evaluate_cli_help() -> None:
    result = _run(str(ROOT / "bin/harness"), "evaluate", "--help")

    assert result.returncode == 0
    assert "capture" in result.stdout
    assert "finalize" in result.stdout


def test_continuous_bt_runner_points_at_existing_tree() -> None:
    up_sh = (ROOT / "cmd/stack/up.sh").read_text()

    assert "root.pick_all.json" not in up_sh
    assert "$HARNESS_ROOT/learning-harness/root.json" in up_sh
    assert (ROOT / "learning-harness/root.json").is_file()


def test_active_skill_imports_that_block_trial_loop() -> None:
    for rel in (
        "skills/prompt_refine/skill.py",
        "skills/plan_synth/skill.py",
        "skills/bt-author/skill.py",
    ):
        path = HOME / rel
        code = (
            "import importlib.util, sys; "
            f"p={str(path)!r}; "
            "spec=importlib.util.spec_from_file_location('probe', p); "
            "mod=importlib.util.module_from_spec(spec); "
            "sys.modules['probe']=mod; "
            "spec.loader.exec_module(mod); "
            "print('OK')"
        )
        result = _run("python3", "-c", code)
        assert result.returncode == 0, result.stderr
        assert "OK" in result.stdout
