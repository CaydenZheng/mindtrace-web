"""Create a consistent SQLite snapshot, including committed WAL transactions."""
import argparse
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile


def backup_database(source: str, destination: str) -> None:
    source_path = Path(source).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="mindtrace-backup-") as temporary:
        snapshot = Path(temporary) / "snapshot.db"
        with closing(sqlite3.connect(source_path.as_uri() + "?mode=ro", uri=True)) as src:
            with closing(sqlite3.connect(snapshot)) as dst:
                src.backup(dst)
                if dst.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("SQLite backup integrity check failed")
        with snapshot.open("rb") as data:
            if destination == "-":
                shutil.copyfileobj(data, sys.stdout.buffer)
            else:
                # Exclusive creation prevents accidentally overwriting live data.
                with open(destination, "xb") as output:
                    shutil.copyfileobj(data, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("destination", help="New snapshot path, or - for stdout")
    args = parser.parse_args()
    backup_database(args.source, args.destination)
