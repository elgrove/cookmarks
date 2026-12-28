import shlex
import uuid
from collections import OrderedDict
from collections.abc import Iterable
from time import monotonic
from typing import Annotated, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import (
    String,
    case,
    column,
    func,
    literal_column,
    or_,
    over,
    select,
    table,
    text,
    type_coerce,
)
from sqlalchemy.orm import Session, joinedload, selectinload
from sqlalchemy.sql import Select
from sqlalchemy.sql.elements import ColumnElement

from app.api.deps import CurrentUser
from app.api.lists import favourite_list_id
from app.covers import has_cover
from app.db import SessionDep
from app.epub import read_epub_image
from app.models.base import as_utc, utcnow
from app.models.book import Book
from app.models.enums import ReadingMode, RecipeEnrichmentStatus, RecipeFacetKind
from app.models.ingredient import RecipeIngredient
from app.models.recipe import Keyword, Recipe, recipe_keywords
from app.models.recipe_fact import RecipeFacet
from app.models.recipe_list import RecipeListItem
from app.schemas.recipe import (
    EpubLocation,
    IngredientLineRead,
    KeywordSummary,
    RecipeCanonicalIngredientRead,
    RecipeCuisineRead,
    RecipeDetail,
    RecipeFactRead,
    RecipeNeighbour,
    RecipeSearchResult,
    RecipeSearchResults,
    RecipeSummary,
    RecipeViewState,
    SemanticResult,
    SemanticSearchResults,
    SimilarRecipes,
)
from app.schemas.recipe_filters import RecipeFilters
from app.services import embeddings
from app.services.reading import touch_reading
from app.services.recipe_filters import advanced_condition, parse_filters
from app.services.search_index import match_query
from app.services.thumbnails import recipe_image_thumbnail
from app.services.vector_store import VectorStore
from app.services.views import forget_view, record_view
from app.text import fold, normalise_keyword, stem

router = APIRouter(tags=["recipes"])

Id = TypeVar("Id", str, uuid.UUID)

Sort = Literal["relevance", "random", "name", "recent", "book"]

# How many co-occurrence facets to return. The client renders these (plus any
# pinned selected chips) and clamps the block to a few lines by measurement, so
# we hand over a generous pool and let layout decide how many actually show.
FACET_LIMIT = 50

# Seeded-shuffle constants. A prime modulus below 2**31 keeps `rowid * multiplier`
# inside SQLite's signed-64-bit range; the multiplier is derived from the seed via
# Knuth's multiplicative hash so it lands large (forcing modular wraparound, hence
# real mixing) and well-spread even for small, adjacent seeds.
_SHUFFLE_MODULUS = 2147483647
_SHUFFLE_HASH = 2654435761

# Navigation orderings the recipe page can be reached through; "list" arrives with
# that page, so unknown contexts resolve to book.
SUPPORTED_CONTEXTS = {"book", "search", "semantic"}

# The FTS5 index over each recipe's searchable text (see app.services.search_index).
# A lightweight table construct — the virtual table is not an ORM model — used only
# to read matching recipe ids.
_recipe_search = table("recipe_search", column("recipe_id", String))


def _summary(recipe: Recipe, book: Book) -> RecipeSummary:
    """A recipe as a text-first list row (search results, similar-recipe lists)."""
    return RecipeSummary(
        id=recipe.id,
        name=recipe.name,
        alternate_name=recipe.alternate_name,
        summary=recipe.summary,
        book_id=book.id,
        book_title=book.title,
        book_author=book.author,
        keywords=sorted(k.name for k in recipe.keywords),
    )


def _group_versions(rows: Iterable[tuple[Id, str, str]]) -> list[list[Id]]:
    """Collect ranked (id, name, author) rows into versions of the same recipe: one
    author, one name, ignoring case and surrounding spaces. Groups take the position
    of their best-ranked member. Without an author a recipe stands alone."""
    groups: dict[object, list[Id]] = {}
    for recipe_id, name, author in rows:
        author_key = author.strip().casefold()
        key = (author_key, name.strip().casefold()) if author_key else recipe_id
        groups.setdefault(key, []).append(recipe_id)
    return list(groups.values())


def _grouped_page(
    session: Session, conditions: list, order: list, offset: int, limit: int
) -> tuple[int, list[RecipeSearchResult]]:
    """One page of version groups and how many groups there are. Every match is read
    in rank order, so a group is whole wherever its members rank. Grouping here costs
    less than window functions in SQLite, which sort the matches again."""
    ranked = session.execute(
        # Ids stay raw strings: only the page's few need to become UUIDs.
        select(type_coerce(Recipe.id, String), Recipe.name, Book.author)
        .join(Book, Recipe.book_id == Book.id)
        .where(*conditions)
        .order_by(*order)
    )
    groups = _group_versions(ranked.tuples())
    page = [[uuid.UUID(i) for i in group] for group in groups[offset : offset + limit]]
    rows = session.execute(
        select(Recipe, Book)
        .join(Book, Recipe.book_id == Book.id)
        .where(Recipe.id.in_([i for group in page for i in group]))
        .options(selectinload(Recipe.keywords))
    )
    summaries = {recipe.id: _summary(recipe, book) for recipe, book in rows}
    return len(groups), [
        RecipeSearchResult(
            **summaries[first].model_dump(), other_versions=[summaries[i] for i in others]
        )
        for first, *others in page
    ]


