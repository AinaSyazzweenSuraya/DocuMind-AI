"""Guard: phase ordering rules of tasks.md are enforced (Req 20.11, 20.14, 20.15)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
TASKS_MD = REPO_ROOT / ".kiro" / "specs" / "documind-ai" / "tasks.md"
DECISIONS_MD = REPO_ROOT / "docs" / "decisions.md"

PHASE_RE = re.compile(r"^### Phase (\d+):")
TASK_RE = re.compile(r"^\s*- \[([ x\-~])\] (\d+(?:\.\d+)?)\.?\s+(.*)$")
ID_RE = re.compile(r"^\d+(?:\.\d+)?$")
GATE_RE = re.compile(r"^Phase gate:\s*(\d+)$")


@dataclass
class Task:
    id: str
    phase: int
    state: str
    title: str
    deps: list[str] = field(default_factory=list)
    gates: list[str] = field(default_factory=list)
    has_children: bool = False

    @property
    def is_checkpoint(self) -> bool:
        return "." not in self.id and self.title.lower().startswith(("checkpoint", "final checkpoint"))


@dataclass
class Plan:
    tasks: dict[str, Task]
    waves: list[list[str]]

    def wave_of(self) -> dict[str, int]:
        return {t: i for i, wave in enumerate(self.waves) for t in wave}

    def checkpoints(self) -> dict[int, Task]:
        return {t.phase: t for t in self.tasks.values() if t.is_checkpoint}

    def leaves(self, phase: int) -> list[Task]:
        return [
            t
            for t in self.tasks.values()
            if t.phase == phase and not t.is_checkpoint and ("." in t.id or not t.has_children)
        ]


def parse_plan(text: str) -> Plan:
    tasks: dict[str, Task] = {}
    phase = 0
    current: Task | None = None
    in_depends = False
    depends_buf = ""

    def flush() -> None:
        nonlocal depends_buf, in_depends
        if current is not None and depends_buf:
            for token in (p.strip() for p in depends_buf.split(",")):
                gate = GATE_RE.match(token)
                if gate:
                    current.gates.append(gate.group(1))
                elif ID_RE.match(token):
                    current.deps.append(token)
        depends_buf = ""
        in_depends = False

    for line in text.splitlines():
        if line.startswith("## Task Dependency Graph"):
            flush()
            break
        heading = PHASE_RE.match(line)
        if heading:
            flush()
            phase = int(heading.group(1))
            current = None
            continue
        match = TASK_RE.match(line)
        if match and phase:
            flush()
            state, task_id, title = match.groups()
            current = Task(task_id, phase, state, title)
            tasks[task_id] = current
            if "." in task_id and task_id.split(".")[0] in tasks:
                tasks[task_id.split(".")[0]].has_children = True
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("- _Depends on:"):
            flush()
            in_depends = True
            depends_buf = stripped[len("- _Depends on:"):]
        elif in_depends and stripped and not stripped.startswith("- "):
            depends_buf += " " + stripped
        else:
            if in_depends and stripped.startswith("- "):
                flush()
        if in_depends and depends_buf.rstrip().endswith("_"):
            depends_buf = depends_buf.rstrip()[:-1]
            flush()
    flush()

    graph = re.search(r"## Task Dependency Graph.*?```json\s*(\{.*?\})\s*```", text, re.S)
    assert graph, "Task Dependency Graph JSON block not found"
    waves = [w["tasks"] for w in sorted(json.loads(graph.group(1))["waves"], key=lambda w: w["id"])]
    return Plan(tasks, waves)


def check_plan(plan: Plan, approved: set[str]) -> list[str]:
    errors: list[str] = []
    checkpoints = plan.checkpoints()
    phases = sorted({t.phase for t in plan.tasks.values()})
    wave_of = plan.wave_of()

    for phase in phases:
        if phase not in checkpoints:
            errors.append(f"phase {phase} has no checkpoint")

    for phase in phases:
        if phase < 2 or phase - 1 not in checkpoints:
            continue
        prev = checkpoints[phase - 1]
        for leaf in plan.leaves(phase):
            if prev.id not in leaf.gates:
                errors.append(f"{leaf.id} lacks 'Phase gate: {prev.id}'")
            if leaf.state == "x" and (prev.state != "x" or prev.id not in approved):
                errors.append(f"{leaf.id} is done but checkpoint {prev.id} is not done and approved")

    for phase, cp in checkpoints.items():
        for leaf in plan.leaves(phase):
            if leaf.id not in cp.deps:
                errors.append(f"checkpoint {cp.id} omits leaf {leaf.id}")

    for task in plan.tasks.values():
        if task.id not in wave_of:
            if "." in task.id or task.is_checkpoint:
                errors.append(f"{task.id} is not in any wave")
            continue
    for phase, cp in checkpoints.items():
        if cp.id not in wave_of:
            continue
        for leaf in plan.leaves(phase + 1):
            if leaf.id in wave_of and wave_of[leaf.id] <= wave_of[cp.id]:
                errors.append(f"{leaf.id} (phase {phase + 1}) is in wave {wave_of[leaf.id]}, not after checkpoint {cp.id}")

    for task in plan.tasks.values():
        for dep in task.deps:
            if dep in wave_of and task.id in wave_of and wave_of[dep] >= wave_of[task.id]:
                errors.append(f"{task.id} (wave {wave_of[task.id]}) is not after prerequisite {dep} (wave {wave_of[dep]})")
    return errors


def approved_checkpoints() -> set[str]:
    if not DECISIONS_MD.exists():
        return set()
    return set(re.findall(r"Checkpoint (\d+): APPROVED", DECISIONS_MD.read_text(encoding="utf-8")))


def _plan() -> Plan:
    return parse_plan(TASKS_MD.read_text(encoding="utf-8"))


def test_checkpoint_ids_are_derived_from_the_file() -> None:
    ids = [cp.id for _, cp in sorted(_plan().checkpoints().items())]
    assert ids == ["10", "20", "29", "35", "43", "49", "54", "61"]


def test_tasks_md_satisfies_phase_gate_rules() -> None:
    errors = check_plan(_plan(), approved_checkpoints())
    assert not errors, "\n".join(errors)


SAMPLE = """\
### Phase 1: A

