"""Database access for PartGraph.

Every part of the app gets its database connection from here, so switching
from SQLite to Postgres later only means changing this module (see docs/decisions.md, D2).
"""

import os
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def get_db_path(dataset: str = "fixture") -> Path:
    """One database file per dataset (data/fixture.db, data/dev.db, ...), so sets never mix.

    PARTGRAPH_DB overrides the location.
    """
    return Path(os.environ.get("PARTGRAPH_DB", f"data/{dataset}.db"))


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a connection with foreign keys enforced and rows readable by column name."""
    path = Path(db_path) if db_path else get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    # SQLite does not enforce foreign keys unless asked, on every connection.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create all tables. Safe to run more than once."""
    conn.executescript(SCHEMA_PATH.read_text())
    conn.commit()


if __name__ == "__main__":
    with connect() as connection:
        init_db(connection)
        tables = [
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
    print(f"Database ready at {get_db_path()}")
    print("Tables:", ", ".join(tables))
