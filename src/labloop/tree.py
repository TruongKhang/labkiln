"""Research Tree operations, H000 baseline anchor, Pareto frontier, and Markdown rendering."""

from __future__ import annotations

from labloop.models import (
    HypothesisNode,
    HypothesisStatus,
    MetricDirection,
    MetricsConfig,
    MetricSpec,
    ResearchTree,
    utc_now,
)


def next_hypothesis_id(tree: ResearchTree) -> str:
    max_num = 0
    for key in tree.nodes:
        if key.startswith("H") and key[1:].isdigit():
            max_num = max(max_num, int(key[1:]))
    return f"H{max_num + 1:03d}"


def add_baseline(
    tree: ResearchTree,
    *,
    title: str = "Baseline H000",
    direction_signature: str = "baseline",
    rationale: str = "Locked empirical baseline anchor prior to ideation.",
    estimated_gpu_hours: float = 0.5,
    hardware: bool = False,
) -> HypothesisNode:
    node = HypothesisNode(
        id="H000",
        parent_id=None,
        target_bottleneck_id=None,
        title=title,
        direction_signature=direction_signature,
        rationale=rationale,
        estimated_gpu_hours=estimated_gpu_hours,
        git_branch="labloop/baseline-h000",
        hardware=hardware,
    )
    tree.nodes["H000"] = node
    tree.baseline_hypothesis_id = "H000"
    tree.active_hypothesis_id = "H000"
    return node


def add_hypothesis(
    tree: ResearchTree,
    *,
    title: str,
    direction_signature: str,
    target_bottleneck_id: str | None = None,
    parent_id: str | None = None,
    rationale: str = "",
    falsification_criterion: str = "",
    predicted_gain: float = 0.05,
    estimated_gpu_hours: float = 1.0,
    hardware: bool = False,
) -> HypothesisNode:
    hyp_id = next_hypothesis_id(tree)
    resolved_parent = parent_id if parent_id is not None else tree.baseline_hypothesis_id
    node = HypothesisNode(
        id=hyp_id,
        parent_id=resolved_parent,
        target_bottleneck_id=target_bottleneck_id,
        title=title,
        direction_signature=direction_signature,
        rationale=rationale,
        falsification_criterion=falsification_criterion,
        predicted_gain=predicted_gain,
        estimated_gpu_hours=estimated_gpu_hours,
        git_branch=f"labloop/hyp-{hyp_id.lower()}",
        hardware=hardware,
    )
    tree.nodes[hyp_id] = node
    tree.active_hypothesis_id = hyp_id
    return node


def _is_better(a: float, b: float, direction: MetricDirection) -> bool:
    return a > b if direction == MetricDirection.MAXIMIZE else a < b


def _is_not_worse(a: float, b: float, direction: MetricDirection) -> bool:
    return a >= b if direction == MetricDirection.MAXIMIZE else a <= b


def _dominates(
    cand_a: dict[str, float],
    cand_b: dict[str, float],
    specs: list[MetricSpec],
) -> bool:
    strictly_better = False
    for spec in specs:
        if spec.name not in cand_a or spec.name not in cand_b:
            return False
        va, vb = cand_a[spec.name], cand_b[spec.name]
        if not _is_not_worse(va, vb, spec.direction):
            return False
        if _is_better(va, vb, spec.direction):
            strictly_better = True
    return strictly_better


def compute_pareto_frontier(tree: ResearchTree, metrics_config: MetricsConfig) -> list[str]:
    specs = [metrics_config.primary, *metrics_config.pareto]
    eligible: list[HypothesisNode] = []
    for node in tree.nodes.values():
        node.pareto_frontier = False
        if node.status in {
            HypothesisStatus.FALSIFIED,
            HypothesisStatus.GATED_OUT,
            HypothesisStatus.DROPPED,
        }:
            continue
        if all(spec.name in node.metrics for spec in specs):
            eligible.append(node)

    frontier_ids: list[str] = []
    for node in eligible:
        dominated = any(
            other.id != node.id and _dominates(other.metrics, node.metrics, specs)
            for other in eligible
        )
        if not dominated:
            node.pareto_frontier = True
            node.updated_at = utc_now()
            frontier_ids.append(node.id)
    return sorted(frontier_ids)


def best_verified_node(
    tree: ResearchTree,
    metrics_config: MetricsConfig,
    *,
    exclude_ids: set[str] | None = None,
) -> HypothesisNode | None:
    excluded = exclude_ids or set()
    primary = metrics_config.primary
    candidates = [
        n
        for n in tree.nodes.values()
        if n.id not in excluded
        and n.status
        not in {
            HypothesisStatus.FALSIFIED,
            HypothesisStatus.GATED_OUT,
            HypothesisStatus.PROPOSED,
            HypothesisStatus.DROPPED,
        }
        and primary.name in n.metrics
    ]
    if not candidates:
        return None
    reverse = primary.direction == MetricDirection.MAXIMIZE
    return sorted(candidates, key=lambda n: n.metrics[primary.name], reverse=reverse)[0]


def metric_improved(
    current: float,
    baseline: float | None,
    spec: MetricSpec,
) -> bool:
    if baseline is None:
        return True
    if spec.direction == MetricDirection.MAXIMIZE:
        return (current - baseline) >= spec.min_delta
    return (baseline - current) >= spec.min_delta


def goal_reached(value: float, spec: MetricSpec) -> bool:
    if spec.goal is None:
        return False
    if spec.direction == MetricDirection.MAXIMIZE:
        return value >= spec.goal
    return value <= spec.goal


def render_tree_markdown(tree: ResearchTree, metrics_config: MetricsConfig) -> str:
    if not tree.nodes:
        return "_No hypotheses registered yet._\n"

    primary_name = metrics_config.primary.name
    base_node = tree.nodes.get(tree.baseline_hypothesis_id or "")
    base_val = base_node.metrics.get(primary_name) if base_node else None

    children_map: dict[str | None, list[HypothesisNode]] = {}
    for node in sorted(tree.nodes.values(), key=lambda n: n.id):
        children_map.setdefault(node.parent_id, []).append(node)

    lines: list[str] = ["# Research Tree", ""]

    def _walk(parent_id: str | None, depth: int) -> None:
        for node in children_map.get(parent_id, []):
            indent = "  " * depth
            badges: list[str] = []
            if node.id == tree.baseline_hypothesis_id:
                badges.append("BASELINE")
            if node.pareto_frontier:
                badges.append("★")
            badge_str = f" [{' '.join(badges)}]" if badges else ""
            if primary_name in node.metrics:
                val = node.metrics[primary_name]
                if base_val is not None and node.id != tree.baseline_hypothesis_id:
                    delta = val - base_val
                    metric_str = f"{primary_name}={val:.4f} (Δ{delta:+.4f} vs {base_node.id})"
                else:
                    metric_str = f"{primary_name}={val:.4f}"
            else:
                metric_str = "no-metrics"
            bn = node.target_bottleneck_id or "-"
            lines.append(
                f"{indent}- **{node.id}** [{node.status.value}]{badge_str} ({bn}) "
                f"{node.title} — `{metric_str}`"
            )
            _walk(node.id, depth + 1)

    _walk(None, 0)
    return "\n".join(lines) + "\n"
