"""Pydantic schemas for LabLoop research state, idea pool, experiments, Sentinels, and reviews."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


class DomainType(StrEnum):
    DL_TRAINING = "dl_training"
    COMPUTER_VISION = "computer_vision"
    ML_VISION = "ml_vision"  # Compatibility alias expanded to dl_training + computer_vision
    ISAAC_LAB = "isaac_lab"
    PHYSICS_SIM = "physics_sim"
    RL_CONTROL = "rl_control"
    ROBOTICS_VLA = "robotics_vla"
    ROS2_REAL = "ros2_real"


class AutonomyMode(StrEnum):
    COPILOT = "copilot"
    HYBRID = "hybrid"
    AUTO = "auto"


class MetricDirection(StrEnum):
    MAXIMIZE = "maximize"
    MINIMIZE = "minimize"


class MetricSpec(BaseModel):
    name: str
    direction: MetricDirection = MetricDirection.MAXIMIZE
    goal: float | None = None
    min_delta: float = 0.005


class MetricsConfig(BaseModel):
    primary: MetricSpec = Field(
        default_factory=lambda: MetricSpec(
            name="primary_metric",
            direction=MetricDirection.MAXIMIZE,
            goal=0.85,
            min_delta=0.01,
        )
    )
    pareto: list[MetricSpec] = Field(default_factory=list)


class BudgetsConfig(BaseModel):
    tier0_timeout_sec: int = 300
    tier1_timeout_sec: int = 3600
    tier2_timeout_sec: int = 14400
    warmup_grace_sec: int = 180
    early_stop_min_progress: float = 0.30
    early_stop_margin: float = 0.10
    infra_circuit_breaker_limit: int = 3
    max_pilot_ideas: int = 3
    max_total_gpu_hours: float = 24.0
    max_pivots: int = 5
    pivot_stale_threshold: int = 2
    human_stale_threshold: int = 4
    min_eval_episodes: int = 50
    min_tier2_seeds: int = 3


class ComputeTarget(BaseModel):
    type: Literal["local", "ssh"] = "local"
    python_cmd: str = "uv run python"
    host: str | None = None
    user: str | None = None
    port: int = 22
    remote_dir: str | None = None
    sync_mode: Literal["auto", "rsync", "tar_ssh"] = "auto"
    exclude_globs: list[str] = Field(
        default_factory=lambda: [
            ".git",
            ".venv",
            "__pycache__",
            "*.pyc",
            ".pytest_cache",
            "*.ckpt",
            "*.pt",
            "*.pth",
            "*.safetensors",
            "data/raw",
        ]
    )
    pull_max_mb: int = 50


class ComputeConfig(BaseModel):
    default_target: str = "local"
    targets: dict[str, ComputeTarget] = Field(
        default_factory=lambda: {
            "local": ComputeTarget(type="local", python_cmd="uv run python"),
        }
    )


class PaperReviewerEntry(BaseModel):
    name: str
    persona: str = "independent skeptical senior reviewer"
    mode: Literal["packet", "cli", "openai_compat"] = "packet"
    command: str = ""
    api_base_url: str = ""
    api_key_env: str = "OPENAI_API_KEY"
    model: str = ""


class ReviewerConfig(BaseModel):
    mode: Literal["packet", "cli", "openai_compat"] = "packet"
    command: str = ""
    api_base_url: str = ""
    api_key_env: str = "OPENAI_API_KEY"
    model: str = ""
    min_score: float = 6.5
    paper_reviewers: list[PaperReviewerEntry] = Field(default_factory=list)
    paper_max_rounds: int = 2
    paper_target_score: float = 7.5


class SafetyConfig(BaseModel):
    allow_hardware_execution: bool = False
    require_sim_dry_run: bool = True
    require_robustness_sweep: bool = True
    safety_token_ttl_sec: int = 7200
    safety_manifest_path: str = "safety_limits.yaml"


class ProjectConfig(BaseModel):
    project_name: str = "my-research-project"
    domains: list[DomainType] = Field(
        default_factory=lambda: [DomainType.DL_TRAINING, DomainType.COMPUTER_VISION]
    )
    autonomy_mode: AutonomyMode = AutonomyMode.HYBRID
    hitl_gates: list[str] = Field(default_factory=lambda: ["ideation", "pivot"])
    metrics: MetricsConfig = Field(default_factory=MetricsConfig)
    budgets: BudgetsConfig = Field(default_factory=BudgetsConfig)
    compute: ComputeConfig = Field(default_factory=ComputeConfig)
    reviewer: ReviewerConfig = Field(default_factory=ReviewerConfig)
    safety: SafetyConfig = Field(default_factory=SafetyConfig)

    @model_validator(mode="before")
    @classmethod
    def _coerce_legacy_domain(cls, data: Any) -> Any:
        if isinstance(data, dict) and "domains" not in data and "domain" in data:
            legacy = data.pop("domain")
            if isinstance(legacy, list):
                data["domains"] = legacy
            elif isinstance(legacy, str):
                data["domains"] = [legacy]
        return data

    @property
    def domain(self) -> DomainType:
        return self.domains[0] if self.domains else DomainType.DL_TRAINING

    def expanded_domains(self) -> list[DomainType]:
        out: list[DomainType] = []
        for d in self.domains:
            if d == DomainType.ML_VISION:
                for sub in (DomainType.DL_TRAINING, DomainType.COMPUTER_VISION):
                    if sub not in out:
                        out.append(sub)
            elif d not in out:
                out.append(d)
        return out


class BottleneckStatus(StrEnum):
    ACTIVE = "active"
    MITIGATED = "mitigated"
    FALSIFIED = "falsified"
    DEFERRED = "deferred"


class Bottleneck(BaseModel):
    id: str
    description: str
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    status: BottleneckStatus = BottleneckStatus.ACTIVE
    evidence_refs: list[str] = Field(default_factory=list)
    tried_hypotheses: list[str] = Field(default_factory=list)


class BeliefUpdate(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    bottleneck_id: str
    previous_confidence: float
    new_confidence: float
    reason: str
    source_run_id: str | None = None


class ProblemState(BaseModel):
    goal: str = ""
    target_metric: str = "primary_metric"
    constraints: dict[str, Any] = Field(default_factory=dict)
    bottlenecks: list[Bottleneck] = Field(default_factory=list)
    belief_log: list[BeliefUpdate] = Field(default_factory=list)


class HypothesisStatus(StrEnum):
    PROPOSED = "proposed"
    GATED_OUT = "gated_out"
    PROBING = "probing"
    RUNNING = "running"
    REFINING = "refining"
    SIM_VALIDATED = "sim_validated"
    AWAITING_HARDWARE = "awaiting_hardware"
    VALIDATED = "validated"
    FALSIFIED = "falsified"
    PIVOTED = "pivoted"
    DROPPED = "dropped"
    ESCALATED = "escalated"


class DecisionAction(StrEnum):
    PROCEED = "PROCEED"
    REFINE = "REFINE"
    VERIFY = "VERIFY"
    PIVOT = "PIVOT"
    ESCALATE_HUMAN = "ESCALATE_HUMAN"


class DecisionRecord(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    action: DecisionAction
    reason: str
    run_id: str | None = None
    stale_count: int = 0
    requires_hitl_approval: bool = False
    advisor_brief_path: str | None = None
    hardware_packet_path: str | None = None


class HypothesisNode(BaseModel):
    id: str
    parent_id: str | None = None
    target_bottleneck_id: str | None = None
    title: str
    direction_signature: str
    rationale: str = ""
    falsification_criterion: str = ""
    predicted_gain: float = 0.05
    estimated_gpu_hours: float = 1.0
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    tier_completed: int = -1
    git_branch: str | None = None
    git_commit: str | None = None
    metrics: dict[str, float] = Field(default_factory=dict)
    slices: dict[str, dict[str, float]] = Field(default_factory=dict)
    pareto_frontier: bool = False
    utility_score: float = 0.0
    gate_passed_tiers: list[int] = Field(default_factory=list)
    hardware: bool = False
    sim_dry_run_id: str | None = None
    latest_run_id: str | None = None
    decision_history: list[DecisionRecord] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ResearchTree(BaseModel):
    nodes: dict[str, HypothesisNode] = Field(default_factory=dict)
    active_hypothesis_id: str | None = None
    baseline_hypothesis_id: str | None = None


class IdeaRubricScores(BaseModel):
    novelty: float = Field(ge=0.0, le=10.0)
    bottleneck_alignment: float = Field(ge=0.0, le=10.0)
    mechanism_soundness: float = Field(ge=0.0, le=10.0)
    probe_falsifiability: float = Field(ge=0.0, le=10.0)
    compute_feasibility: float = Field(ge=0.0, le=10.0)


class PairwiseMatch(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    winner_id: str
    loser_id: str
    rationale: str = ""
    judge_id: str = "cross-model"


class IdeaCandidate(BaseModel):
    id: str
    title: str
    direction_signature: str
    target_bottleneck_id: str | None = None
    mechanism_hypothesis: str = ""
    falsification_criterion: str = ""
    robotics_frame: dict[str, str] = Field(default_factory=dict)
    closest_prior_work: list[str] = Field(default_factory=list)
    novelty_delta: str = ""
    kill_argument_summary: str = ""
    rubric: IdeaRubricScores | None = None
    elo_rating: float = 1500.0
    composite_score: float = 0.0
    estimated_gpu_hours: float = 1.0
    predicted_gain: float = 0.05
    hardware: bool = False
    status: Literal["candidate", "piloting", "promoted", "eliminated"] = "candidate"
    promoted_hypothesis_id: str | None = None
    elimination_reason: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class IdeaPool(BaseModel):
    ideas: dict[str, IdeaCandidate] = Field(default_factory=dict)
    matches: list[PairwiseMatch] = Field(default_factory=list)


class PivotSignal(StrEnum):
    NONE = "none"
    STRUCTURAL = "structural"
    HUMAN = "human"


OutcomeType = Literal["scientific", "infra_error", "invalid_harness", "verify"]


class LedgerEntry(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    run_id: str
    hypothesis_id: str
    tier: int = 0
    phase: str = "experiment"
    direction: str = ""
    outcome_type: OutcomeType = "scientific"
    new_findings_count: int = 0
    stale_count: int = 0
    consecutive_infra_errors: int = 0
    pivot_signal: PivotSignal = PivotSignal.NONE
    gpu_seconds: float = 0.0
    artifact_dir: str = ""
    notes: str = ""


class FailureCategory(StrEnum):
    IMPLEMENTATION_BUG = "implementation_bug"
    HARNESS_BUG = "harness_bug"
    INFRA_ERROR = "infra_error"
    OPTIMIZATION_MISMATCH = "optimization_mismatch"
    SCIENTIFIC_FALSIFICATION = "scientific_falsification"


class LessonEntry(BaseModel):
    id: str
    timestamp: datetime = Field(default_factory=utc_now)
    hypothesis_id: str
    bottleneck_id: str | None = None
    direction_signature: str
    summary: str
    failure_mode: str = "no_improvement"
    failure_category: FailureCategory = FailureCategory.SCIENTIFIC_FALSIFICATION
    half_life_days: float = 30.0


class MetricsPayload(BaseModel):
    run_id: str
    hypothesis_id: str
    tier: int = 0
    scalars: dict[str, float] = Field(default_factory=dict)
    slices: dict[str, dict[str, float]] = Field(default_factory=dict)
    series: dict[str, list[float]] = Field(default_factory=dict)
    seeds: list[int] = Field(default_factory=list)
    domain_stats: dict[str, Any] = Field(default_factory=dict)
    interface_contract: dict[str, Any] = Field(default_factory=dict)
    visual_artifacts: list[str] = Field(default_factory=list)
    git_sha: str | None = None
    duration_sec: float | None = None
    peak_vram_mb: float | None = None
    live_step: int | None = None
    total_steps: int | None = None
    split_manifest: dict[str, list[str]] | None = None


class SentinelSeverity(StrEnum):
    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"
    INVALID_HARNESS = "INVALID_HARNESS"
    INFRA_ERROR = "INFRA_ERROR"
    BLOCKED_SAFETY = "BLOCKED_SAFETY"


class SentinelStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    INVALID_HARNESS = "INVALID_HARNESS"
    INFRA_ERROR = "INFRA_ERROR"
    BLOCKED_SAFETY = "BLOCKED_SAFETY"


class SentinelFinding(BaseModel):
    code: str
    severity: SentinelSeverity
    domain: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class SentinelReport(BaseModel):
    run_id: str
    hypothesis_id: str
    tier: int
    status: SentinelStatus
    findings: list[SentinelFinding] = Field(default_factory=list)
    computed_stats: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)


class ReviewVerdict(StrEnum):
    READY = "ready"
    REFINE = "refine"
    PIVOT = "pivot"
    REJECT = "reject"


class ReviewResult(BaseModel):
    hypothesis_id: str
    score: float = Field(ge=0.0, le=10.0)
    verdict: ReviewVerdict
    weaknesses: list[str] = Field(default_factory=list)
    required_probes: list[str] = Field(default_factory=list)
    claim_violations: list[str] = Field(default_factory=list)
    reviewer_id: str = "external-reviewer"
    timestamp: datetime = Field(default_factory=utc_now)


class SafetyApprovalToken(BaseModel):
    token_id: str
    hypothesis_id: str
    run_id: str
    approved_by: str
    issued_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    sim_dry_run_id: str
    safety_manifest_sha256: str
    estop_confirmed: bool = True
    skip_robustness_reason: str = ""
    notes: str = ""


class GateResult(BaseModel):
    hypothesis_id: str
    tier: int
    approved: bool
    utility_score: float = 0.0
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    remaining_gpu_hours: float = 0.0


class NextActionResult(BaseModel):
    action: str
    hypothesis_id: str | None = None
    run_id: str | None = None
    reason: str
    details: dict[str, Any] = Field(default_factory=dict)
