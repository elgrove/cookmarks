"""The migration that drops the alternate name from recipes, in both directions."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
WITH_ALTERNATE_NAME = "b8d4f0a2c3e5"
WITHOUT_ALTERNATE_NAME = "d1a6c8e4b7f2"
BOOK_ID, USER_ID, LIST_ID, KEYWORD_ID = ("b" * 32, "c" * 32, "d" * 32, "e" * 32)
STAMPS = "'2026-01-01', '2026-01-01'"
# id, name, summary, alternate name, and the summary the upgrade must leave
RECIPES = [
    ("1" * 32, "burghul", "Tomato pilaf", "Bulgur with Tomato", "Tomato pilaf"),
    ("2" * 32, "pollo", None, "Hunter's Chicken", "Hunter's Chicken"),
    ("3" * 32, "aloo", " \t\r\n", "Potato Curry", "Potato Curry"),
    ("4" * 32, "soup", None, None, None),
    ("5" * 32, "stew", None, " \t\r\n", None),
]
CHILD_TABLES = ("recipe_ingredients", "recipe_keywords", "recipe_list_items")


def _run(database_path: Path, *command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *command],
        cwd=BACKEND_ROOT,
        env={**os.environ, "COOKMARKS_DB_PATH": str(database_path)},
        capture_output=True,
        text=True,
    )


def _alembic(database_path: Path, *command: str) -> None:
    result = _run(database_path, *command)
    assert result.returncode == 0, result.stdout + result.stderr


def _connect(database_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, isolation_level=None)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _matches(connection: sqlite3.Connection, term: str) -> int:
    return connection.execute(
        "SELECT count(*) FROM recipe_search WHERE recipe_search MATCH ?", (term,)
    ).fetchone()[0]


def _children(connection: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        table: connection.execute(f"SELECT * FROM {table} ORDER BY recipe_id").fetchall()
        for table in CHILD_TABLES
    }


def _columns(connection: sqlite3.Connection) -> set[str]:
    return {row[1] for row in connection.execute("PRAGMA table_info(recipes)")}


def _state(database_path: Path) -> list[list[tuple]]:
    connection = _connect(database_path)
    state = [
        connection.execute(query).fetchall()
        for query in (
            "SELECT type, name, sql FROM sqlite_master ORDER BY type, name",
            "SELECT * FROM alembic_version",
            "SELECT * FROM recipes ORDER BY id",
            "SELECT recipe_id, doc FROM recipe_search ORDER BY recipe_id",
        )
    ]
    connection.close()
    return state


def _seed(connection: sqlite3.Connection) -> None:
    connection.execute(
        f"""INSERT INTO books (id, calibre_id, title, author, title_folded, author_folded,
                               description, path, created_at, updated_at)
            VALUES (?, 1, 'Levant', 'Rawia Bishara', 'levant', 'rawia bishara', '', 'p', {STAMPS})""",
        (BOOK_ID,),
    )
    connection.execute(
        f"""INSERT INTO users (id, username, password_hash, is_admin, created_at, updated_at)
            VALUES (?, 'cook', 'x', 0, {STAMPS})""",
        (USER_ID,),
    )
    connection.execute(
        f"""INSERT INTO recipe_lists (id, user_id, name, is_default, created_at, updated_at)
            VALUES (?, ?, 'Dinners', 0, {STAMPS})""",
        (LIST_ID, USER_ID),
    )
    connection.execute(
        f"INSERT INTO keywords (id, name, created_at, updated_at) VALUES (?, 'quick', {STAMPS})",
        (KEYWORD_ID,),
    )
    for order, (recipe_id, name, summary, alternate_name, _) in enumerate(RECIPES):
        connection.execute(
            f"""INSERT INTO recipes (id, book_id, "order", name, name_folded, summary,
                                     alternate_name, instructions, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '[]', {STAMPS})""",
            (recipe_id, BOOK_ID, order, name, name, summary, alternate_name),
        )
        connection.execute(
            f"""INSERT INTO recipe_ingredients (id, recipe_id, position, text, is_key,
                                                created_at, updated_at)
                VALUES (?, ?, 0, '1 lemon', 0, {STAMPS})""",
            (recipe_id, recipe_id),
        )
        connection.execute(
            "INSERT INTO recipe_keywords (recipe_id, keyword_id) VALUES (?, ?)",
            (recipe_id, KEYWORD_ID),
        )
        connection.execute(
            f"""INSERT INTO recipe_list_items (id, recipe_list_id, recipe_id, position,
                                               created_at, updated_at)
                VALUES (?, ?, ?, ?, {STAMPS})""",
            (recipe_id, LIST_ID, recipe_id, order),
        )


def test_migration_moves_the_alternate_name_and_keeps_linked_rows(tmp_path: Path) -> None:
    database_path = tmp_path / "recipes.sqlite3"
    _alembic(database_path, "upgrade", WITH_ALTERNATE_NAME)
    connection = _connect(database_path)
    _seed(connection)
    children = _children(connection)
    assert {table: len(rows) for table, rows in children.items()} == dict.fromkeys(CHILD_TABLES, 5)
    connection.close()

    _alembic(database_path, "upgrade", WITHOUT_ALTERNATE_NAME)
    connection = _connect(database_path)
    assert "alternate_name" not in _columns(connection)
    summaries = dict(connection.execute("SELECT id, summary FROM recipes"))
    assert summaries == {recipe_id: kept for recipe_id, *_, kept in RECIPES}
    assert _children(connection) == children
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert (_matches(connection, "hunter"), _matches(connection, "lemon")) == (1, 5)
    connection.execute("UPDATE recipes SET summary = 'Lentils' WHERE name = 'pollo'")
    assert (_matches(connection, "hunter"), _matches(connection, "lentils")) == (0, 1)
    connection.close()

    _alembic(database_path, "downgrade", WITH_ALTERNATE_NAME)
    connection = _connect(database_path)
    assert connection.execute(
        "SELECT count(*) FROM recipes WHERE alternate_name IS NULL"
    ).fetchone() == (5,)
    assert _children(connection) == children
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    triggers = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'recipe_search_%'"
    ).fetchall()
    assert len(triggers) == 11
    assert len([sql for (sql,) in triggers if "alternate_name" in sql]) == 10
    connection.execute("UPDATE recipes SET alternate_name = 'Bulgur Bowl' WHERE name = 'soup'")
    assert (_matches(connection, "bowl"), _matches(connection, "lentils")) == (1, 1)
    connection.close()

    _alembic(database_path, "upgrade", "head")
    connection = _connect(database_path)
    assert _matches(connection, "bowl") == 1
    assert _children(connection) == children
    connection.close()


@pytest.mark.parametrize(
    ("start", "command"),
    [
        (WITH_ALTERNATE_NAME, ("upgrade", WITHOUT_ALTERNATE_NAME)),
        (WITHOUT_ALTERNATE_NAME, ("downgrade", WITH_ALTERNATE_NAME)),
    ],
)
def test_failed_migration_changes_nothing_and_can_run_again(
    tmp_path: Path, start: str, command: tuple[str, str]
) -> None:
    database_path = tmp_path / "recipes.sqlite3"
    _alembic(database_path, "upgrade", WITH_ALTERNATE_NAME)
    connection = _connect(database_path)
    _seed(connection)
    connection.close()
    _alembic(database_path, "upgrade", start)

    # Recording the new version is the last step, so a failure there follows all the DDL.
    connection = _connect(database_path)
    connection.execute(
        "CREATE TRIGGER stop BEFORE UPDATE ON alembic_version "
        "BEGIN SELECT RAISE(ABORT, 'late failure'); END"
    )
    connection.close()
    before = _state(database_path)
    result = _run(database_path, *command)
    assert result.returncode != 0 and "late failure" in result.stderr
    assert _state(database_path) == before

    connection = _connect(database_path)
    connection.execute("DROP TRIGGER stop")
    connection.close()
    _alembic(database_path, *command)
    after = _state(database_path)
    assert after[1] == [(command[1],)]
    assert len(after[3]) == len(RECIPES)
