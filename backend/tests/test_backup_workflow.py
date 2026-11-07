"""Exercise backup source selection with a fake Docker CLI, never real containers."""
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest


@pytest.fixture
def backup_workspace(tmp_path):
    root = Path(__file__).resolve().parents[2]
    shutil.copy(root / "backup.sh", tmp_path)
    (tmp_path / "backend").mkdir()
    shutil.copy(root / "backend/sqlite_backup.py", tmp_path / "backend/sqlite_backup.py")
    source = tmp_path / "backend/mindtrace.db"
    with closing(sqlite3.connect(source)) as db:
        db.execute("CREATE TABLE origin (name TEXT)")
        db.execute("INSERT INTO origin VALUES ('LOCAL_DEV_DATABASE_NOT_DOCKER')")
        db.commit()
    shell = shutil.which("bash")
    if not shell and os.name == "nt":
        candidate = Path("C:/Program Files/Git/bin/bash.exe")
        if candidate.exists():
            shell = str(candidate)
    if not shell:
        pytest.skip("Shell unavailable; run workflow tests on Linux CI or Git Bash")
    return tmp_path, source, shell


def run_backup(workspace, args, fake_docker=None):
    root, source, shell = workspace
    env = dict(os.environ, PYTHON=Path(sys.executable).as_posix())
    if fake_docker:
        binaries = root / "test-bin"
        binaries.mkdir()
        docker = binaries / "docker"
        docker.write_text("#!/usr/bin/env sh\n" + fake_docker, encoding="utf-8", newline="\n")
        docker.chmod(0o755)
        env["PATH"] = str(binaries) + os.pathsep + os.environ["PATH"]
    return subprocess.run([shell, str(root / "backup.sh"), *args], cwd=root,
                          env=env, input="", text=True, encoding="utf-8", capture_output=True, timeout=30)


@pytest.mark.parametrize("docker", [
    "exit 1\n",  # daemon / discovery failure
    "exit 0\n",  # stopped container
    'if [ "$2" = "ps" ]; then echo backend; exit 0; fi\nexit 1\n',  # execution fails
])
def test_docker_failure_never_falls_back_to_local_database(backup_workspace, docker):
    root, _, _ = backup_workspace
    result = run_backup(backup_workspace, ["docker"], docker)
    assert result.returncode != 0, result.stdout
    assert "备份完成" not in result.stdout
    assert not list((root / "backups").glob("*.db"))
    assert not list((root / "backups").glob("*.partial"))


def test_explicit_local_snapshot_can_be_restored_with_expected_origin(backup_workspace):
    root, source, _ = backup_workspace
    result = run_backup(backup_workspace, ["local", source.as_posix()])
    assert result.returncode == 0, result.stdout + result.stderr
    backups = list((root / "backups").glob("*.db"))
    assert len(backups) == 1
    restored = root / "restored.db"
    shutil.copy(backups[0], restored)
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT name FROM origin").fetchone() == ("LOCAL_DEV_DATABASE_NOT_DOCKER",)


def test_source_mode_is_required(backup_workspace):
    assert run_backup(backup_workspace, []).returncode == 2
