"""Deployment and backup regressions."""
import sqlite3
from contextlib import closing
from unittest.mock import Mock
import pytest
from sqlite_backup import backup_database


def test_health_reports_db_failure(client, monkeypatch):
    engine = Mock()
    engine.connect.side_effect = RuntimeError("unavailable")
    monkeypatch.setattr("main.engine", engine)
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json()["database"] == "error"



def test_sqlite_backup_captures_committed_wal_and_refuses_overwrite(tmp_path):
    source, destination = tmp_path / "live.db", tmp_path / "backup.db"
    with closing(sqlite3.connect(source)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE records (content TEXT)")
        writer.execute("INSERT INTO records VALUES ('committed')")
        writer.commit()
        writer.execute("INSERT INTO records VALUES ('uncommitted')")
        backup_database(str(source), str(destination))
        with closing(sqlite3.connect(destination)) as snapshot:
            assert snapshot.execute("SELECT content FROM records").fetchall() == [("committed",)]
            assert snapshot.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        with pytest.raises(FileExistsError):
            backup_database(str(source), str(destination))
