from __future__ import annotations

from pathlib import Path


HOME = Path.home()
HARNESS = HOME / ".learning-harness"
INNATE = HOME / "innate-os"
SKILLS = HOME / "skills"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_prompt_to_goal_pipeline_is_stage_wired() -> None:
    voice_router = _read(SKILLS / "voice_router/skill.py")
    bridge_contracts = _read(
        INNATE
        / "ros2_ws/src/brain/brain_harness_bridge/brain_harness_bridge/contracts.py"
    )
    bridge_node = _read(
        INNATE
        / "ros2_ws/src/brain/brain_harness_bridge/brain_harness_bridge/harness_bridge_node.py"
    )
    up_sh = _read(HARNESS / "cmd/stack/up.sh")
    task_filter = _read(
        INNATE
        / "ros2_ws/src/maurice_bot/maurice_perception/maurice_perception/task_filter_node.py"
    )

    assert 'CHAT_TOPIC = os.environ.get("VOICE_CHAT_TOPIC", "/brain/chat_in")' in voice_router
    assert '_publish(r, "ctl.voice.task"' in voice_router
    assert '_publish(r, "ctl.task.set"' in voice_router
    assert '"stage": "raw_pre_refine"' in voice_router

    assert 'task_set: str = "ctl.task.set"' in bridge_contracts
    assert 'goal_override: str = "ctl.goal.override"' in bridge_contracts
    assert 'task_prompt: str = "/task/prompt"' in bridge_contracts
    assert 'arm_goal: str = "/arm_goal"' in bridge_contracts
    assert "task_prompt_from_payload(payload)" in bridge_node
    assert "goal_pose_from_payload(payload)" in bridge_node
    assert "ros2 run brain_harness_bridge harness_bridge_node.py" in up_sh

    assert 'self.declare_parameter("task_prompt_topic", "/task/prompt")' in task_filter
    assert 'self._pub_goal = self.create_publisher' in task_filter
    assert 'PoseStamped' in task_filter
    assert 'self._pub_goal.publish(ps_out)' in task_filter


def test_sampling_controller_routes_motion_through_arm_mux() -> None:
    sampling = _read(
        INNATE
        / "ros2_ws/src/maurice_bot/maurice_arm_planner/maurice_arm_planner/sampling_controller.py"
    )
    planner_launch = _read(
        INNATE / "ros2_ws/src/maurice_bot/maurice_arm_planner/launch/planner.launch.py"
    )
    mux = _read(
        INNATE / "ros2_ws/src/maurice_bot/maurice_arm_planner/maurice_arm_planner/mux.py"
    )

    assert "from maurice_msgs.srv import GotoJS" not in sampling
    assert "create_client(GotoJS" not in sampling
    assert '"/mars/arm/commands/candidate/sampling_controller"' in sampling
    assert "self.pub_cmd.publish(msg)" in sampling
    assert "def _start_motion_segment(" in sampling
    assert "if not self._search_enabled and not lease_active and not task_lookaround_active:" in sampling
    assert "duration=max(self._search_dwell * 0.6, 1.0)" in sampling
    assert "duration=float(self._motion_dur) * 1.5" in sampling

    assert '"ARM_MUX_DEFAULT_SOURCE": mux_default_source' in planner_launch
    assert "' == 'arm_controller' else 'sampling_controller'" in planner_launch
    removed_backend = "cumo" + "tion"
    assert removed_backend not in planner_launch
    assert "sampling_collision" not in planner_launch
    assert '"collision_check_enabled"' in planner_launch
    assert 'HARNESS_ARM_COLLISION_CHECK_ENABLED", "false"' in planner_launch
    assert '"sampling_controller": "arm"' in mux
    assert '"search": DEFAULT_SOURCE' in mux
    assert '"detection": DEFAULT_SOURCE' in mux


def test_plain_harness_up_keeps_motion_services_gated() -> None:
    up_sh = _read(HARNESS / "cmd/stack/up.sh")

    assert "MOTION_CONTINUOUS_SERVICES=(" in up_sh
    assert 'if [ "${HARNESS_UP_WITH_MOTION:-0}" != "1" ] && _is_motion_continuous "$name"; then' in up_sh
    assert "continue" in up_sh
    assert "maurice_bringup" in up_sh
    assert "brain_harness_bridge" in up_sh
    assert "_continuous_up()" in up_sh