def _flat_page(
    session: Session, conditions: list, order: list, offset: int, limit: int
) -> tuple[int, list[RecipeSearchResult]]:
    """One page of matching recipes, a row each, and how many match."""
    # `count(*) OVER ()` sees the whole filtered set, so the page carries its own
    # total and no second counting scan is needed. It is windowed over ids alone —
    # widening it to the entities makes SQLite materialise every matching row.
    page = (
        select(Recipe.id.label("id"), over(func.count()).label("total"))
        .join(Book, Recipe.book_id == Book.id)
        .where(*conditions)
        .order_by(*order)
        .offset(offset)
        .limit(limit)
        .subquery()
    )
    rows = session.execute(
        select(Recipe, Book, page.c.total)
        .join(page, Recipe.id == page.c.id)
        .join(Book, Recipe.book_id == Book.id)
        .order_by(*order)
        .options(selectinload(Recipe.keywords))
    ).all()

    # An empty page carries no total, so a result set that ends before the offset
    # (or matches nothing at all) still has to count.
    total = (
        rows[0].total
        if rows
        else session.scalar(
            select(func.count())
            .select_from(Recipe)
            .join(Book, Recipe.book_id == Book.id)
            .where(*conditions)
        )
        or 0
    )
    return total, [
        RecipeSearchResult(**_summary(recipe, book).model_dump()) for recipe, book, _ in rows
    ]


def _keyword_match(criterion: ColumnElement[bool]) -> ColumnElement[bool]:
    """Recipes carrying a matching keyword. `Recipe.keywords.any()` would render a
    correlated EXISTS, which SQLite re-runs once per candidate row."""
    keyword_ids = select(Keyword.id).where(criterion)
    recipe_ids = select(recipe_keywords.c.recipe_id).where(
        recipe_keywords.c.keyword_id.in_(keyword_ids)
    )
    return Recipe.id.in_(recipe_ids)


def _relevance_score(terms: list[str]):
    """How well a row answers the query: a name hit beats a keyword hit, which beats
    a hit only in the subtitle, the book or the ingredients. Ties fall through to the
    shuffle."""
    whole = " ".join(terms)
    return case(
        (Recipe.name_folded == whole, 4),
        (Recipe.name_folded.startswith(whole), 3),
        (or_(*[Recipe.name_folded.contains(term) for term in terms]), 2),
        (_keyword_match(Keyword.name.ilike(f"%{whole}%")), 1),
        else_=0,
    )


def _search_order(q: str, sort: Sort, seed: int) -> list:
    """The ORDER BY clauses for a search, shared by the result page and prev/next
    so a recipe's neighbours match exactly what the search showed."""
    if sort == "relevance":
        terms = _search_terms(q)
        scored = [_relevance_score(terms).desc()] if terms else []
        return [*scored, *_shuffle_order(seed)]
    if sort == "name":
        return [func.lower(Recipe.name).asc()]
    if sort == "recent":
        return [Recipe.created_at.desc()]
    if sort == "book":
        # The book's own sequence. Filtered to one book this is exactly its stored
        # order; across books (unfiltered) it groups by book, title-ordered.
        return [Book.title.asc(), Recipe.order.asc()]
    return _shuffle_order(seed)


def _shuffle_order(seed: int) -> list:
    """A fixed permutation of the rows for a given seed, so the ordering is stable
    across pagination but varies between searches. The multiplier is coprime to the
    prime modulus, making it a bijection."""
    multiplier = 1 + (seed * _SHUFFLE_HASH) % (_SHUFFLE_MODULUS - 1)
    return [((literal_column("recipes.rowid") * multiplier) % _SHUFFLE_MODULUS).asc()]


def _search_terms(q: str) -> list[str]:
    """Every term must appear somewhere, so "white curry" finds a curry with white
    pepper rather than only the literal phrase; double quotes ask for the phrase."""
    try:
        raw = shlex.split(q)
    except ValueError:
        raw = q.replace('"', " ").split()
    return [stem(fold(term)) for term in raw if term]


def _search_conditions(
    q: str,
    keywords: list[str],
    book_id: uuid.UUID | None,
    author: str | None,
) -> list:
    """The AND-narrowing filter shared by the result rows, total and facets.

    The free-text part is a single FTS5 lookup (MY-214): every term — name, subtitle,
    book title/author, ingredient text, canonical ingredient, keyword — is folded into the
    ``recipe_search`` document, so there is no per-term scan of recipes or their
    ingredients. Match is prefix-based; see ``search_index.match_query``.
    """
    conditions = []
    terms = _search_terms(q)
    if terms:
        matched_ids = select(_recipe_search.c.recipe_id).where(
            text("recipe_search MATCH :fts").bindparams(fts=match_query(terms))
        )
        conditions.append(Recipe.id.in_(matched_ids))
    # Each chosen chip must be present (AND-narrowing).
    for kw in keywords:
        conditions.append(_keyword_match(Keyword.name == kw))
    if book_id is not None:
        conditions.append(Recipe.book_id == book_id)
    if author is not None:
        conditions.append(Book.author == author)
    return conditions


