"""The migration that adds recipe subtitles to the search index, in both directions."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WITHOUT_SUBTITLES = "a7c3e9f1b2d4"
WITH_SUBTITLES = "b8d4f0a2c3e5"
BOOK_ID = "b" * 32
RECIPE_ID = "a" * 32


def _alembic(database_path: Path, *command: str) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *command],
        cwd=BACKEND_ROOT,
        env={**os.environ, "COOKMARKS_DB_PATH": str(database_path)},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def _matches(connection: sqlite3.Connection, term: str) -> int:
    return connection.execute(
        "SELECT count(*) FROM recipe_search WHERE recipe_search MATCH ?", (term,)
    ).fetchone()[0]


def test_migration_rebuilds_the_index_with_and_without_subtitles(tmp_path: Path) -> None:
    database_path = tmp_path / "search.sqlite3"
    _alembic(database_path, "upgrade", WITH_SUBTITLES)
    connection = sqlite3.connect(database_path, isolation_level=None)
    connection.execute(
        """INSERT INTO books (id, calibre_id, title, author, title_folded, author_folded,
                              description, path, created_at, updated_at)
           VALUES (?, 1, 'Levant', 'Rawia Bishara', 'levant', 'rawia bishara', '', 'p',
                   '2026-01-01', '2026-01-01')""",
        (BOOK_ID,),
    )
    connection.execute(
        """INSERT INTO recipes (id, book_id, "order", name, name_folded, summary,
                                instructions, created_at, updated_at)
           VALUES (?, ?, 0, 'Burghul', 'burghul', 'Tomato pilaf', '[]',
                   '2026-01-01', '2026-01-01')""",
        (RECIPE_ID, BOOK_ID),
    )
    assert _matches(connection, "pilaf") == 1
    connection.close()

    _alembic(database_path, "downgrade", WITHOUT_SUBTITLES)
    connection = sqlite3.connect(database_path, isolation_level=None)
    definitions = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'recipe_search_%'"
    ).fetchall()
    assert len(definitions) == 11
    assert not [sql for (sql,) in definitions if "summary" in sql or "alternate_name" in sql]
    assert (_matches(connection, "pilaf"), _matches(connection, "levant")) == (0, 1)
    connection.execute("UPDATE recipes SET name = 'Bulgur', name_folded = 'bulgur'")
    assert (_matches(connection, "burghul"), _matches(connection, "bulgur")) == (0, 1)
    connection.close()

    _alembic(database_path, "upgrade", WITH_SUBTITLES)
    connection = sqlite3.connect(database_path, isolation_level=None)
    assert _matches(connection, "pilaf") == 1
    connection.execute("UPDATE recipes SET summary = 'Tomato stew'")
    assert (_matches(connection, "pilaf"), _matches(connection, "stew")) == (0, 1)
    connection.close()
