"""Upgrade a populated previous schema without touching application databases."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys


def test_versions_upgrade_existing_and_empty_sqlite(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    database = tmp_path / "existing.db"
    env = dict(os.environ, DATABASE_URL="sqlite:///" + database.as_posix(),
               JWT_SECRET="synthetic-migration", SENTRY_DSN="")

    def upgrade(target):
        subprocess.run([sys.executable, "-X", "utf8", "-m", "alembic", "upgrade", target],
                       cwd=backend, env=env, check=True, capture_output=True)

    upgrade("b7e9a1c2d3f4")
    with closing(sqlite3.connect(database)) as db:
        db.execute("INSERT INTO users (id,username,hashed_password,memory) VALUES ('u','synthetic','unused','original-profile')")
        db.execute("INSERT INTO records (id,user_id,content) VALUES ('r','u','original-record')")
        db.execute("INSERT INTO think_guidances (id,user_id,record_id,questions) VALUES ('g','u','r','[]')")
        db.commit()
    upgrade("head")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT content,revision,guidance_generation,echo_generation FROM records").fetchone() == ("original-record", 0, 0, 0)
        assert db.execute("SELECT memory,data_revision FROM users").fetchone() == ("original-profile", 0)
        assert db.execute("SELECT revision FROM think_guidances").fetchone() == (0,)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    database = tmp_path / "empty.db"
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    upgrade("head")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("d4e5f6a7b8c9",)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