# Facets are the expensive half of a search: a grouped join over the matching
# recipes' keyword links (~90ms for a broad term even with the filter itself cheap).
# A short-lived, bounded per-process cache keyed on the full criteria serves
# pagination and search-as-you-type repeats without re-running it. Writes are not
# hooked to invalidate it — the TTL bounds how long a facet can trail a write, the
# same accepted tradeoff as the keyword and search-order caches. Keyed on the caller
# because advanced filters read their lists/favourites. Cleared by the test suite.
_FACET_CACHE: OrderedDict[tuple, tuple[float, list[KeywordSummary]]] = OrderedDict()
_FACET_CACHE_MAX = 64
_FACET_TTL_SECONDS = 60.0


def _clear_facet_cache() -> None:
    _FACET_CACHE.clear()


def _search_facets(
    session: Session,
    filtered: Select,
    keywords: list[str],
    q: str,
    book_id: uuid.UUID | None,
    author: str | None,
    filters: RecipeFilters | None,
    user_id: uuid.UUID,
) -> list[KeywordSummary]:
    """The keywords most common among the matching recipes, ranked so the chips can
    re-rank to what narrows further. Already-selected keywords are dropped (every
    match carries them) — the frontend pins those separately. Cached on the criteria."""
    key = (
        user_id,
        filters.model_dump_json() if filters else None,
        q,
        tuple(keywords),
        str(book_id) if book_id else None,
        author,
    )
    cached = _FACET_CACHE.get(key)
    if cached is not None and monotonic() - cached[0] < _FACET_TTL_SECONDS:
        _FACET_CACHE.move_to_end(key)
        return cached[1]

    facet_count = func.count(recipe_keywords.c.recipe_id)
    facet_query = (
        select(Keyword.name, Keyword.category, facet_count)
        .select_from(recipe_keywords)
        .join(Keyword, Keyword.id == recipe_keywords.c.keyword_id)
        .where(recipe_keywords.c.recipe_id.in_(filtered.scalar_subquery()))
        .group_by(Keyword.id)
        .order_by(facet_count.desc(), Keyword.name)
        .limit(FACET_LIMIT)
    )
    if keywords:
        facet_query = facet_query.where(Keyword.name.notin_(keywords))
    facets = [
        KeywordSummary(name=name, recipe_count=count, category=category)
        for name, category, count in session.execute(facet_query).all()
    ]
    _FACET_CACHE[key] = (monotonic(), facets)
    _FACET_CACHE.move_to_end(key)
    while len(_FACET_CACHE) > _FACET_CACHE_MAX:
        _FACET_CACHE.popitem(last=False)
    return facets


@router.get("/recipes", response_model=RecipeSearchResults)
def search_recipes(
    session: SessionDep,
    user: CurrentUser,
    q: Annotated[str, Query()] = "",
    keyword: Annotated[list[str] | None, Query()] = None,
    book_id: uuid.UUID | None = None,
    author: Annotated[str | None, Query()] = None,
    sort: Sort = "relevance",
    seed: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
    all_recipes: Annotated[bool, Query(alias="all")] = False,
    filters: str | None = None,
    group_versions: bool = False,
) -> RecipeSearchResults:
    # The page is empty until *something* is asked for: a typed query or any
    # filter. Filters count as a query, so a keyword/book/author alone returns
    # results; nothing set returns the resting (empty) state — unless the caller
    # explicitly asks for everything (`all=true`, the game's play-all deck source).
    advanced = parse_filters(filters)
    keywords = [normalise_keyword(name) for name in keyword or []]
    q = q.strip()
    if not (q or keywords or book_id or author or all_recipes or (advanced and advanced.rules)):
        return RecipeSearchResults(total=0, items=[])

    conditions = _search_conditions(q, keywords, book_id, author)
    conditions.append(advanced_condition(session, user.id, advanced))

    filtered = select(Recipe.id).join(Book, Recipe.book_id == Book.id).where(*conditions)
    order = [*_search_order(q, sort, seed), Recipe.id]

    # Versions sit in different books, so a search within one book has none to group.
    if group_versions and book_id is None:
        total, items = _grouped_page(session, conditions, order, offset, limit)
    else:
        total, items = _flat_page(session, conditions, order, offset, limit)

    # Facets: the keywords most common among the matching recipes, so the chips
    # can re-rank to what narrows further. Already-selected keywords are dropped
    # (every match carries them) — the frontend pins those separately, and the
    # result is cached on the criteria (see _search_facets). Skipped for `all=true`:
    # the Discover deck reads ids only and never renders chips (its dedicated
    # endpoint is GET /game/deck, which skips the summary/facet/total work too).
    facets: list[KeywordSummary] = []
    if not all_recipes:
        facets = _search_facets(
            session, filtered, keywords, q, book_id, author, advanced, user.id
        )

    return RecipeSearchResults(total=total, items=items, facets=facets)


