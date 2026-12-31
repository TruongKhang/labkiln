"""Tests for Local runner (--wait/--detach/abort) and SSH runner command builders / tar fallback."""

from __future__ import annotations

import io
import sys
import tarfile
from pathlib import Path

from labkiln.models import ComputeTarget
from labkiln.runners.base import JobState, RunSpec
from labkiln.runners.local import abort_local, run_local
from labkiln.runners.ssh import (
    build_rsync_command,
    build_tar_bytes,
    build_tar_ssh_command,
    choose_sync_mode,
)
from labkiln.state import init_workspace, load_config, load_live_metrics, load_metrics


def test_local_runner_emits_live_and_final_metrics(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    cfg = load_config(paths)
    script = tmp_path / "dummy_train.py"
    script.write_text(
        "import json, os\n"
        "from pathlib import Path\n"
        "rd = Path(os.environ['LABKILN_RUN_DIR'])\n"
        "(rd / 'live_metrics.jsonl').write_text("
        "json.dumps({'step': 1, 'train_loss': 0.5}) + '\\n')\n"
        "(rd / 'metrics.json').write_text(json.dumps({\n"
        "  'run_id': os.environ['LABKILN_RUN_ID'],\n"
        "  'hypothesis_id': os.environ['LABKILN_HYP_ID'],\n"
        "  'tier': int(os.environ['LABKILN_TIER']),\n"
        "  'scalars': {'primary_metric': 0.77}\n"
        "}))\n",
        encoding="utf-8",
    )
    spec = RunSpec(
        run_id="r_local",
        hypothesis_id="H001",
        tier=0,
        cmd=f'"{sys.executable}" "{script}"',
    )
    job = run_local(paths, cfg, spec, detach=False)
    assert job.status == JobState.COMPLETED
    rdir = Path(job.run_dir)
    assert load_live_metrics(paths, rdir)[0]["step"] == 1
    assert load_metrics(rdir).scalars["primary_metric"] == 0.77


def test_local_runner_detach_and_abort(tmp_path: Path) -> None:
    paths = init_workspace(tmp_path)
    cfg = load_config(paths)
    spec = RunSpec(
        run_id="r_bg",
        hypothesis_id="H001",
        tier=1,
        cmd=f'"{sys.executable}" -c "import time; time.sleep(30)"',
    )
    job = run_local(paths, cfg, spec, detach=True)
    assert job.status == JobState.RUNNING
    assert job.pid is not None
    aborted = abort_local(paths, job)
    assert aborted.status == JobState.ABORTED


def test_ssh_sync_builders_and_tar_exclude(tmp_path: Path) -> None:
    (tmp_path / "train.py").write_text("print('ok')\n", encoding="utf-8")
    (tmp_path / "big.pt").write_bytes(b"weights")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "a.pyc").write_bytes(b"pyc")

    target = ComputeTarget(
        type="ssh",
        host="gpu.example.com",
        user="alice",
        port=2222,
        remote_dir="~/runs/proj",
        sync_mode="tar_ssh",
    )
    assert choose_sync_mode(target) == "tar_ssh"
    tar_cmd = build_tar_ssh_command(target, "~/runs/proj/runs/r1/work")
    assert "alice@gpu.example.com" in tar_cmd
    assert "2222" in tar_cmd

    rsync_cmd = build_rsync_command(tmp_path, target, "~/runs/proj/runs/r1/work")
    assert rsync_cmd[0] == "rsync"
    assert "--exclude" in rsync_cmd

    tar_bytes = build_tar_bytes(tmp_path, target.exclude_globs)
    with tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:gz") as tf:
        names = tf.getnames()
    assert "train.py" in names
    assert "big.pt" not in names
    assert not any("__pycache__" in n for n in names)
