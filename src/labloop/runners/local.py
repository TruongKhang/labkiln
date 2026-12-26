"""Local GPU/CPU subprocess runner with --detach, process-group kill, and VRAM polling."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

from labloop.models import ProjectConfig, utc_now
from labloop.runners.base import (
    JobRecord,
    JobState,
    RunSpec,
    save_job_record,
    tier_timeout_sec,
)
from labloop.state import WorkspacePaths


def query_nvidia_smi_vram_mb() -> float | None:
    if not shutil.which("nvidia-smi"):
        return None
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return None
        vals = [float(line.strip()) for line in proc.stdout.splitlines() if line.strip()]
        return max(vals) if vals else None
    except Exception:
        return None


def _kill_process_tree(pid: int) -> None:
    if pid <= 0:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            capture_output=True,
            text=True,
        )
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
            time.sleep(0.5)
            os.killpg(os.getpgid(pid), signal.SIGKILL)
        except ProcessLookupError:
            pass


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True,
            text=True,
        )
        return str(pid) in proc.stdout
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def run_local(
    paths: WorkspacePaths,
    config: ProjectConfig,
    spec: RunSpec,
    *,
    detach: bool = False,
) -> JobRecord:
    run_dir = paths.run_dir(spec.hypothesis_id, spec.run_id)
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "run.log"
    exit_file = run_dir / "exit_code.txt"

    env = os.environ.copy()
    env.update(
        {
            "LABLOOP_RUN_DIR": str(run_dir),
            "LABLOOP_RUN_ID": spec.run_id,
            "LABLOOP_HYP_ID": spec.hypothesis_id,
            "LABLOOP_TIER": str(spec.tier),
        }
    )
    env.update(spec.extra_env)

    timeout_sec = spec.timeout_sec or tier_timeout_sec(config, spec.tier)
    started = time.monotonic()

    kwargs: dict = {
        "cwd": str(paths.root),
        "env": env,
        "shell": True,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    with log_path.open("w", encoding="utf-8") as log_handle:
        proc = subprocess.Popen(
            spec.cmd,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            **kwargs,
        )

    job = JobRecord(
        run_id=spec.run_id,
        hypothesis_id=spec.hypothesis_id,
        tier=spec.tier,
        cmd=spec.cmd,
        target_name=spec.target_name,
        target_type="local",
        run_dir=str(run_dir),
        pid=proc.pid,
        pgid=proc.pid,
        status=JobState.RUNNING,
    )
    save_job_record(paths, job)

    if detach:
        return job

    peak_vram: float | None = None
    try:
        while proc.poll() is None:
            elapsed = time.monotonic() - started
            vram = query_nvidia_smi_vram_mb()
            if vram is not None:
                peak_vram = max(peak_vram or 0.0, vram)
            if elapsed > timeout_sec:
                _kill_process_tree(proc.pid)
                job.status = JobState.TIMED_OUT
                job.error_message = f"Exceeded tier timeout ({timeout_sec}s)."
                job.exit_code = -1
                break
            time.sleep(0.25)
        else:
            job.exit_code = proc.returncode
            job.status = JobState.COMPLETED if proc.returncode == 0 else JobState.FAILED
    except KeyboardInterrupt:
        _kill_process_tree(proc.pid)
        job.status = JobState.ABORTED
        job.exit_code = -2
        job.error_message = "Interrupted by user."

    job.duration_sec = round(time.monotonic() - started, 3)
    job.peak_vram_mb = peak_vram
    job.finished_at = utc_now()
    if job.exit_code is not None:
        exit_file.write_text(f"{job.exit_code}\n", encoding="utf-8")
    save_job_record(paths, job)
    return job


def abort_local(paths: WorkspacePaths, job: JobRecord) -> JobRecord:
    if job.pid:
        _kill_process_tree(job.pid)
    job.status = JobState.ABORTED
    job.exit_code = -15
    job.finished_at = utc_now()
    job.duration_sec = round((job.finished_at - job.started_at).total_seconds(), 3)
    job.error_message = "Aborted via labloop abort."
    save_job_record(paths, job)
    return job


def reconcile_local(paths: WorkspacePaths, job: JobRecord) -> JobRecord:
    if job.status != JobState.RUNNING:
        return job
    if job.pid and _is_pid_alive(job.pid):
        return job
    exit_file = Path(job.run_dir) / "exit_code.txt"
    if exit_file.exists():
        try:
            code = int(exit_file.read_text(encoding="utf-8").strip())
        except ValueError:
            code = -1
        job.exit_code = code
        job.status = JobState.COMPLETED if code == 0 else JobState.FAILED
    else:
        metrics_file = Path(job.run_dir) / "metrics.json"
        if metrics_file.exists():
            job.exit_code = 0
            job.status = JobState.COMPLETED
        else:
            job.status = JobState.FAILED
            job.error_message = (
                "Detached local process exited without exit_code.txt or metrics.json."
            )
    job.finished_at = utc_now()
    job.duration_sec = round((job.finished_at - job.started_at).total_seconds(), 3)
    save_job_record(paths, job)
    return job