# Declared before GET /recipes/{recipe_id} so "semantic" isn't parsed as a recipe id.
@router.get("/recipes/semantic", response_model=SemanticSearchResults)
def semantic_search(
    session: SessionDep,
    user: CurrentUser,
    q: Annotated[str, Query()] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    group_versions: bool = False,
) -> SemanticSearchResults:
    # Empty query → the resting state: available, nothing asked for yet.
    query = q.strip()
    if not query:
        return SemanticSearchResults(available=True, query="", total=0, items=[])

    matches = embeddings.search(session, query, limit)
    if matches is None:
        # No embedding-capable provider configured — the UI prompts to set one up
        # rather than implying the library is empty.
        return SemanticSearchResults(available=False, query=query, total=0, items=[])

    ids = [recipe_id for recipe_id, _ in matches]
    rows = session.execute(
        select(Recipe, Book)
        .join(Book, Recipe.book_id == Book.id)
        .where(Recipe.id.in_(ids))
        .options(selectinload(Recipe.keywords))
    ).all()
    by_id = {recipe.id: (recipe, book) for recipe, book in rows}

    # Walk `matches` (already distance-ordered) so the response preserves relevance
    # order — the SELECT above returns rows in id order, not distance order.
    items: list[SemanticResult] = []
    for recipe_id, distance in matches:
        pair = by_id.get(recipe_id)
        if pair is None:
            continue
        recipe, book = pair
        items.append(
            SemanticResult(
                id=recipe.id,
                name=recipe.name,
                alternate_name=recipe.alternate_name,
                summary=recipe.summary,
                book_id=book.id,
                book_title=book.title,
                book_author=book.author,
                keywords=sorted(k.name for k in recipe.keywords),
                distance=distance,
            )
        )
    if group_versions:
        results = {item.id: item for item in items}
        items = [
            results[first].model_copy(update={"other_versions": [results[i] for i in others]})
            for first, *others in _group_versions(
                (item.id, item.name, item.book_author) for item in items
            )
        ]
    return SemanticSearchResults(available=True, query=query, total=len(items), items=items)


# The global most-used keywords are identical for every caller until the corpus
# changes (only the import script and, later, the extraction task write keywords),
# so compute them once per process and serve from memory: the grouped count over
# ~5k keywords against ~78k links is otherwise this endpoint's whole cost (~170ms).
# Cache the top _CAP and slice per request — the ordering is fixed, so any limit up
# to _CAP is a prefix of it. Module-global; the test suite clears it (conftest), and
# the 60s TTL below bounds how long a cached list can trail a write.
_KEYWORD_CACHE_CAP = 500
_top_keywords: list[KeywordSummary] | None = None
_keyword_cache_at = 0.0


def _clear_keyword_cache() -> None:
    global _top_keywords
    _top_keywords = None


@router.get("/keywords", response_model=list[KeywordSummary])
def list_keywords(
    session: SessionDep,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=_KEYWORD_CACHE_CAP)] = 50,
    name: Annotated[list[str] | None, Query(max_length=100)] = None,
) -> list[KeywordSummary]:
    # Resting-state filter chips: the client renders only the most-used few. Served
    # from the per-process cache; `limit` is a prefix of the cached top-_CAP since
    # the ordering is fixed (count desc, then name).
    global _top_keywords, _keyword_cache_at
    if name is not None:
        rows = session.execute(
            select(Keyword.name, Keyword.category, func.count(recipe_keywords.c.recipe_id))
            .join(recipe_keywords, recipe_keywords.c.keyword_id == Keyword.id)
            .where(Keyword.name.in_([normalise_keyword(value) for value in name]))
            .group_by(Keyword.id)
            .order_by(Keyword.name)
        ).all()
        response.headers["Cache-Control"] = "private, max-age=60"
        return [KeywordSummary(name=n, category=c, recipe_count=count) for n, c, count in rows]
    if _top_keywords is None or monotonic() - _keyword_cache_at >= 60:
        # Inner join, not outer: these are recipe filter chips, so a keyword used
        # only on books (the shared vocabulary now spans both) must not appear here.
        rows = session.execute(
            select(Keyword.name, Keyword.category, func.count(recipe_keywords.c.recipe_id))
            .join(recipe_keywords, recipe_keywords.c.keyword_id == Keyword.id)
            .group_by(Keyword.id)
            .order_by(func.count(recipe_keywords.c.recipe_id).desc(), Keyword.name)
            .limit(_KEYWORD_CACHE_CAP)
        ).all()
        _top_keywords = [
            KeywordSummary(name=n, category=c, recipe_count=count) for n, c, count in rows
        ]
        _keyword_cache_at = monotonic()
    # The chips only shift when a book is extracted, so let the mobile client's HTTP
    # cache answer this from disk instead of a round trip on every Discover open.
    response.headers["Cache-Control"] = "private, max-age=60"
    return _top_keywords[:limit]


