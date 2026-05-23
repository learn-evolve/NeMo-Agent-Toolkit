# System Design Diagrams

Date: 2026-05-23

This document maps the live repository layout across:

- `/home/jetson1/.learning-harness`
- `/home/jetson1/skills`
- `/home/jetson1/agents`
- `/home/jetson1/innate-os`

## Current System

```mermaid
flowchart LR
  Operator[Operator voice or CLI]
  Brain[innate-os brain client]
  BrainDirectives[innate-os directive agents]
  ROS[ROS 2 graph and robot drivers]
  Robot[Robot hardware]
  Redis[(Redis bus)]
  Harness[learning-harness CLI and stack]
  BT[behavior-tree-runner root tree]
  OESkills[OpenEvolve projects]
  Skills[skills repo daemons and one-shot skills]
  Agents[agents repo high and mid agents]
  LLMShim[llm-shim local HTTP gateway]
  Backend{Selected backend}
  Codex[local Codex CLI]
  OpenAI[OpenAI compatible upstream]
  Anthropic[Anthropic compatible upstream]

  Operator --> Brain
  Operator --> Harness
  Brain --> BrainDirectives
  Brain --> ROS
  Brain --> Redis
  ROS --> Robot
  Robot --> ROS
  ROS --> Redis

  Harness --> Redis
  Harness --> BT
  Harness --> OESkills
  BT --> Redis
  BT --> Skills
  Skills <--> Redis
  Skills <--> ROS

  Agents <--> Redis
  OESkills --> LLMShim
  Agents --> LLMShim
  LLMShim --> Backend
  Backend --> Codex
  Backend --> OpenAI
  Backend --> Anthropic
```

## Runtime Flow

```mermaid
sequenceDiagram
  participant User as Operator
  participant Brain as innate-os brain
  participant Harness as learning-harness
  participant Bus as Redis
  participant BT as behavior-tree-runner
  participant Skill as skills daemons
  participant ROS as ROS robot layer
  participant LLM as llm-shim

  User->>Brain: voice or chat goal
  Brain->>Bus: publish ctl.voice or task intent
  User->>Harness: harness up or task command
  Harness->>Bus: publish ctl.task.set and trial lifecycle
  Harness->>BT: start root behavior tree
  BT->>Bus: emit task and trial events
  Bus->>Skill: goal router, supervisor, critics, motion services
  Skill->>ROS: validated robot actions
  ROS-->>Skill: sensor and action feedback
  Skill-->>Bus: progress, complete, fail, observations
  BT-->>Bus: wait for completion contracts
  Harness->>LLM: plan, refine, author, or postmortem calls
  LLM-->>Harness: model output through selected backend
```

## What Will Run

Safe `harness up` starts Redis, the LLM shim, the Codex tmux helper, logs, and
safe continuous services. Motion services and the root BT are gated behind
`harness up --with-motion`.

The current continuous service set is declared in `cmd/stack/up.sh`. It
includes system monitoring, low ingest, voice routing, narration, robot bringup,
goal routing, task supervision, base exploration, VLM critics, scene critics,
BT refinement, mid-level agents, BT authoring, and BT running.

The `innate-os` brain can load multiple directive agents, but it runs one active
directive at a time through its current-directive selection. The harness agents
under `/home/jetson1/agents` are separate long-running reasoning workers and do
not become innate-os brain directives automatically.

## Redesign I Would Aim For

```mermaid
flowchart TB
  UI[Operator interfaces]
  Gateway[Command and policy gateway]
  Registry[Unified skill registry]
  Contracts[Typed event contracts]
  EventBus[(Redis Streams or NATS JetStream)]
  Supervisor[Declarative stack supervisor]
  RobotCore[robot-core ROS drivers controllers safety]
  Arbiter[Motion safety arbiter]
  Orchestration[BT and mission orchestration]
  Learning[Learning and agent layer]
  LLMGateway[llm-gateway]
  Data[Runs state datasets traces]

  UI --> Gateway
  Gateway --> Contracts
  Contracts --> EventBus
  Registry --> Orchestration
  Registry --> RobotCore
  Supervisor --> RobotCore
  Supervisor --> Orchestration
  Supervisor --> Learning
  Orchestration <--> EventBus
  Learning <--> EventBus
  RobotCore <--> EventBus
  Orchestration --> Arbiter
  Learning --> LLMGateway
  Arbiter --> RobotCore
  EventBus --> Data
  LLMGateway --> Data
```

The main simplification is to make contracts and ownership explicit:

- One skill registry should describe both harness skills and innate robot
  primitives, then generate adapters for ROS actions, BT leaves, and CLI calls.
- One typed event layer should own schemas, replay, acknowledgements, and
  idempotency. Raw pubsub can remain only for telemetry that does not need
  durable semantics.
- One stack supervisor should replace the shell service table with a declarative
  config containing dependencies, restart policy, safety class, and logs.
- Motion authority should end at a safety arbiter. LLMs, OE, BTs, and agents
  publish intent; the arbiter owns final command admission.
- LLM usage should stay behind `llm-shim` with backend selection through
  `.env`, provider-specific credentials, budgets, and traces centralized there.

## jiyai-1 Skills Branch

I checked the local and remote refs for `/home/jetson1/skills` and did not find
a `jiyai-1` branch or any branch name containing `jiyai`. The repo is currently
on `codex/5-21` with local uncommitted changes, so I did not switch branches or
modify it while auditing.
