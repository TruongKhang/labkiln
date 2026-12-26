"""Multi-agent skill installer for Antigravity, Claude Code, Codex CLI, and Cursor."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from labloop.state import atomic_write_text

POINTER_START = "<!-- LABLOOP_INTEGRATION_START -->"
POINTER_END = "<!-- LABLOOP_INTEGRATION_END -->"

POINTER_BLOCK = f"""{POINTER_START}
## LabLoop Research Harness Integration

This workspace uses `labloop` for idea-in-the-loop ML, Computer Vision, and Robotics research:
- State files: `labloop.yaml`, `problem_state.yaml`, `idea_pool.json`, `research_tree.json`,
  `wiki/lessons.yaml`, `.labloop/ledger.jsonl`.
- Start unattended/hybrid ticks with `labloop next --json` and activate **`research-pipeline`**
  plus every domain mixin listed in `labloop.yaml -> domains`; use **`paper-writing`** once
  `labloop next --json` reaches `SYNTHESIZE_REPORT` with verified metrics.
- See `docs/WORKFLOW_GUIDE.md` in the `labloop` harness repository for end-to-end stage
  transitions, parallel sub-agent orchestration, and `labloop hyp drop` early-drop flows.
- Always anchor baseline `H000` before ideation, commit before verify on `labloop/hyp-<id>`,
  separate `INVALID_HARNESS`/`INFRA_ERROR` from scientific falsification, run fresh-context
  Fork-and-Flush on `PIVOT`, and never bypass `labloop safety-approve` for real-robot/ROS 2 runs.
{POINTER_END}
"""


def default_skills_source() -> Path:
    return Path(__file__).resolve().parents[2] / "skills"


def _upsert_pointer_file(path: Path, header_prefix: str = "") -> None:
    if path.exists():
        content = path.read_text(encoding="utf-8")
        if POINTER_START in content and POINTER_END in content:
            pre = content.split(POINTER_START, 1)[0]
            post = content.split(POINTER_END, 1)[1]
            atomic_write_text(path, pre + POINTER_BLOCK + post.lstrip("\n"))
        else:
            sep = "" if content.endswith("\n") else "\n"
            atomic_write_text(path, content + sep + "\n" + POINTER_BLOCK)
    else:
        atomic_write_text(path, header_prefix + POINTER_BLOCK)


def _install_skill_dir(src: Path, dst: Path, mode: str) -> None:
    if dst.exists() or dst.is_symlink():
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        else:
            shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if mode == "symlink":
        os.symlink(src.resolve(), dst, target_is_directory=True)
    else:
        shutil.copytree(src, dst)


def install_skills(
    dest_root: Path,
    *,
    targets: list[str] | None = None,
    mode: str = "copy",
    skills_dir: Path | None = None,
) -> dict[str, list[str]]:
    src_root = (skills_dir or default_skills_source()).resolve()
    if not src_root.is_dir():
        raise FileNotFoundError(f"Skills source directory not found: {src_root}")

    skill_dirs = sorted(p for p in src_root.iterdir() if p.is_dir() and (p / "SKILL.md").exists())
    if not skill_dirs:
        raise ValueError(f"No valid SKILL.md directories found in {src_root}")

    selected = [t.strip().lower() for t in (targets or ["antigravity", "claude"])]
    installed: dict[str, list[str]] = {}
    dest = dest_root.resolve()

    agent_skills_done = False
    for target in selected:
        if target in {"antigravity", "codex", "cursor"}:
            out_dir = dest / ".agents" / "skills"
            if not agent_skills_done:
                names = []
                for sd in skill_dirs:
                    _install_skill_dir(sd, out_dir / sd.name, mode)
                    names.append(sd.name)
                agent_skills_done = True
            else:
                names = [sd.name for sd in skill_dirs]
            installed[target] = names

            if target in {"antigravity", "codex"}:
                _upsert_pointer_file(dest / "AGENTS.md")
            elif target == "cursor":
                mdc_header = (
                    "---\ndescription: LabLoop research harness and skill routing\n"
                    "alwaysApply: true\n---\n\n"
                )
                _upsert_pointer_file(dest / ".cursor" / "rules" / "labloop.mdc", mdc_header)
        elif target == "claude":
            out_dir = dest / ".claude" / "skills"
            names = []
            for sd in skill_dirs:
                _install_skill_dir(sd, out_dir / sd.name, mode)
                names.append(sd.name)
            installed[target] = names
            _upsert_pointer_file(dest / "CLAUDE.md")
        else:
            raise ValueError(
                f"Unknown target '{target}'. Valid targets: antigravity, claude, codex, cursor."
            )

    return installed