def _book_neighbours(
    session: Session, recipe: Recipe
) -> tuple[RecipeNeighbour | None, RecipeNeighbour | None]:
    """The previous/next recipe in the owning book's stored order (Recipe.order)."""
    prev = session.execute(
        select(Recipe.id, Recipe.name)
        .where(Recipe.book_id == recipe.book_id, Recipe.order < recipe.order)
        .order_by(Recipe.order.desc())
        .limit(1)
    ).first()
    nxt = session.execute(
        select(Recipe.id, Recipe.name)
        .where(Recipe.book_id == recipe.book_id, Recipe.order > recipe.order)
        .order_by(Recipe.order.asc())
        .limit(1)
    ).first()
    return (
        RecipeNeighbour(id=prev.id, name=prev.name) if prev else None,
        RecipeNeighbour(id=nxt.id, name=nxt.name) if nxt else None,
    )


def _neighbour(session: Session, recipe_id: uuid.UUID | None) -> RecipeNeighbour | None:
    if recipe_id is None:
        return None
    row = session.execute(select(Recipe.id, Recipe.name).where(Recipe.id == recipe_id)).first()
    return RecipeNeighbour(id=row.id, name=row.name) if row else None


def _is_favourite(session: Session, recipe_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Whether the recipe sits in the caller's Favourites list. A pure read — it
    never creates the list, so an unstarred recipe on a fresh account reads False."""
    fav_id = favourite_list_id(session, user_id)
    if fav_id is None:
        return False
    return (
        session.scalar(
            select(RecipeListItem.id).where(
                RecipeListItem.recipe_list_id == fav_id,
                RecipeListItem.recipe_id == recipe_id,
            )
        )
        is not None
    )


# Cache of ordered result ids per search, so stepping prev/next through a search
# doesn't re-run the (relatively costly) query on every press. Keyed by the exact
# criteria + seed, which the client holds stable across one search; a small LRU is
# plenty for a single user. Re-extraction can leave an entry stale until it's
# evicted or the seed changes — acceptable for now.
_SEARCH_ORDER_CACHE: OrderedDict[tuple, list[uuid.UUID]] = OrderedDict()
_SEARCH_ORDER_CACHE_MAX = 32


def _clear_search_order_cache() -> None:
    _SEARCH_ORDER_CACHE.clear()


def _ordered_search_ids(
    session: Session,
    q: str,
    keywords: list[str],
    book_id: uuid.UUID | None,
    author: str | None,
    sort: Sort,
    seed: int,
    user_id: uuid.UUID,
    filters: RecipeFilters | None = None,
) -> list[uuid.UUID]:
    cacheable = not filters or not filters.rules
    key = (
        user_id,
        filters.model_dump_json() if filters else None,
        q,
        tuple(keywords),
        str(book_id) if book_id else None,
        author,
        sort,
        seed,
    )
    cached = _SEARCH_ORDER_CACHE.get(key) if cacheable else None
    if cached is not None:
        _SEARCH_ORDER_CACHE.move_to_end(key)
        return cached
    conditions = _search_conditions(q, keywords, book_id, author)
    conditions.append(advanced_condition(session, user_id, filters))
    ids = list(
        session.scalars(
            select(Recipe.id)
            .join(Book, Recipe.book_id == Book.id)
            .where(*conditions)
            .order_by(*_search_order(q, sort, seed), Recipe.id)
        ).all()
    )
    if cacheable:
        _SEARCH_ORDER_CACHE[key] = ids
        _SEARCH_ORDER_CACHE.move_to_end(key)
    while len(_SEARCH_ORDER_CACHE) > _SEARCH_ORDER_CACHE_MAX:
        _SEARCH_ORDER_CACHE.popitem(last=False)
    return ids


def _ordered_semantic_ids(session: Session, q: str, limit: int) -> list[uuid.UUID]:
    """The AI search's relevance ordering, cached beside the keyword orderings under a
    key its tuple shape can't collide with."""
    key = ("semantic", q, limit)
    cached = _SEARCH_ORDER_CACHE.get(key)
    if cached is not None:
        _SEARCH_ORDER_CACHE.move_to_end(key)
        return cached
    matches = embeddings.search(session, q, limit) or []
    ids = [recipe_id for recipe_id, _ in matches]
    _SEARCH_ORDER_CACHE[key] = ids
    _SEARCH_ORDER_CACHE.move_to_end(key)
    while len(_SEARCH_ORDER_CACHE) > _SEARCH_ORDER_CACHE_MAX:
        _SEARCH_ORDER_CACHE.popitem(last=False)
    return ids


def _neighbours_in(
    session: Session, ids: list[uuid.UUID], recipe_id: uuid.UUID
) -> tuple[RecipeNeighbour | None, RecipeNeighbour | None]:
    """The entries either side of this recipe in an ordering. Returns (None, None) if
    it isn't in the result set."""
    try:
        idx = ids.index(recipe_id)
    except ValueError:
        return None, None
    prev_id = ids[idx - 1] if idx > 0 else None
    next_id = ids[idx + 1] if idx + 1 < len(ids) else None
    return _neighbour(session, prev_id), _neighbour(session, next_id)


def _search_neighbours(
    session: Session,
    recipe: Recipe,
    q: str,
    keywords: list[str],
    book_id: uuid.UUID | None,
    author: str | None,
    sort: Sort,
    seed: int,
    user_id: uuid.UUID,
    filters: RecipeFilters | None = None,
) -> tuple[RecipeNeighbour | None, RecipeNeighbour | None]:
    """Previous/next in the *search* ordering — the ordered ids (cached per search)
    indexed to this recipe."""
    ids = _ordered_search_ids(session, q, keywords, book_id, author, sort, seed, user_id, filters)
    return _neighbours_in(session, ids, recipe.id)


@router.get("/recipes/{recipe_id}", response_model=RecipeDetail)
def get_recipe(
    recipe_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    context: str = "book",
    q: Annotated[str, Query()] = "",
    keyword: Annotated[list[str] | None, Query()] = None,
    book_id: uuid.UUID | None = None,
    author: Annotated[str | None, Query()] = None,
    sort: Sort = "relevance",
    seed: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    filters: str | None = None,
) -> RecipeDetail:
    advanced = parse_filters(filters)
    recipe = session.scalar(
        select(Recipe)
        .where(Recipe.id == recipe_id)
        .options(
            selectinload(Recipe.keywords),
            selectinload(Recipe.ingredients).joinedload(RecipeIngredient.canonical_ingredient),
            selectinload(Recipe.facets).joinedload(RecipeFacet.facet_value),
            selectinload(Recipe.cuisines),
            joinedload(Recipe.enrichment_state),
            joinedload(Recipe.book),
        )
    )
    if recipe is None:
        raise HTTPException(status_code=404, detail="recipe not found")
    book = recipe.book
    resolved_context = context if context in SUPPORTED_CONTEXTS else "book"
    if resolved_context == "search":
        # The ordering is cached from the first recipe opened out of this search, so
        # the pager stays consistent as the reader walks it. If that entry has been
        # evicted the pager simply goes quiet.
        previous, next_ = _search_neighbours(
            session,
            recipe,
            q.strip(),
            [normalise_keyword(k) for k in keyword or []],
            book_id,
            author,
            sort,
            seed,
            user.id,
            advanced,
        )
    elif resolved_context == "semantic":
        # The AI search's ordering, recomputed (and cached) from the same query and
        # result size the results page ran with.
        previous, next_ = _neighbours_in(
            session, _ordered_semantic_ids(session, q.strip(), limit), recipe.id
        )
    else:
        previous, next_ = _book_neighbours(session, recipe)

    seen_canonical_ids: set[uuid.UUID] = set()
    canonical_ingredients: list[RecipeCanonicalIngredientRead] = []
    for line in recipe.ingredients:
        if (
            line.canonical_ingredient_id is not None
            and line.canonical_name
            and line.canonical_ingredient_id not in seen_canonical_ids
        ):
            seen_canonical_ids.add(line.canonical_ingredient_id)
            canonical_ingredients.append(
                RecipeCanonicalIngredientRead(
                    ingredient_id=line.canonical_ingredient_id,
                    name=line.canonical_name,
                    is_key=line.is_key,
                )
            )

    return RecipeDetail(
        id=recipe.id,
        book_id=book.id,
        book_title=book.title,
        book_author=book.author,
        book_has_cover=has_cover(book),
        name=recipe.name,
        alternate_name=recipe.alternate_name,
        summary=recipe.summary,
        description=recipe.description,
        ingredients_verbatim=[
            IngredientLineRead.model_validate(line) for line in recipe.ingredients
        ],
        canonical_ingredients=canonical_ingredients,
        enrichment_status=(
            recipe.enrichment_state.status
            if recipe.enrichment_state is not None
            else RecipeEnrichmentStatus.PENDING
        ),
        cuisines=[RecipeCuisineRead(id=cuisine.cuisine_id) for cuisine in recipe.cuisines],
        methods=[
            RecipeFactRead(
                id=fact.facet_value.value_id,
                name=fact.facet_value.name,
                is_primary=fact.is_primary,
            )
            for fact in recipe.facets
            if fact.facet_value.kind is RecipeFacetKind.METHOD
        ],
        courses=[
            RecipeFactRead(
                id=fact.facet_value.value_id,
                name=fact.facet_value.name,
                is_primary=fact.is_primary,
            )
            for fact in recipe.facets
            if fact.facet_value.kind is RecipeFacetKind.COURSE
        ],
        instructions=recipe.instructions,
        yields=recipe.yields,
        keywords=sorted(k.name for k in recipe.keywords),
        has_image=bool(recipe.image),
        is_favourite=_is_favourite(session, recipe.id, user.id),
        context=resolved_context,
        in_book=None if recipe.epub_checked_at is None else recipe.epub_cfi is not None,
        previous=previous,
        next=next_,
    )


@router.put("/recipes/{recipe_id}/epub-location", status_code=status.HTTP_204_NO_CONTENT)
def set_recipe_epub_location(
    recipe_id: uuid.UUID, body: EpubLocation, session: SessionDep, user: CurrentUser
) -> Response:
    """Cache where the reader found this recipe in its book's pages, so the next open
    skips the section-by-section scan and the recipe page knows up front whether the
    jump can land. A miss is recorded too — the checked-and-absent state."""
    recipe = session.get(Recipe, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404, detail="recipe not found")
    recipe.epub_cfi = body.cfi
    recipe.epub_checked_at = utcnow()
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/recipes/{recipe_id}/seen", response_model=RecipeViewState)
def mark_recipe_seen(
    recipe_id: uuid.UUID, session: SessionDep, user: CurrentUser, context: str | None = None
) -> RecipeViewState:
    """Record that the caller has opened this recipe — the input to a book's read
    percentage. Explicit rather than a side effect of GET /recipes/{id}, so reading
    a recipe stays a read.

    Read in its book's context, it is also a step through the book itself, which puts
    the book in progress in recipes mode."""
    recipe = session.get(Recipe, recipe_id)
    if recipe is None:
        raise HTTPException(status_code=404, detail="recipe not found")
    view = record_view(session, user.id, recipe_id)
    if context == "book":
        touch_reading(session, user.id, recipe.book_id, ReadingMode.RECIPES)
    return RecipeViewState(
        view_count=view.view_count,
        first_viewed_at=as_utc(view.created_at),
        last_viewed_at=as_utc(view.last_viewed_at),
    )


@router.delete("/recipes/{recipe_id}/seen", status_code=status.HTTP_204_NO_CONTENT)
def unmark_recipe_seen(recipe_id: uuid.UUID, session: SessionDep, user: CurrentUser) -> Response:
    """Forget that the caller read this recipe. Views are recorded automatically on
    open, so without this an accidental tap is permanent. Idempotent: unmarking one
    that was never read is a no-op."""
    if session.get(Recipe, recipe_id) is None:
        raise HTTPException(status_code=404, detail="recipe not found")
    forget_view(session, user.id, recipe_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_IMAGE_THUMBNAIL_CACHE_CONTROL = "private, max-age=604800"


def _recipe_is_thumbnail_query(
    thumbnail: bool,
    thumb: bool,
    size: str | None,
    variant: str | None,
) -> bool:
    if thumbnail or thumb:
        return True
    return size in {"thumb", "thumbnail", "sm", "small"} or variant in {
        "thumb",
        "thumbnail",
        "small",
    }


@router.get("/recipes/{recipe_id}/image")
def recipe_image(
    recipe_id: uuid.UUID,
    session: SessionDep,
    thumbnail: bool = Query(False),
    thumb: bool = Query(False),
    size: str | None = Query(None),
    variant: str | None = Query(None),
) -> Response:
    """Stream a recipe's image out of its book's EPUB. 404 when the recipe carries no
    recorded image, its EPUB is missing, or the recorded member isn't in the archive
    — the client only asks when `has_image` is true and otherwise keeps the no-image
    reading view."""
    recipe = session.scalar(
        select(Recipe).where(Recipe.id == recipe_id).options(joinedload(Recipe.book))
    )
    if recipe is None or not recipe.image:
        raise HTTPException(status_code=404, detail="recipe image not found") from None
    if _recipe_is_thumbnail_query(thumbnail, thumb, size, variant):
        data = recipe_image_thumbnail(recipe.book, recipe.image, recipe.id)
        if data is None:
            raise HTTPException(status_code=404, detail="recipe image not found") from None
        return Response(
            content=data, media_type="image/webp", headers={"Cache-Control": _IMAGE_THUMBNAIL_CACHE_CONTROL}
        )
    result = read_epub_image(recipe.book, recipe.image)
    if result is None:
        raise HTTPException(status_code=404, detail="recipe image not found") from None
    data, media_type = result
    return Response(content=data, media_type=media_type)


@router.get("/recipes/{recipe_id}/image/thumbnail")
@router.get("/recipes/{recipe_id}/image/thumb")
@router.get("/recipes/{recipe_id}/image-thumb")
@router.get("/recipes/{recipe_id}/image-thumbnail")
def recipe_image_thumbnail_endpoint(recipe_id: uuid.UUID, session: SessionDep) -> Response:
    recipe = session.scalar(
        select(Recipe).where(Recipe.id == recipe_id).options(joinedload(Recipe.book))
    )
    if recipe is None or not recipe.image:
        raise HTTPException(status_code=404, detail="recipe image not found") from None
    data = recipe_image_thumbnail(recipe.book, recipe.image, recipe.id)
    if data is None:
        raise HTTPException(status_code=404, detail="recipe image not found") from None
    return Response(
        content=data, media_type="image/webp", headers={"Cache-Control": _IMAGE_THUMBNAIL_CACHE_CONTROL}
    )


# Similar recipes: nearest by embedding, with a shared-keyword fallback for the ~1%
# of recipes that carry no vector. Computed on demand — no AI call, the recipe's own
# stored embedding drives the KNN — and fetched lazily by the page, off its critical path.
# The default fills the "Similar to <recipe>" browse page; the recipe-detail footer asks
# for a small slice (limit=5) explicitly.
SIMILAR_LIMIT_DEFAULT = 30

# Neighbour ids per recipe, at full width (SIMILAR_LIMIT_MAX), so every limit slices
# the same cached scan — the 3072-d KNN costs ~250 ms whatever the limit, and the
# recipe page plus the browse page plus the Android pager all ask for one recipe in
# quick succession. Bounded LRU like the search-order cache; a re-extraction can
# leave an entry stale until eviction — the same accepted tradeoff. MY-178.
SIMILAR_LIMIT_MAX = 50
_SIMILAR_CACHE: OrderedDict[uuid.UUID, tuple[Literal["vector", "keyword"], list[uuid.UUID]]]
_SIMILAR_CACHE = OrderedDict()
_SIMILAR_CACHE_MAX = 256


def _clear_similar_cache() -> None:
    _SIMILAR_CACHE.clear()


def _similar_neighbours(
    session: Session, user_id: uuid.UUID, recipe: Recipe
) -> tuple[Literal["vector", "keyword"], list[uuid.UUID]]:
    """The (basis, neighbour ids) for a recipe, widest first — cached per recipe so
    repeat opens skip the vector scan. Sliced to the request's limit by the caller.
    Keyed on the recipe alone: neighbours are a shared corpus property, nothing
    per-user goes into them (user_id only threads through to the loaders)."""
    key = recipe.id
    cached = _SIMILAR_CACHE.get(key)
    if cached is not None:
        _SIMILAR_CACHE.move_to_end(key)
        return cached
    store = VectorStore(session)
    embedding = store.get_embedding(recipe.id)
    if embedding is not None:
        neighbours = store.search_excluding(embedding, recipe.id, limit=SIMILAR_LIMIT_MAX)
        result = ("vector", [nid for nid, _ in neighbours])
    else:
        result = (
            "keyword",
            [item.id for item in _keyword_neighbours(session, user_id, recipe, SIMILAR_LIMIT_MAX)],
        )
    _SIMILAR_CACHE[key] = result
    _SIMILAR_CACHE.move_to_end(key)
    while len(_SIMILAR_CACHE) > _SIMILAR_CACHE_MAX:
        _SIMILAR_CACHE.popitem(last=False)
    return result


def _load_ordered(
    session: Session, user_id: uuid.UUID, ids: list[uuid.UUID]
) -> list[RecipeSummary]:
    """Recipe summaries for `ids`, in that order — the KNN ranking is the order."""
    if not ids:
        return []
    rows = session.execute(
        select(Recipe, Book)
        .join(Book, Recipe.book_id == Book.id)
        .where(Recipe.id.in_(ids))
        .options(selectinload(Recipe.keywords))
    ).all()
    by_id = {recipe.id: (recipe, book) for recipe, book in rows}
    out: list[RecipeSummary] = []
    for rid in ids:
        pair = by_id.get(rid)
        if pair is not None:
            out.append(_summary(pair[0], pair[1]))
    return out


def _keyword_neighbours(
    session: Session, user_id: uuid.UUID, recipe: Recipe, limit: int
) -> list[RecipeSummary]:
    """Recipes sharing the most keywords with `recipe` (itself excluded) — the fallback
    when there's no embedding. Empty when the recipe carries no keywords to match on."""
    keyword_ids = [k.id for k in recipe.keywords]
    if not keyword_ids:
        return []
    shared = func.count(recipe_keywords.c.keyword_id)
    rows = session.execute(
        select(Recipe, Book)
        .join(Book, Recipe.book_id == Book.id)
        .join(recipe_keywords, recipe_keywords.c.recipe_id == Recipe.id)
        .where(recipe_keywords.c.keyword_id.in_(keyword_ids), Recipe.id != recipe.id)
        .group_by(Recipe.id)
        .order_by(shared.desc(), func.lower(Recipe.name))
        .limit(limit)
        .options(selectinload(Recipe.keywords))
    ).all()
    return [_summary(recipe, book) for recipe, book in rows]


@router.get("/recipes/{recipe_id}/similar", response_model=SimilarRecipes)
def similar_recipes(
    recipe_id: uuid.UUID,
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=SIMILAR_LIMIT_MAX)] = SIMILAR_LIMIT_DEFAULT,
) -> SimilarRecipes:
    recipe = session.scalar(
        select(Recipe).where(Recipe.id == recipe_id).options(selectinload(Recipe.keywords))
    )
    if recipe is None:
        raise HTTPException(status_code=404, detail="recipe not found")

    basis, ids = _similar_neighbours(session, user.id, recipe)
    return SimilarRecipes(
        basis=basis,
        items=_load_ordered(session, user.id, ids[:limit]),
    )
