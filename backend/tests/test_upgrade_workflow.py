"""Verify upgrade ordering with fake commands; no Docker or real databases."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.parametrize("failure", ["", "backup", "pull", "dirty"])
def test_upgrade_requires_snapshot_before_code_and_build(tmp_path, failure):
    shell = shutil.which("bash") or "C:/Program Files/Git/bin/bash.exe"
    if not Path(shell).exists():
        pytest.skip("Git Bash or bash required")
    shutil.copy(Path(__file__).resolve().parents[2] / "upgrade.sh", tmp_path)
    binaries = tmp_path / "bin"
    binaries.mkdir()
    scripts = {
        "git": '''echo "git $*" >> "$TRACE"
case "$1" in
 diff) [ "$FAILURE" != dirty ] ;;
 rev-parse) echo synthetic-commit ;;
 pull) [ "$FAILURE" != pull ] ;;
esac
''',
        "docker": 'echo "docker $*" >> "$TRACE"\n',
        "curl": 'exit 0\n',
    }
    for name, body in scripts.items():
        path = binaries / name
        path.write_text("#!/usr/bin/env sh\n" + body, encoding="utf-8", newline="\n")
        path.chmod(0o755)
    (tmp_path / "backup.sh").write_text('echo "backup $*" >> "$TRACE"\n[ "$FAILURE" != backup ]\n', encoding="utf-8", newline="\n")
    trace = tmp_path / "trace.txt"
    env = dict(os.environ, PATH=str(binaries) + os.pathsep + os.environ["PATH"], TRACE=trace.as_posix(), FAILURE=failure)
    result = subprocess.run([shell, "-c", 'export PATH="$(pwd)/bin:$PATH"; exec sh ./upgrade.sh'], cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert trace.exists(), result.stdout + result.stderr
    log = trace.read_text(encoding="utf-8")
    if failure:
        assert result.returncode != 0
        assert "docker compose up" not in log
        if failure in ("dirty", "backup"):
            assert "git pull" not in log
    else:
        assert result.returncode == 0, result.stderr
        assert log.index("backup docker") < log.index("git pull --ff-only") < log.index("docker compose up")
        before = list((tmp_path / "backups").glob("*/revision-before.txt"))
        assert len(before) == 1
        assert before[0].read_text().strip() == "synthetic-commit"
