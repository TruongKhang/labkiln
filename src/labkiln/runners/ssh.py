"""Remote Linux GPU SSH runner with rsync / tar|ssh fallback, per-run isolation & PGID abort."""

from __future__ import annotations

import fnmatch
import io
import shlex
import shutil
import subprocess
import tarfile
from pathlib import Path

from labkiln.models import ComputeTarget, ProjectConfig, utc_now
from labkiln.runners.base import JobRecord, JobState, RunSpec, save_job_record
from labkiln.state import WorkspacePaths


def choose_sync_mode(target: ComputeTarget) -> str:
    if target.sync_mode == "rsync":
        return "rsync"
    if target.sync_mode == "tar_ssh":
        return "tar_ssh"
    return "rsync" if shutil.which("rsync") else "tar_ssh"


def _ssh_dest(target: ComputeTarget) -> str:
    if not target.host:
        raise ValueError("SSH compute target requires `host`.")
    return f"{target.user}@{target.host}" if target.user else target.host


def _is_excluded(rel_posix: str, exclude_globs: list[str]) -> bool:
    parts = rel_posix.split("/")
    for pattern in exclude_globs:
        pat = pattern.rstrip("/")
        if fnmatch.fnmatch(rel_posix, pat) or fnmatch.fnmatch(parts[-1], pat):
            return True
        if any(fnmatch.fnmatch(p, pat) for p in parts):
            return True
        if rel_posix.startswith(pat + "/"):
            return True
    return False


def build_rsync_command(
    local_root: Path,
    target: ComputeTarget,
    remote_work_dir: str,
) -> list[str]:
    dest = _ssh_dest(target)
    cmd = ["rsync", "-az", "-e", f"ssh -p {target.port}"]
    for pat in target.exclude_globs:
        cmd.extend(["--exclude", pat])
    src = str(local_root.resolve()).rstrip("/\\") + "/"
    cmd.extend([src, f"{dest}:{remote_work_dir}/"])
    return cmd


def build_tar_ssh_command(target: ComputeTarget, remote_work_dir: str) -> list[str]:
    dest = _ssh_dest(target)
    q_dir = shlex.quote(remote_work_dir)
    return [
        "ssh",
        "-p",
        str(target.port),
        dest,
        f"mkdir -p {q_dir} && tar xzf - -C {q_dir}",
    ]


def build_tar_bytes(local_root: Path, exclude_globs: list[str]) -> bytes:
    buf = io.BytesIO()
    root_resolved = local_root.resolve()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for path in sorted(root_resolved.rglob("*")):
            rel = path.relative_to(root_resolved).as_posix()
            if _is_excluded(rel, exclude_globs):
                continue
            if path.is_file():
                tf.add(path, arcname=rel)
    return buf.getvalue()


def sync_workspace_ssh(
    local_root: Path,
    target: ComputeTarget,
    remote_work_dir: str,
) -> str:
    mode = choose_sync_mode(target)
    if mode == "rsync":
        dest = _ssh_dest(target)
        mkdir_proc = subprocess.run(
            ["ssh", "-p", str(target.port), dest, f"mkdir -p {shlex.quote(remote_work_dir)}"],
            capture_output=True,
            text=True,
        )
        if mkdir_proc.returncode != 0:
            raise RuntimeError(f"Remote mkdir failed: {mkdir_proc.stderr.strip()}")
        cmd = build_rsync_command(local_root, target, remote_work_dir)
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"rsync failed: {proc.stderr.strip()}")
        return "rsync"

    tar_data = build_tar_bytes(local_root, target.exclude_globs)
    cmd = build_tar_ssh_command(target, remote_work_dir)
    proc = subprocess.run(cmd, input=tar_data, capture_output=True)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"tar|ssh sync failed: {err}")
    return "tar_ssh"


def run_ssh(
    paths: WorkspacePaths,
    config: ProjectConfig,
    spec: RunSpec,
    target: ComputeTarget,
) -> JobRecord:
    del config
    if not target.remote_dir:
        raise ValueError("SSH compute target requires `remote_dir`.")

    dest = _ssh_dest(target)
    remote_run_root = f"{target.remote_dir.rstrip('/')}/runs/{spec.run_id}"
    remote_work_dir = f"{remote_run_root}/work"
    sync_workspace_ssh(paths.root, target, remote_work_dir)

    local_run_dir = paths.run_dir(spec.hypothesis_id, spec.run_id)
    local_run_dir.mkdir(parents=True, exist_ok=True)

    env_exports = " ".join(
        [
            f"LABKILN_RUN_DIR={shlex.quote(remote_run_root)}",
            f"LABKILN_RUN_ID={shlex.quote(spec.run_id)}",
            f"LABKILN_HYP_ID={shlex.quote(spec.hypothesis_id)}",
            f"LABKILN_TIER={shlex.quote(str(spec.tier))}",
            *[f"{k}={shlex.quote(v)}" for k, v in spec.extra_env.items()],
        ]
    )
    inner = (
        f"cd {shlex.quote(remote_work_dir)} && "
        f"mkdir -p {shlex.quote(remote_run_root)} && "
        f"export {env_exports} && "
        f"({spec.cmd}); rc=$?; echo $rc > {shlex.quote(remote_run_root)}/exit_code.txt; exit $rc"
    )
    launch = (
        f"setsid nohup bash -c {shlex.quote(inner)} "
        f"> {shlex.quote(remote_run_root)}/run.log 2>&1 < /dev/null & "
        f"pid=$!; echo $pid > {shlex.quote(remote_run_root)}/run.pgid; echo $pid"
    )
    proc = subprocess.run(
        ["ssh", "-p", str(target.port), dest, launch],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"SSH launch failed: {proc.stderr.strip()}")

    pid_str = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    pgid = int(pid_str) if pid_str.isdigit() else None

    job = JobRecord(
        run_id=spec.run_id,
        hypothesis_id=spec.hypothesis_id,
        tier=spec.tier,
        cmd=spec.cmd,
        target_name=spec.target_name,
        target_type="ssh",
        run_dir=str(local_run_dir),
        remote_work_dir=remote_run_root,
        pid=pgid,
        pgid=pgid,
        status=JobState.RUNNING,
    )
    save_job_record(paths, job)
    return job


