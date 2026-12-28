"""drop the alternate name from recipes

Revision ID: d1a6c8e4b7f2
Revises: b8d4f0a2c3e5
Create Date: 2026-12-28 18:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.search_index import backfill_statement, drop_statements, index_statements


# revision identifiers, used by Alembic.
revision: str = "d1a6c8e4b7f2"
down_revision: Union[str, Sequence[str], None] = "b8d4f0a2c3e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The index with the alternate name, written out here because app.services.search_index
# holds only the current shape.
_OLD_DOCUMENT = (
    "coalesce(r.name_folded, '') || ' ' || "
    "coalesce(r.summary, '') || ' ' || "
    "coalesce(r.alternate_name, '') || ' ' || "
    "coalesce((SELECT b.title_folded || ' ' || b.author_folded FROM books b "
    "WHERE b.id = r.book_id), '') || ' ' || "
    "coalesce((SELECT group_concat(ri.text, ' ') FROM recipe_ingredients ri "
    "WHERE ri.recipe_id = r.id), '') || ' ' || "
    "coalesce((SELECT group_concat(ci.name_folded, ' ') FROM recipe_ingredients ri "
    "JOIN canonical_ingredients ci ON ci.id = ri.canonical_ingredient_id "
    "WHERE ri.recipe_id = r.id), '') || ' ' || "
    "coalesce((SELECT group_concat(k.name, ' ') FROM recipe_keywords rk "
    "JOIN keywords k ON k.id = rk.keyword_id WHERE rk.recipe_id = r.id), '')"
)
_OLD_BACKFILL = f"INSERT INTO recipe_search(recipe_id, doc) SELECT r.id, {_OLD_DOCUMENT} FROM recipes r"


def _old_refresh(condition: str) -> str:
    return (
        f"DELETE FROM recipe_search WHERE recipe_id {condition}; "
        f"{_OLD_BACKFILL} WHERE r.id {condition};"
    )


_OLD_TRIGGERS = {
    "recipe_search_recipe_insert": ("AFTER INSERT ON recipes", _old_refresh("= new.id")),
    "recipe_search_recipe_update": (
        "AFTER UPDATE OF name, book_id, summary, alternate_name ON recipes",
        _old_refresh("= new.id"),
    ),
    "recipe_search_recipe_delete": (
        "AFTER DELETE ON recipes",
        "DELETE FROM recipe_search WHERE recipe_id = old.id;",
    ),
    "recipe_search_book_update": (
        "AFTER UPDATE OF title, author ON books",
        _old_refresh("IN (SELECT id FROM recipes WHERE book_id = new.id)"),
    ),
    "recipe_search_ingredient_insert": (
        "AFTER INSERT ON recipe_ingredients",
        _old_refresh("= new.recipe_id"),
    ),
    "recipe_search_ingredient_update": (
        "AFTER UPDATE ON recipe_ingredients",
        _old_refresh("IN (old.recipe_id, new.recipe_id)"),
    ),
    "recipe_search_ingredient_delete": (
        "AFTER DELETE ON recipe_ingredients",
        _old_refresh("= old.recipe_id"),
    ),
    "recipe_search_keyword_link_insert": (
        "AFTER INSERT ON recipe_keywords",
        _old_refresh("= new.recipe_id"),
    ),
    "recipe_search_keyword_link_delete": (
        "AFTER DELETE ON recipe_keywords",
        _old_refresh("= old.recipe_id"),
    ),
    "recipe_search_keyword_update": (
        "AFTER UPDATE OF name ON keywords",
        _old_refresh("IN (SELECT recipe_id FROM recipe_keywords WHERE keyword_id = new.id)"),
    ),
    "recipe_search_canonical_update": (
        "AFTER UPDATE OF name ON canonical_ingredients",
        _old_refresh(
            "IN (SELECT recipe_id FROM recipe_ingredients WHERE canonical_ingredient_id = new.id)"
        ),
    ),
}


# SQLite's trim() strips only spaces by default. These are tab, newline, carriage return, space.
_BLANK = "char(9, 10, 13, 32)"


def _begin() -> None:
    """Open a transaction, so that a failed run leaves the database as it was.

    The sqlite3 driver opens one only at the first INSERT, UPDATE or DELETE, so DDL before
    that would commit at once.
    """
    if not op.get_bind().connection.driver_connection.in_transaction:
        op.execute("BEGIN")


def upgrade() -> None:
    """Keep any alternate name as the summary, then drop the column.

    The triggers go first: SQLite refuses to drop a column that a trigger names. A plain
    DROP COLUMN, not a batch rebuild, because dropping the old ``recipes`` table would
    cascade to the tables that refer to it.
    """
    _begin()
    for statement in drop_statements():
        op.execute(statement)
    op.execute(
        "UPDATE recipes SET summary = alternate_name "
        f"WHERE trim(coalesce(summary, ''), {_BLANK}) = '' "
        f"AND trim(coalesce(alternate_name, ''), {_BLANK}) <> ''"
    )
    op.execute("ALTER TABLE recipes DROP COLUMN alternate_name")
    for statement in [*index_statements(), backfill_statement()]:
        op.execute(statement)


def downgrade() -> None:
    """Add the column back, empty, and rebuild the search index with it."""
    _begin()
    for statement in drop_statements():
        op.execute(statement)
    op.add_column("recipes", sa.Column("alternate_name", sa.String(length=500), nullable=True))
    op.execute(
        "CREATE VIRTUAL TABLE recipe_search USING fts5("
        "recipe_id UNINDEXED, doc, tokenize='unicode61 remove_diacritics 2')"
    )
    for name, (clause, body) in _OLD_TRIGGERS.items():
        op.execute(f"CREATE TRIGGER {name} {clause} BEGIN {body} END;")
    op.execute(_OLD_BACKFILL)
