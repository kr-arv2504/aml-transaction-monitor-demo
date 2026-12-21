"""SQLite schema, loading, and access to the .sql files."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = ROOT / "sql"


def sql(name):
    """Text of sql/<name>.sql."""
    return (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")


def create_schema(conn):
    conn.executescript(sql("schema"))


def load(conn, frames):
    """Recreate the schema and load the generated frames into it."""
    create_schema(conn)
    for table, df in frames.items():
        df.to_sql(table, conn, if_exists="append", index=False)
    conn.commit()