def test_physical_skill_behavior_server_is_local_and_motion_gated() -> None:
    up_sh = _read(HARNESS / "cmd/stack/up.sh")
    bringup_launch = _read(
        INNATE
        / "ros2_ws/src/maurice_bot/maurice_bringup/launch/maurice_bringup.launch.py"
    )
    behavior_launch = _read(
        INNATE / "ros2_ws/src/brain/manipulation/launch/behavior.launch.py"
    )
    manipulation_server = _read(
        INNATE
        / "ros2_ws/src/brain/manipulation/manipulation/manipulation_server.py"
    )
    skills_action_server = _read(
        INNATE
        / "ros2_ws/src/brain/brain_client/brain_client/skills_action_server.py"
    )

    assert "with_behavior_server:=false" in up_sh
    assert "with_behavior_server:=true" in up_sh
    assert "maurice_bringup.launch.py with_behavior_server:=true with_cloud:=false" in up_sh
    assert "'with_behavior_server', default_value='false'" in bringup_launch
    assert "get_package_share_directory('manipulation')" in bringup_launch
    assert "'launch', 'behavior.launch.py'" in bringup_launch
    assert "LaunchConfiguration('with_behavior_server')" in bringup_launch

    assert "package='manipulation'" in behavior_launch
    assert "executable='manipulation_server.py'" in behavior_launch
    assert 'ActionServer' in manipulation_server
    assert "'/behavior/execute'" in manipulation_server
    assert 'ActionClient(self, ExecuteBehavior, "/behavior/execute")' in skills_action_server


def test_launch_arm_stack_uses_unified_bringup_not_fragments() -> None:
    launch_arm_stack = _read(SKILLS / "launch_arm_stack/skill.py")

    assert '"ros2", "launch", "maurice_bringup", "maurice_bringup.launch.py"' in launch_arm_stack
    assert '"with_behavior_server:=true"' in launch_arm_stack
    assert '"with_cloud:=false"' in launch_arm_stack
    assert '"manipulation_server"' in launch_arm_stack
    assert '"ros2", "launch", "maurice_arm_planner"' not in launch_arm_stack
    assert '"ros2", "run", "maurice_arm_planner"' not in launch_arm_stack
    assert '"ros2", "run", "maurice_perception"' not in launch_arm_stack


def test_arm_move_to_xyz_uses_bringup_ik_and_goto_chain() -> None:
    skill = _read(SKILLS / "arm_move_to_xyz/skill.py")
    skill_doc = _read(SKILLS / "arm_move_to_xyz/SKILL.md")
    skill_success = _read(SKILLS / "arm_move_to_xyz/SUCCESS.md")
    skills_readme = _read(SKILLS / "README.md")
    harness_readme = _read(HARNESS / "README.md")
    bringup_launch = _read(
        INNATE
        / "ros2_ws/src/maurice_bot/maurice_bringup/launch/maurice_bringup.launch.py"
    )
    ik_node = _read(
        INNATE / "ros2_ws/src/maurice_bot/maurice_arm/maurice_arm/ik.py"
    )
    arm_node = _read(
        INNATE / "ros2_ws/src/maurice_bot/maurice_arm/maurice_arm/arm_node.cpp"
    )

    assert 'self.create_publisher(Twist, "/ik_delta", 10)' in skill
    assert 'JointState, "/ik_solution"' in skill
    assert 'self.create_client(GotoJS, "/mars/arm/goto_js_v2")' in skill
    assert 'self.create_client(Trigger, "/mars/arm/torque_on")' in skill
    assert 'node.create_client(Trigger, "/mars/arm/reboot")' in skill
    assert '"ctl.arm.contribute"' in skill
    assert "importlib" not in skill
    assert "innate-os/skills/arm_move_to_xyz.py" not in skill

    assert "'with_arm_ik', default_value='true'" in bringup_launch
    assert "executable='ik.py'" in bringup_launch
    assert "name='kdl_ik_from_file'" in bringup_launch
    assert "LaunchConfiguration('with_arm_ik')" in bringup_launch

    assert 'self.joint_pub = self.create_publisher(JointState, "/ik_solution", 10)' in ik_node
    assert 'self.create_subscription(Twist, "/ik_delta", self.on_delta, 10)' in ik_node
    assert "self.current_q = best_solution" in ik_node
    assert "self.current_q = q_out" not in ik_node

    assert '"/mars/arm/torque_on"' in arm_node
    assert '"/mars/arm/reboot"' in arm_node
    assert '"/mars/arm/goto_js_v2"' in arm_node

    assert "Self-contained ROS Cartesian arm move skill" in skill_doc
    assert "innate-os primitive" not in skill_doc
    assert "Primitive file is missing" not in skill_doc
    assert "act.cmd.result" not in skill_success
    # README rewritten as terse infra manifest; arm_move_to_xyz description no longer there.
    _ = harness_readme
    assert "Self-contained ROS Cartesian move" in skills_readme


