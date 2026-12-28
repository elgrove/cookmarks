"""add recipe subtitles to the search index

Revision ID: b8d4f0a2c3e5
Revises: a7c3e9f1b2d4
Create Date: 2026-12-28 14:30:00.000000

"""
from typing import Sequence, Union

from alembic import op

from app.services.search_index import backfill_statement, drop_statements, index_statements


# revision identifiers, used by Alembic.
revision: str = "b8d4f0a2c3e5"
down_revision: Union[str, Sequence[str], None] = "a7c3e9f1b2d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The index without subtitles, written out here because app.services.search_index
# holds only the current shape.
_OLD_DOCUMENT = (
    "coalesce(r.name_folded, '') || ' ' || "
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
        "AFTER UPDATE OF name, book_id ON recipes",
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


def upgrade() -> None:
    """Rebuild the search index and its triggers with the recipe subtitle fields."""
    for statement in [*drop_statements(), *index_statements(), backfill_statement()]:
        op.execute(statement)


def downgrade() -> None:
    """Rebuild the search index and its triggers without the subtitle fields."""
    for name in _OLD_TRIGGERS:
        op.execute(f"DROP TRIGGER IF EXISTS {name}")
    op.execute("DROP TABLE IF EXISTS recipe_search")
    op.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS recipe_search USING fts5("
        "recipe_id UNINDEXED, doc, tokenize='unicode61 remove_diacritics 2')"
    )
    for name, (clause, body) in _OLD_TRIGGERS.items():
        op.execute(f"CREATE TRIGGER IF NOT EXISTS {name} {clause} BEGIN {body} END;")
    op.execute(_OLD_BACKFILL)