def poll_ssh_status(paths: WorkspacePaths, job: JobRecord, target: ComputeTarget) -> JobRecord:
    if job.status != JobState.RUNNING or not job.remote_work_dir:
        return job
    dest = _ssh_dest(target)
    rdir = shlex.quote(job.remote_work_dir)
    check = (
        f"if [ -f {rdir}/exit_code.txt ]; then "
        f"echo DONE:$(cat {rdir}/exit_code.txt); "
        f"elif [ -f {rdir}/run.pgid ] && kill -0 $(cat {rdir}/run.pgid) 2>/dev/null; then "
        f"echo RUNNING; else echo DEAD; fi"
    )
    proc = subprocess.run(
        ["ssh", "-p", str(target.port), dest, check],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return job
    line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    if line.startswith("DONE:"):
        try:
            code = int(line.split(":", 1)[1].strip())
        except ValueError:
            code = -1
        job.exit_code = code
        job.status = JobState.COMPLETED if code == 0 else JobState.FAILED
        job.finished_at = utc_now()
        job.duration_sec = round((job.finished_at - job.started_at).total_seconds(), 3)
        save_job_record(paths, job)
    elif line == "DEAD":
        job.status = JobState.FAILED
        job.error_message = "Remote PGID disappeared without writing exit_code.txt."
        job.finished_at = utc_now()
        job.duration_sec = round((job.finished_at - job.started_at).total_seconds(), 3)
        save_job_record(paths, job)
    return job


def tail_ssh_logs(job: JobRecord, target: ComputeTarget, *, tail: int = 50) -> str:
    if not job.remote_work_dir:
        return ""
    dest = _ssh_dest(target)
    cmd = f"tail -n {int(tail)} {shlex.quote(job.remote_work_dir)}/run.log"
    proc = subprocess.run(
        ["ssh", "-p", str(target.port), dest, cmd],
        capture_output=True,
        text=True,
    )
    return proc.stdout if proc.returncode == 0 else proc.stderr


def abort_ssh(paths: WorkspacePaths, job: JobRecord, target: ComputeTarget) -> JobRecord:
    if job.remote_work_dir:
        dest = _ssh_dest(target)
        rdir = shlex.quote(job.remote_work_dir)
        cmd = (
            f"if [ -f {rdir}/run.pgid ]; then "
            f"pg=$(cat {rdir}/run.pgid); "
            f"kill -TERM -$pg 2>/dev/null || kill -TERM $pg 2>/dev/null || true; "
            f"sleep 1; kill -KILL -$pg 2>/dev/null || kill -KILL $pg 2>/dev/null || true; "
            f"echo -15 > {rdir}/exit_code.txt; fi"
        )
        subprocess.run(["ssh", "-p", str(target.port), dest, cmd], capture_output=True, text=True)
    job.status = JobState.ABORTED
    job.exit_code = -15
    job.finished_at = utc_now()
    job.duration_sec = round((job.finished_at - job.started_at).total_seconds(), 3)
    job.error_message = "Aborted via labkiln abort (remote PGID)."
    save_job_record(paths, job)
    return job


def pull_ssh_artifacts(paths: WorkspacePaths, job: JobRecord, target: ComputeTarget) -> list[Path]:
    """Pull metrics.json, live_metrics.jsonl, run.log, and bounded visual diagnostics."""
    if not job.remote_work_dir:
        return []
    dest = _ssh_dest(target)
    local_dir = Path(job.run_dir)
    local_dir.mkdir(parents=True, exist_ok=True)
    rdir = shlex.quote(job.remote_work_dir)
    max_bytes = target.pull_max_mb * 1024 * 1024

    pack_cmd = (
        f"cd {rdir} && "
        f"find . -maxdepth 3 -type f \\( -name 'metrics.json' -o -name 'live_metrics.jsonl' "
        f"-o -name 'run.log' -o -name 'exit_code.txt' -o -name '*.png' -o -name '*.jpg' "
        f"-o -name '*.gif' -o -name '*.mp4' \\) -size -{max_bytes}c | tar czf - -T -"
    )
    proc = subprocess.run(
        ["ssh", "-p", str(target.port), dest, pack_cmd],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        return []

    extracted: list[Path] = []
    with tarfile.open(fileobj=io.BytesIO(proc.stdout), mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            safe_name = Path(member.name.lstrip("./"))
            if ".." in safe_name.parts:
                continue
            out_path = local_dir / safe_name
            out_path.parent.mkdir(parents=True, exist_ok=True)
            data = tf.extractfile(member)
            if data is not None:
                out_path.write_bytes(data.read())
                extracted.append(out_path)
    return extracted