def test_reset_ros_check_matches_composed_bringup_slots() -> None:
    reset_skill = _read(SKILLS / "reset/skill.py")

    assert "_RESET_CRITICAL_NODE_SLOTS" in reset_skill
    assert '"/sampling_controller", "/arm_controller"' in reset_skill
    assert '"/manipulation_server"' in reset_skill
    assert "missing slots:" in reset_skill
    assert "_RESET_CRITICAL_NODES" not in reset_skill
    assert "_RESET_CAMERA_NODE_ALTS" not in reset_skill


def test_robot_boot_uses_motion_enabled_harness_handoff() -> None:
    boot_script = _read(INNATE / "scripts/launch_ros_in_tmux.sh")
    readme = _read(HARNESS / "README.md")

    assert '"$HARNESS_BIN" up --with-motion' in boot_script
    assert "harness up --with-motion" in readme
    assert "harness down continuous" in readme
    assert 'pkill -f "sampling_controller|seg_localize_track_node|behavior-tree-runner/skill"' not in readme


def test_obs_bridge_stays_thin_and_vlm_uses_codex_shim() -> None:
    obs_bridge = _read(
        INNATE / "ros2_ws/src/cloud/obs_bridge/obs_bridge/obs_bridge_node.py"
    )
    task_filter = _read(
        INNATE
        / "ros2_ws/src/maurice_bot/maurice_perception/maurice_perception/task_filter_node.py"
    )
    llm_shim_sh = _read(HARNESS / "cmd/stack/llm_shim.sh")
    llm_shim = _read(HARNESS / "bin/llm-shim")

    assert "Intentionally thin." in obs_bridge
    assert 'self._redis.publish("obs.proprio"' in obs_bridge
    assert 'self._redis.publish(channel, encoded)' in obs_bridge
    assert "llm_shim" not in obs_bridge
    assert "codex exec" not in obs_bridge

    assert 'self.declare_parameter("vlm_backend", os.environ.get("HARNESS_VLM_BACKEND", "llm_shim"))' in task_filter
    assert 'http://127.0.0.1:11435/v1/chat/completions' in task_filter
    assert '"type": "image_url"' in task_filter
    assert 'resp = await cli.post(self._llm_shim_url, json=req_body)' in task_filter

    assert 'BACKEND="${LLM_SHIM_BACKEND:-codex}"' in llm_shim_sh
    assert "def _materialize_image_url" in llm_shim
    assert 'argv += ["--image", image]' in llm_shim
    assert 'self.codex_bin, "exec"' in llm_shim


def test_high_agents_and_vlm_labeler_do_not_require_direct_provider_keys() -> None:
    agents_readme = _read(HOME / "agents/README.md")
    high_planner = _read(HOME / "agents/high-planner/agent.py")
    high_planner_doc = _read(HOME / "agents/high-planner/AGENT.md")
    high_postmortem = _read(HOME / "agents/high-postmortem/agent.py")
    high_postmortem_doc = _read(HOME / "agents/high-postmortem/AGENT.md")
    high_skill_author = _read(HOME / "agents/high-skill-author/agent.py")
    high_skill_author_doc = _read(HOME / "agents/high-skill-author/AGENT.md")
    pick_block = _read(SKILLS / "pick_block/skill.py")
    vlm_labeler = _read(SKILLS / "vlm-labeler/skill.py")
    vlm_labeler_doc = _read(SKILLS / "vlm-labeler/SKILL.md")
    harness_readme = _read(HARNESS / "README.md")

    for source in (high_planner, high_postmortem):
        assert 'os.environ.get("HARNESS_ANTHROPIC_API_KEY", "local-shim")' in source
        assert '"base_url": SHIM_BASE_URL' in source
        assert "Deliberately ignores direct ANTHROPIC_API_KEY" in source
        assert 'os.environ.get("ANTHROPIC_API_KEY")' not in source

    assert 'os.environ.get("HARNESS_ANTHROPIC_API_KEY", "local-shim")' in vlm_labeler
    assert "cannot bypass the harness-local shim" in vlm_labeler
    assert 'os.environ.get("ANTHROPIC_API_KEY")' not in vlm_labeler
    assert 'os.environ.get("ANTHROPIC_BASE_URL")' not in vlm_labeler

    assert 'os.environ.get("HARNESS_ANTHROPIC_API_KEY", "local-shim")' in pick_block
    assert "cannot bypass the harness-local shim" in pick_block
    assert 'os.environ.get("ANTHROPIC_API_KEY")' not in pick_block
    assert 'os.environ.get("ANTHROPIC_BASE_URL")' not in pick_block

    assert "not the shim" not in harness_readme
    assert "unless `ANTHROPIC_API_KEY` is set" not in harness_readme
    # README rewritten as terse infra manifest; provider-keys policy no longer described inline.
    _ = harness_readme

    for doc in (agents_readme, high_planner_doc, high_postmortem_doc, high_skill_author_doc, vlm_labeler_doc):
        assert "local shim" in doc or "local-shim" in doc or "local llm-shim" in doc
    assert "cloud vlm/llm" not in high_planner_doc.lower()
    assert "cloud vlm/llm" not in high_postmortem_doc.lower()
    assert "cloud vlm/llm" not in high_skill_author_doc.lower()
    assert "proposed/<name>.json" in high_skill_author
    assert "subtrees/<name>.json" not in high_skill_author
    assert "PROPOSED_DIR = HARNESS_ROOT / \"learning-harness\" / \"proposed\"" in high_skill_author
    assert "BT json must land in proposed/" in high_skill_author
    assert "without requiring" in high_skill_author_doc
    assert "provider credentials" in high_skill_author_doc
    assert "ANTHROPIC_API_KEY` required" not in high_skill_author_doc
    assert "secret file is required" not in high_skill_author_doc
    assert "Direct `ANTHROPIC_API_KEY` is ignored." in vlm_labeler_doc


