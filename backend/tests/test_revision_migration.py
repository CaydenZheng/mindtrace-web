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
        db.execute("INSERT INTO echos (id,user_id,record_id,related_record_ids,echo_content) VALUES ('e','u','r','[\"history\"]','original-echo')")
        db.commit()
    upgrade("d4e5f6a7b8c9")
    upgrade("head")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT content,revision,guidance_generation,echo_generation FROM records").fetchone() == ("original-record", 0, 0, 0)
        assert db.execute("SELECT memory,data_revision FROM users").fetchone() == ("original-profile", 0)
        assert db.execute("SELECT revision FROM think_guidances").fetchone() == (0,)
        assert db.execute("SELECT echo_content,related_record_ids,input_record_ids FROM echos").fetchone() == ("original-echo", '["history"]', None)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    database = tmp_path / "empty.db"
    env["DATABASE_URL"] = "sqlite:///" + database.as_posix()
    upgrade("head")
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("b9e1a2d3f406",)
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert {"evaluation_assets", "evaluation_runs", "evaluation_tasks", "evaluation_attempts",
                "evaluation_regressions", "evaluation_reviews"} <= tables
        assert "input_record_ids" in {row[1] for row in db.execute("PRAGMA table_info(echos)")}
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_feedback_migration_round_trip_preserves_existing_guidance(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    database = tmp_path / "feedback-migration.db"
    env = dict(os.environ, DATABASE_URL="sqlite:///" + database.as_posix(),
               JWT_SECRET="synthetic-migration", AI_API_KEY="", SENTRY_DSN="")

    def migrate(action, target):
        subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "alembic", action, target],
                       cwd=backend, env=env, check=True, capture_output=True)

    migrate("upgrade", "e5f6a7b8c9d0")
    with closing(sqlite3.connect(database)) as db:
        db.execute("INSERT INTO think_guidances (id,user_id,record_id,questions) VALUES ('g','u','r','[]')")
        db.commit()
    for action, target in [("upgrade", "head"), ("downgrade", "e5f6a7b8c9d0"), ("upgrade", "head")]:
        migrate(action, target)
        with closing(sqlite3.connect(database)) as db:
            assert db.execute("SELECT questions FROM think_guidances WHERE id='g'").fetchone() == ("[]",)
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert ("guidance_feedback_events" in tables) == (action == "upgrade")
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_generation_snapshot_migration_roundtrip(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    database = tmp_path / 'snapshot.db'
    env = dict(os.environ, DATABASE_URL='sqlite:///' + database.as_posix(),
               JWT_SECRET='synthetic-migration', AI_API_KEY='', SENTRY_DSN='')
    def migrate(action, target):
        subprocess.run([sys.executable, '-B', '-X', 'utf8', '-m', 'alembic', action, target],
                       cwd=backend, env=env, check=True, capture_output=True)
    migrate('upgrade', 'f6a7b8c9d0e1')
    with closing(sqlite3.connect(database)) as db:
        db.execute("INSERT INTO think_guidances (id,user_id,record_id,questions) VALUES ('g','u','r','[]')")
        db.commit()
    migrate('upgrade', 'head')
    with closing(sqlite3.connect(database)) as db:
        assert db.execute('SELECT generation_snapshot FROM think_guidances').fetchone() == (None,)
        db.execute("UPDATE think_guidances SET generation_snapshot='{}'")
        db.commit()
    migrate('downgrade', 'f6a7b8c9d0e1')
    with closing(sqlite3.connect(database)) as db:
        assert 'generation_snapshot' not in {r[1] for r in db.execute('PRAGMA table_info(think_guidances)')}
        assert db.execute('SELECT questions FROM think_guidances').fetchone() == ('[]',)
    migrate('upgrade', 'head')
