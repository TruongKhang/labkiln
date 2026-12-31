"""Cross-model adversarial reviewer adapter (packet, external CLI, or OpenAI-compatible HTTP)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.request
from pathlib import Path

from labkiln.models import ReviewResult
from labkiln.state import (
    WorkspacePaths,
    atomic_write_text,
    find_run_dir,
    load_config,
    load_metrics,
    load_problem_state,
    load_sentinel_report,
    load_tree,
    save_review_result,
)


def build_review_packet(paths: WorkspacePaths, hyp_id: str) -> Path:
    tree = load_tree(paths)
    problem_state = load_problem_state(paths)
    if hyp_id not in tree.nodes:
        raise KeyError(f"Hypothesis not found: {hyp_id}")
    node = tree.nodes[hyp_id]
    run_dir = find_run_dir(paths, node.latest_run_id) if node.latest_run_id else None
    metrics = load_metrics(run_dir) if run_dir else None
    sentinel = load_sentinel_report(run_dir) if run_dir else None

    protocol_path = paths.hypothesis_dir(hyp_id) / "protocol.md"
    protocol_text = (
        protocol_path.read_text(encoding="utf-8") if protocol_path.exists() else "_No protocol.md._"
    )
    metrics_json = metrics.model_dump_json(indent=2) if metrics else "{}"
    sentinel_json = sentinel.model_dump_json(indent=2) if sentinel else "{}"
    bn_text = (
        "\n".join(
            f"- {b.id} [{b.status.value}] (conf={b.confidence:.2f}): {b.description}"
            for b in problem_state.bottlenecks
        )
        or "- None"
    )

    prompt = (
        "# Adversarial Fresh-Context Research Review\n\n"
        "You are an independent, skeptical senior reviewer. Do NOT trust executor summaries.\n"
        "Judge strictly from the Problem State, Protocol, raw Metrics, and Sentinel Report.\n"
        "Return ONLY valid JSON matching the schema below.\n\n"
        "## Goal & Problem State\n"
        f"**Goal:** {problem_state.goal}\n"
        f"{bn_text}\n\n"
        f"## Hypothesis {hyp_id}: {node.title}\n"
        f"- Direction Signature: `{node.direction_signature}`\n"
        f"- Falsification Criterion: {node.falsification_criterion}\n"
        f"- Tier Completed: {node.tier_completed}\n\n"
        f"## Protocol\n{protocol_text}\n\n"
        f"## Raw Metrics (`metrics.json`)\n```json\n{metrics_json}\n```\n\n"
        f"## Sentinel Report\n```json\n{sentinel_json}\n```\n\n"
        "## Required JSON Response Schema\n"
        "```json\n"
        "{\n"
        f'  "hypothesis_id": "{hyp_id}",\n'
        '  "score": 0.0,\n'
        '  "verdict": "ready | refine | pivot | reject",\n'
        '  "weaknesses": ["..."],\n'
        '  "required_probes": ["..."],\n'
        '  "claim_violations": ["..."],\n'
        '  "reviewer_id": "model-name"\n'
        "}\n"
        "```\n"
    )
    out = paths.reviews_dir / f"{hyp_id}_review_request.md"
    atomic_write_text(out, prompt)
    return out


def _extract_json_object(raw_text: str) -> dict:
    raw_text = raw_text.strip()
    if raw_text.startswith("{"):
        return json.loads(raw_text)
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_text, flags=re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))
    brace = re.search(r"\{.*\}", raw_text, flags=re.DOTALL)
    if brace:
        return json.loads(brace.group(0))
    raise ValueError("Could not parse JSON ReviewResult from reviewer output.")


def run_review(paths: WorkspacePaths, hyp_id: str) -> tuple[Path, ReviewResult | None]:
    config = load_config(paths)
    packet_path = build_review_packet(paths, hyp_id)
    rev_cfg = config.reviewer

    if rev_cfg.mode == "packet":
        return packet_path, None

    if rev_cfg.mode == "cli":
        if not rev_cfg.command:
            raise ValueError("reviewer.command must be set when reviewer.mode == 'cli'.")
        cmd_str = rev_cfg.command.format(prompt_file=str(packet_path))
        proc = subprocess.run(
            cmd_str,
            shell=True,
            cwd=str(paths.root),
            capture_output=True,
            text=True,
            timeout=600,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Reviewer CLI failed ({proc.returncode}): {proc.stderr.strip()}")
        data = _extract_json_object(proc.stdout)
        result = ReviewResult.model_validate(data)
        save_review_result(paths, result)
        return packet_path, result

    if rev_cfg.mode == "openai_compat":
        if not rev_cfg.api_base_url or not rev_cfg.model:
            raise ValueError(
                "reviewer.api_base_url and reviewer.model must be set for openai_compat mode."
            )
        api_key = os.environ.get(rev_cfg.api_key_env, "")
        url = rev_cfg.api_base_url.rstrip("/") + "/chat/completions"
        payload = {
            "model": rev_cfg.model,
            "messages": [
                {"role": "system", "content": "Return ONLY a JSON object matching the schema."},
                {"role": "user", "content": packet_path.read_text(encoding="utf-8")},
            ],
            "temperature": 0.1,
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        data = _extract_json_object(content)
        result = ReviewResult.model_validate(data)
        save_review_result(paths, result)
        return packet_path, result

    raise ValueError(f"Unsupported reviewer mode: {rev_cfg.mode}")