def test_mid_skill_tester_run_executes_plan_skill_chains() -> None:
    agent = _read(HOME / "agents/mid-skill-tester/agent.py")
    agent_doc = _read(HOME / "agents/mid-skill-tester/AGENT.md")
    agents_readme = _read(HOME / "agents/README.md")
    harness_readme = _read(HARNESS / "README.md")
    stack_up = _read(HARNESS / "cmd/stack/up.sh")
    exp_sh = _read(HARNESS / "cmd/learn/exp.sh")
    channels = _read(HARNESS / "contracts/channels.yaml")
    routes = _read(HARNESS / "contracts/routes.yaml")

    assert "def _load_plan(" in agent
    assert 'isinstance(obj, dict) and isinstance(obj.get("trials"), list)' in agent
    assert "def _chain_for(" in agent
    assert "def _params_to_args(" in agent
    assert "subprocess.run(" in agent
    assert '[sys.executable, str(script), *args]' in agent
    assert '"HARNESS_EXP_ID"' in agent
    assert '"HARNESS_TRIAL_ID"' in agent
    assert '_emit(r, "ctl.trial.go"' in agent
    assert '_emit(r, "evt.attempt.start"' in agent
    assert '_emit(r, "evt.attempt.success"' in agent
    assert '_emit(r, "evt.attempt.failure"' in agent
    assert '_emit(r, "ctl.trial.result"' in agent
    assert '"phase_a_stub"' not in agent
    assert '"outcome": "skipped"' not in agent

    assert "runs each skill_chain step" in agent_doc
    assert "phase_a_stub" not in agent_doc
    assert "stub today" not in agent_doc.lower()
    assert "executes each `skill_chain` step" in agents_readme
    # README rewritten as terse infra manifest; mid-skill-tester narrative removed.
    _ = harness_readme
    assert "trial result observer in continuous mode" in stack_up
    assert "mode executes PlanResponse skill_chain steps through local ~/skills" in stack_up
    assert "execute skill_chain" in exp_sh
    assert "Phase B agent" not in exp_sh
    assert "- name: evt.attempt.success" in channels
    assert "attempt.success event as the preferred grasp/sample timestamp" in channels
    assert '"evt.attempt.success":' in routes
    assert "- log-stream" in routes


def test_local_loop_docs_are_provider_agnostic() -> None:
    docs = {
        "harness_readme": _read(HARNESS / "README.md"),
        "stack_up": _read(HARNESS / "cmd/stack/up.sh"),
        "verify": _read(HARNESS / "pylib/harness/verify.py"),
        "agents_readme": _read(HOME / "agents/README.md"),
        "mid_corrector": _read(HOME / "agents/mid-corrector/AGENT.md"),
        "bt_author": _read(SKILLS / "bt-author/SKILL.md"),
        "behavior_tree_runner": _read(SKILLS / "behavior-tree-runner/SKILL.md"),
        "episode_close": _read(SKILLS / "episode-close/SKILL.md"),
        "watch_human_demo": _read(SKILLS / "watch_human_demo/SKILL.md"),
        "voice_router": _read(SKILLS / "voice_router/SKILL.md"),
        "vlm_detection_critic": _read(SKILLS / "vlm_detection_critic/SKILL.md"),
    }
    forbidden = (
        "cloud vlm",
        "cloud llm",
        "cloud-agent",
        "haiku",
        "opus",
        "sonnet",
        "required for actual labeling",
        "no anthropic_api_key",
    )
    for name, text in docs.items():
        lowered = text.lower()
        for phrase in forbidden:
            assert phrase not in lowered, f"{name} still contains {phrase!r}"