- [x] 1. Work
  - [x] 1.1 Leaf
    - _Depends on: none_
- [x] 2. Checkpoint - Phase 1
  - _Depends on: 1.1_

### Phase 2: B

- [ ] 3. Work
  - [ ] 3.1 Leaf
    - _Depends on: Phase gate: 2_
- [ ] 4. Checkpoint - Phase 2
  - _Depends on: 3.1_

## Task Dependency Graph
```json
{ "waves": [
  { "id": 0, "tasks": ["1.1"] },
  { "id": 1, "tasks": ["2"] },
  { "id": 2, "tasks": ["3.1"] },
  { "id": 3, "tasks": ["4"] }
] }
```
"""


def test_sample_plan_is_valid() -> None:
    assert check_plan(parse_plan(SAMPLE), {"2"}) == []


def test_missing_phase_gate_is_detected() -> None:
    bad = SAMPLE.replace("_Depends on: Phase gate: 2_", "_Depends on: none_")
    assert any("lacks 'Phase gate: 2'" in e for e in check_plan(parse_plan(bad), {"2"}))


def test_checkpoint_omitting_leaf_is_detected() -> None:
    bad = SAMPLE.replace("_Depends on: 3.1_", "_Depends on: none_")
    assert any("checkpoint 4 omits leaf 3.1" in e for e in check_plan(parse_plan(bad), {"2"}))


def test_next_phase_leaf_before_checkpoint_wave_is_detected() -> None:
    bad = SAMPLE.replace('{ "id": 1, "tasks": ["2"] },\n  { "id": 2, "tasks": ["3.1"] }', '{ "id": 1, "tasks": ["2", "3.1"] }')
    assert any("not after checkpoint 2" in e for e in check_plan(parse_plan(bad), {"2"}))


def test_task_before_prerequisite_is_detected() -> None:
    bad = SAMPLE.replace("_Depends on: none_", "_Depends on: 2_", 1)
    assert any("not after prerequisite 2" in e for e in check_plan(parse_plan(bad), {"2"}))


def test_done_leaf_without_approved_checkpoint_is_detected() -> None:
    bad = SAMPLE.replace("- [ ] 3.1 Leaf", "- [x] 3.1 Leaf")
    assert any("is done but checkpoint 2" in e for e in check_plan(parse_plan(bad), set()))
    assert check_plan(parse_plan(bad), {"2"}) == []
