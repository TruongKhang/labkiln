"""Tests validating all 23 skills, YAML frontmatter, relative links, and multi-agent installer."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from labloop.installer import install_skills

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"
LINK_RE = re.compile(r"\[[^\]]+\]\(((?:references|scripts)/[^)#]+)\)")

EXPECTED_SKILLS = {
    "research-pipeline",
    "research-wiki",
    "research-lit",
    "idea-discovery",
    "novelty-and-rank",
    "experiment-plan",
    "experiment-bridge",
    "failure-repair",
    "auto-review-audit",
    "trial-eval-and-report",
    "paper-writing",
    "paper-figures",
    "citation-and-claim-audit",
    "paper-improvement-loop",
    "rebuttal-and-revision",
    "ml-training-distributed",
    "vision-and-perception",
    "isaac-sim-lab",
    "mujoco-gpu-sim",
    "robot-rl",
    "lerobot-imitation-vla",
    "ros2-bringup",
    "physical-safety-protocol",
}


def test_all_23_skills_have_valid_frontmatter_and_no_broken_links() -> None:
    assert len(EXPECTED_SKILLS) == 23
    found = {p.name for p in SKILLS_DIR.iterdir() if p.is_dir() and (p / "SKILL.md").exists()}
    assert found == EXPECTED_SKILLS

    for name in sorted(EXPECTED_SKILLS):
        sfile = SKILLS_DIR / name / "SKILL.md"
        text = sfile.read_text(encoding="utf-8")
        assert text.startswith("---\n"), f"{name}: missing YAML frontmatter"
        assert "../../docs/" not in text, f"{name}: must not use non-portable ../../docs/ links"
        parts = text.split("---", 2)
        fm = yaml.safe_load(parts[1])
        assert fm["name"] == name
        assert isinstance(fm["description"], str) and len(fm["description"]) >= 40
        for match in LINK_RE.finditer(text):
            rel = match.group(1)
            assert (sfile.parent / rel).exists(), f"{name}: broken link {rel}"


def test_installer_multi_agent_copy(tmp_path: Path) -> None:
    res = install_skills(
        tmp_path, targets=["antigravity", "claude", "codex", "cursor"], mode="copy"
    )
    assert len(res["antigravity"]) == 23
    assert len(res["claude"]) == 23
    assert (tmp_path / ".agents" / "skills" / "research-pipeline" / "SKILL.md").exists()
    assert (tmp_path / ".agents" / "skills" / "paper-writing" / "SKILL.md").exists()
    assert (
        tmp_path / ".agents" / "skills" / "paper-writing" / "scripts" / "build_paper_claims.py"
    ).exists()
    assert (
        tmp_path
        / ".agents"
        / "skills"
        / "paper-writing"
        / "references"
        / "templates"
        / "neurips2025.tex"
    ).exists()
    assert (tmp_path / ".agents" / "skills" / "paper-figures" / "SKILL.md").exists()
    assert (
        tmp_path / ".agents" / "skills" / "paper-figures" / "scripts" / "figure_renderer.py"
    ).exists()
    assert (tmp_path / ".agents" / "skills" / "citation-and-claim-audit" / "SKILL.md").exists()
    assert (
        tmp_path / ".agents" / "skills" / "citation-and-claim-audit" / "scripts" / "cx_verify.py"
    ).exists()
    assert (tmp_path / ".agents" / "skills" / "rebuttal-and-revision" / "SKILL.md").exists()
    assert (tmp_path / ".agents" / "skills" / "paper-improvement-loop" / "SKILL.md").exists()
    assert (
        tmp_path
        / ".agents"
        / "skills"
        / "paper-improvement-loop"
        / "references"
        / "aris-auto-paper-improvement-loop.md"
    ).exists()
    assert (
        tmp_path
        / ".agents"
        / "skills"
        / "ml-training-distributed"
        / "references"
        / "pytorch-fsdp2-tutorial.md"
    ).exists()
    assert (tmp_path / ".claude" / "skills" / "isaac-sim-lab" / "SKILL.md").exists()
    assert (tmp_path / ".claude" / "skills" / "paper-writing" / "SKILL.md").exists()
    assert (tmp_path / ".claude" / "skills" / "paper-figures" / "SKILL.md").exists()
    assert (tmp_path / "AGENTS.md").exists()
    assert (tmp_path / "CLAUDE.md").exists()
    assert (tmp_path / ".cursor" / "rules" / "labloop.mdc").exists()
