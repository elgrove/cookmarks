import io
import uuid
import zipfile
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from PIL import Image
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings as app_settings
from app.db import configure_sqlite_connection
from app.models import Base
from app.models.book import Book
from app.models.enums import AIProvider as AIProviderEnum
from app.models.enums import (
    ExtractionMethod,
    RecipeEnrichmentStatus,
    RecipeFacetKind,
    TaskStatus,
    TaskType,
)
from app.models.ingredient import CanonicalIngredient
from app.models.recipe import Keyword, Recipe
from app.models.recipe_fact import RecipeCuisine, RecipeFacet, RecipeFacetValue
from app.models.task_run import TaskRun
from app.schemas.extraction import RecipeData, RecipeIngredientData
from app.schemas.task_run import TaskRunRead
from app.services.ai import (
    ModelRole,
    OpenRouterProvider,
    PageRefusedError,
    StubProvider,
    Usage,
    get_ai_provider,
    upsert_provider_config,
)
from app.services.extraction import graph
from app.services.extraction.graph import get_extraction_graph
from app.services.extraction.state import ExtractionState
from app.services.extraction.utils import (
    MIN_SOURCE_SUPPORT,
    deduplicate_recipes_by_title,
    find_decorative_images,
    source_support,
    source_words,
)
from app.tasks.extraction import (
    _classify_new_keywords,
    _finalise_result,
    extract_recipes_from_book,
    extract_recipes_from_book_task,
    generate_recipe_embeddings,
    resume_extraction,
    resume_extraction_task,
    save_recipes_from_graph_state,
)

# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #


def _make_engine(db_file: Path) -> Any:
    engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False, "timeout": 30}
    )

    @event.listens_for(engine, "connect")
    def _configure(dbapi_conn: Any, _record: Any) -> None:
        configure_sqlite_connection(dbapi_conn, _record)

    Base.metadata.create_all(engine)
    return engine


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    """A throwaway DB with the graph/task `SessionLocal` patched onto it, so nodes
    that open their own session read and write the test database."""
    engine = _make_engine(tmp_path / "test.sqlite3")
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr("app.services.extraction.graph.SessionLocal", factory)
    monkeypatch.setattr("app.tasks.extraction.SessionLocal", factory)
    yield factory
    engine.dispose()


def _make_book(session: Session, calibre_id: int = 999) -> Book:
    book = Book(
        calibre_id=calibre_id,
        title="Test Cookbook",
        author="Test Author",
        path="Test Author/Test Cookbook (999)",
    )
    session.add(book)
    session.commit()
    return book


def _make_run(session: Session, book: Book) -> TaskRun:
    run = TaskRun(task_type=TaskType.EXTRACTION, book_id=book.id, status=TaskStatus.RUNNING)
    session.add(run)
    session.commit()
    return run


_CONTAINER_XML = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>"""

_OPF_XML = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>E2E</dc:title></metadata>
  <manifest>
    <item id="c1" href="chapter1.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="c1"/>
    <itemref idref="c2"/>
  </spine>
</package>"""


def _write_epub(path: Path) -> None:
    chapter = (
        "<html><body><h1>Recipe</h1><p>Mix flour, sugar and butter, then bake batch {} until "
        "golden</p></body></html>"
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", _CONTAINER_XML)
        z.writestr("content.opf", _OPF_XML)
        z.writestr("chapter1.xhtml", chapter.format("one"))
        z.writestr("chapter2.xhtml", chapter.format("two"))


def _write_pdf(path: Path) -> None:
    document = pymupdf.open()
    for number in range(1, 3):
        page = document.new_page()
        page.insert_text((72, 72), f"Recipe page {number}")
    document.save(path)
    document.close()


# --------------------------------------------------------------------------- #
# Pure: routing
# --------------------------------------------------------------------------- #


def test_route_post_analyse() -> None:
    assert graph.route_post_analyse({"extraction_type": "block"}) == "extract_block"
    assert graph.route_post_analyse({"extraction_type": "file"}) == "extract_file"


def test_route_on_format() -> None:
    assert graph.route_on_format({"epub_path": "/book.epub"}) == "analyse_epub"
    assert graph.route_on_format({"pdf_path": "/book.pdf"}) == "ocr_pdf"
    assert (
        graph.route_on_format({"epub_path": "/book.epub", "pdf_path": "/book.pdf"})
        == "analyse_epub"
    )
    with pytest.raises(ValueError, match="no EPUB or PDF"):
        graph.route_on_format({})


def test_route_post_validate_with_images() -> None:
    state: ExtractionState = {
        "raw_recipes": [{"name": "R", "image": "img.jpg"}],
        "already_tried": [],
    }
    assert graph.route_post_validate(state) == "resolve_images"


def test_route_post_validate_pdf_skips_images_and_review() -> None:
    state: ExtractionState = {
        "pdf_path": "/book.pdf",
        "raw_recipes": [{"name": "R", "image": None}],
    }
    assert graph.route_post_validate(state) == "finalise"


def test_route_post_validate_no_images_first_try() -> None:
    state: ExtractionState = {"raw_recipes": [{"name": "R", "image": None}], "already_tried": []}
    assert graph.route_post_validate(state) == "await_human"


def test_route_post_validate_no_images_already_tried_block() -> None:
    state: ExtractionState = {
        "raw_recipes": [{"name": "R", "image": None}],
        "already_tried": ["block"],
    }
    assert graph.route_post_validate(state) == "resolve_images"


def test_route_post_human() -> None:
    assert graph.route_post_human({"human_response": "has_images"}) == "extract_block"
    assert graph.route_post_human({"human_response": "no_images"}) == "resolve_images"


def test_route_post_resolve_with_images() -> None:
    state: ExtractionState = {
        "raw_recipes": [{"name": "R", "image": "resolved.jpg"}],
        "already_tried": [],
    }
    assert graph.route_post_resolve(state) == "finalise"


def test_route_post_resolve_no_images_with_human_response() -> None:
    state: ExtractionState = {
        "raw_recipes": [{"name": "R", "image": None}],
        "human_response": "no_images",
    }
    assert graph.route_post_resolve(state) == "finalise"


def test_route_post_resolve_no_images_no_human_response() -> None:
    state: ExtractionState = {"raw_recipes": [{"name": "R", "image": None}], "already_tried": []}
    assert graph.route_post_resolve(state) == "await_human"


def test_route_post_resolve_no_images_already_tried_block() -> None:
    state: ExtractionState = {
        "raw_recipes": [{"name": "R", "image": None}],
        "already_tried": ["block"],
    }
    assert graph.route_post_resolve(state) == "finalise"


# --------------------------------------------------------------------------- #
# Pure: RecipeData / Usage / provider
# --------------------------------------------------------------------------- #


def test_recipe_data_normalises_and_aliases() -> None:
    r = RecipeData(
        name="PASTA alla NORMA",
        recipeIngredients=[RecipeIngredientData(text="x")],
        recipeInstructions=["y"],
        recipeYield="serves 4",
    )
    assert r.name == "Pasta Alla Norma"
    assert r.yields == "Serves 4"
    assert [line.text for line in r.ingredients] == ["x"]
    dumped = r.model_dump(by_alias=True)
    assert "recipeIngredients" in dumped and "bookOrder" in dumped


def test_recipe_data_rejects_empty_ingredients() -> None:
    with pytest.raises(ValueError):
        RecipeData(name="x", recipeIngredients=[], recipeInstructions=["y"])


def test_recipe_data_accepts_at_most_ten_keywords() -> None:
    recipe = RecipeData(
        name="x",
        recipeIngredients=[RecipeIngredientData(text="x")],
        recipeInstructions=["y"],
        keywords=[str(index) for index in range(10)],
    )
    assert len(recipe.keywords) == 10

    with pytest.raises(ValueError):
        RecipeData(
            name="x",
            recipeIngredients=[RecipeIngredientData(text="x")],
            recipeInstructions=["y"],
            keywords=[str(index) for index in range(11)],
        )


def test_recipe_data_normalises_keywords() -> None:
    recipe = RecipeData(
        name="x",
        recipeIngredients=[RecipeIngredientData(text="x")],
        recipeInstructions=["y"],
        keywords=[" Quick ", "quick", "Dinner"],
    )
    assert recipe.keywords == ["quick", "dinner"]

    duplicates = RecipeData(
        name="x",
        recipeIngredients=[RecipeIngredientData(text="x")],
        recipeInstructions=["y"],
        keywords=["Quick"] * 11,
    )
    assert duplicates.keywords == ["quick"]

    with pytest.raises(ValueError, match="must not be blank"):
        RecipeData(
            name="x",
            recipeIngredients=[RecipeIngredientData(text="x")],
            recipeInstructions=["y"],
            keywords=[" "],
        )


def test_usage_accumulation_preserves_none() -> None:
    total = Usage() + Usage(cost_usd=Decimal("0.01"), input_tokens=100)
    total = total + Usage(cost_usd=Decimal("0.02"), output_tokens=5)
    assert total.cost_usd == Decimal("0.03")
    assert total.input_tokens == 100
    assert total.output_tokens == 5
    assert (Usage() + Usage()).cost_usd is None


def test_provider_registry(db: sessionmaker[Session]) -> None:
    with db() as s:
        assert get_ai_provider(s) is None  # unconfigured

    with db() as s:
        upsert_provider_config(s, AIProviderEnum.GEMINI)
        s.commit()
        assert get_ai_provider(s) is None  # network provider needs a key

    with db() as s:
        upsert_provider_config(s, AIProviderEnum.STUB)
        s.commit()
        provider = get_ai_provider(s)
        assert isinstance(provider, StubProvider)
        assert provider.model_for(ModelRole.BLOCKS_OF_FILES) == "stub-extract"


def test_stub_extract_unique_names_and_image_match() -> None:
    provider = StubProvider(api_key="")
    ok, _ = provider.check_if_can_match_images("sample")
    assert ok is True
    r1, _ = provider.extract_recipes("chapter one", model="stub-extract")
    r2, _ = provider.extract_recipes("chapter two", model="stub-extract")
    assert len(r1) == len(r2) == 1
    assert r1[0].name != r2[0].name


def test_provider_vision_capability() -> None:
    stub = StubProvider(api_key="")
    text, usage = stub.read_page(b"jpeg", "image/jpeg")
    assert stub.supports_vision is True
    assert text.startswith("Stub cookbook page")
    assert usage.input_tokens == 0
    openrouter = OpenRouterProvider(api_key="unused")
    assert openrouter.supports_vision is False
    with pytest.raises(NotImplementedError, match="cannot read images"):
        openrouter.read_page(b"jpeg", "image/jpeg")


def test_deduplicate_recipes_keeps_fullest_in_first_position() -> None:
    short = RecipeData(
        name="Curry",
        recipeIngredients=[RecipeIngredientData(text="spice")],
        recipeInstructions=["Cook."],
    )
    other = RecipeData(
        name="Rice",
        recipeIngredients=[RecipeIngredientData(text="rice")],
        recipeInstructions=["Boil."],
    )
    full = RecipeData(
        name=" curry ",
        recipeIngredients=[RecipeIngredientData(text="spice"), RecipeIngredientData(text="onion")],
        recipeInstructions=["Cook the onions until soft.", "Add the spice."],
    )
    result = deduplicate_recipes_by_title([(short, 1.0), (other, 1.0), (full, 0.98)])
    assert [recipe.name for recipe in result] == ["Curry", "Rice"]
    assert [line.text for line in result[0].ingredients] == ["spice", "onion"]


def _recipe(name: str, ingredients: list[str], instructions: list[str]) -> RecipeData:
    return RecipeData(
        name=name,
        recipeIngredients=[RecipeIngredientData(text=text) for text in ingredients],
        recipeInstructions=instructions,
    )


REAL_PIE = _recipe(
    "Harbour Pie",
    ["400g smoked haddock", "2 leeks, sliced", "50g butter", "300ml milk"],
    ["Poach the haddock in the milk.", "Soften the leeks in butter, top with mash and bake."],
)
INVENTED_PIE = _recipe(
    "Harbour Pie",
    ["500g cod fillet", "1 onion, chopped", "2 tbsp olive oil", "1 sheet puff pastry"],
    ["Fry the onion in the oil until golden.", "Add the cod, cover with pastry and cook for 1 hour."],
)
PIE_PAGE = """<html><body><h2>Harbour Pie</h2>
<p>400g smoked haddock</p><p>2 leeks, sliced</p><p>50g butter</p><p>300ml milk</p>
<p><span>P</span>oach the haddock in the milk. Soften the leeks in butter, top with mash and
bake.</p></body></html>"""
MENU_PAGE = """<html><body><h2>Suppers for winter</h2><p>Harbour Pie</p><p>Onion Tart</p>
<p>Cod with Lentils</p><p>Baked Quinces</p></body></html>"""


@pytest.mark.parametrize(
    ("source", "recipe"),
    [
        pytest.param(
            "<h1>Index</h1><p>cod 12, 40</p><p>Harbour Pie 88</p><p>onion tart 91</p>"
            "<p>olive oil 7</p><p>puff pastry 90</p>",
            INVENTED_PIE,
            id="index",
        ),
        pytest.param(
            "<p>Every winter my aunt carried her Harbour Pie down to the boats. We ate it on the "
            "wall with cold hands, and she told us which of the crews still owed her money.</p>",
            INVENTED_PIE,
            id="story",
        ),
        pytest.param(
            "<h1>How to say it</h1><p>Harbour Pie: Pastai Harbwr, pass-tie harb-oor</p>"
            "<p>Onion Tart: Tarten Nionod, tar-ten nee-on-od</p>",
            _recipe("Harbour Pie", ["Pastai Harbwr"], ["Pass-tie harb-oor"]),
            id="pronunciation-guide",
        ),
    ],
)
def test_invented_recipes_are_not_supported(source: str, recipe: RecipeData) -> None:
    assert source_support(recipe, source_words(source)) < MIN_SOURCE_SUPPORT


@pytest.mark.parametrize(
    ("source", "recipe"),
    [
        pytest.param(PIE_PAGE, REAL_PIE, id="verbatim-with-drop-cap"),
        pytest.param(
            "<h2>Bean Pot</h2><p>½ cup dried white beans</p><p>1 lb tomatoes, chopped</p>"
            "<p>3 cloves of garlic</p><p>Soak the beans overnight, then drain them. Simmer with "
            "the tomatoes and garlic for about two hours, stirring occasionally, until tender.</p>",
            _recipe(
                "Bean Pot",
                ["100g dried white beans", "450g chopped tomatoes", "3 garlic cloves"],
                ["Drain the soaked beans.", "Simmer for 2 hours with tomatoes and garlic."],
            ),
            id="reworded-with-converted-units",
        ),
        pytest.param(
            "<p>For a quick supper I take a few ripe figs, tear them open and lay them over thick "
            "slices of toasted sourdough. A little ricotta underneath, honey on top, and a "
            "scattering of thyme. Nothing else is needed.</p>",
            _recipe(
                "Figs On Toast",
                ["ripe figs", "sourdough", "ricotta", "honey", "thyme"],
                ["Tear the figs over toasted sourdough and ricotta.", "Top with honey and thyme."],
            ),
            id="prose",
        ),
    ],
)
def test_real_recipes_are_supported(source: str, recipe: RecipeData) -> None:
    assert source_support(recipe, source_words(source)) >= MIN_SOURCE_SUPPORT


def test_support_needs_the_words_together_in_one_passage() -> None:
    """A long chapter holds most cooking words somewhere, so scattered matches do not count."""
    words = source_words(PIE_PAGE)
    scattered = [filler for word in words for filler in [word, *["unrelated"] * 40]]
    assert source_support(REAL_PIE, words) == 1.0
    assert source_support(REAL_PIE, scattered) < MIN_SOURCE_SUPPORT


def test_deduplicate_recipes_keeps_the_best_supported_version() -> None:
    longer_but_weaker = INVENTED_PIE.model_copy(update={"instructions": ["Cook slowly. " * 50]})
    versions = [(REAL_PIE, 1.0), (longer_but_weaker, 0.6)]
    assert deduplicate_recipes_by_title(versions) == [REAL_PIE]
    assert deduplicate_recipes_by_title(versions[::-1]) == [REAL_PIE]


def test_deduplicate_recipes_keeps_a_complete_version_over_a_fragment() -> None:
    """A block or page window can cut a recipe short. What is left is copied word for word,
    so its support is higher than that of a complete version with converted units."""
    fragment = _recipe("Harbour Pie", ["400g smoked haddock", "2 leeks, sliced"], ["Poach the"])
    for versions in ([(fragment, 1.0), (REAL_PIE, 0.86)], [(REAL_PIE, 0.86), (fragment, 1.0)]):
        assert deduplicate_recipes_by_title(versions) == [REAL_PIE]


def test_stub_recipes_quote_visible_text_only() -> None:
    page = PIE_PAGE.replace(
        "<html>",
        "<html><head><title>A Long Cookbook Title</title><style>@page { margin-bottom: 5pt; "
        "margin-top: 5pt } div#book-inner p { font-size: 1em; line-height: 2 }</style></head>",
    )
    [recipe], _ = StubProvider(api_key="").extract_recipes(page, model="stub-extract")
    assert source_support(recipe, source_words(page)) == 1.0


@pytest.mark.parametrize("method", ["file", "block", "pdf"])
def test_extraction_rejects_an_invented_late_duplicate(
    db: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    method: str,
) -> None:
    epub_path = tmp_path / "book.epub"
    # Enough files for the real page and the menu page to fall in different blocks.
    pages = [PIE_PAGE, *["<p>Notes on the coast.</p>"] * 18, MENU_PAGE]
    files = [f"chapter{number}.xhtml" for number in range(len(pages))]
    with zipfile.ZipFile(epub_path, "w") as epub:
        for name, page in zip(files, pages, strict=True):
            epub.writestr(name, page)

    def extract(_self: Any, content: str, model: str) -> tuple[list[RecipeData], Usage]:
        if "haddock" in content:
            return [REAL_PIE], Usage()
        return ([INVENTED_PIE] if "Harbour Pie" in content else []), Usage()

    monkeypatch.setattr(StubProvider, "extract_recipes", extract)
    with db() as session:
        upsert_provider_config(session, AIProviderEnum.STUB, api_key="test-key")
        run = _make_run(session, _make_book(session))
        run_id = run.id
        state: ExtractionState = {"report_id": str(run_id), "book_id": str(run.book_id)}

    if method == "pdf":
        # One page more than a window holds, so the menu page is only in the second window.
        page_text = [PIE_PAGE, *["Notes on the coast."] * (graph.WINDOW_PAGES - 1), MENU_PAGE]
        monkeypatch.setattr(graph, "ocr_book", lambda *_args, **_kwargs: page_text)
        state["page_count"] = len(page_text)
        first = graph.WINDOW_PAGES - graph.OVERLAP_PAGES + 1
        node, source = graph.extract_pdf, f"pages {first}-{len(page_text)}"
    else:
        state["epub_path"], state["chapter_files"] = str(epub_path), files
        node, source = {
            "file": (graph.extract_file, "chapter19.xhtml"),
            "block": (graph.extract_block, "block 16"),
        }[method]
    raw_recipes = node(state)["raw_recipes"]

    assert [recipe["name"] for recipe in raw_recipes] == ["Harbour Pie"]
    assert raw_recipes[0]["recipeInstructions"] == REAL_PIE.instructions
    with db() as session:
        detail = session.get_one(TaskRun, run_id).detail
    assert detail["recipes_rejected"] == 1
    assert detail["rejected_recipes"][0]["name"] == "Harbour Pie"
    assert detail["rejected_recipes"][0]["source"] == source
    assert f"Rejected recipe 'Harbour Pie' from {source}" in caplog.text


def test_finalise_reports_a_run_that_lost_most_of_its_recipes(db: sessionmaker[Session]) -> None:
    with db() as session:
        run = _make_run(session, _make_book(session))
        run.detail = {"recipes_rejected": 2}
        session.commit()
        run_id = run.id
    raw = REAL_PIE.model_dump(by_alias=True)

    graph.finalise({"report_id": str(run_id), "raw_recipes": [raw]})

    with db() as session:
        run = session.get_one(TaskRun, run_id)
        assert run.status == TaskStatus.DONE
        assert len(run.errors) == 1
        assert "Rejected 2 extracted recipes" in run.errors[0]


def test_check_if_can_match_images_model_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit model overrides the provider's IMAGE_MATCH default; omitting it
    falls back to that default. This is what lets the eval pin one model end-to-end."""
    provider = StubProvider(api_key="")
    seen: list[str] = []
    real = provider._complete

    def spy(prompt: str, model: str, *, schema: dict | None = None, temp: float = 0) -> Any:
        seen.append(model)
        return real(prompt, model, schema=schema, temp=temp)

    monkeypatch.setattr(provider, "_complete", spy)
    provider.check_if_can_match_images("sample", model="custom-vision")
    provider.check_if_can_match_images("sample")
    assert seen == ["custom-vision", provider.model_for(ModelRole.IMAGE_MATCH)]


def test_model_for_respects_per_role_overrides() -> None:
    """A per-role override replaces only that role's model; the rest keep defaults."""
    provider = StubProvider(api_key="", model_overrides={"one_recipe_per_file": "custom-model"})
    assert provider.model_for(ModelRole.ONE_RECIPE_PER_FILE) == "custom-model"
    assert provider.model_for(ModelRole.MANY_RECIPES_PER_FILE) == "stub-extract"

    plain = StubProvider(api_key="")
    assert plain.model_for(ModelRole.ONE_RECIPE_PER_FILE) == "stub-extract"


# --------------------------------------------------------------------------- #
# Nodes (DB-backed, mocked EPUB/provider)
# --------------------------------------------------------------------------- #


def test_analyse_epub_file_path(db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> None:
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run_id, book_id = str(run.id), str(book.id)

    monkeypatch.setattr(
        graph, "get_chapterlike_files_from_epub", lambda _p: ["c1.xhtml", "c2.xhtml"]
    )
    monkeypatch.setattr(graph, "has_separate_image_chapters", lambda _f: False)

    result = graph.analyse_epub({"report_id": run_id, "book_id": book_id, "epub_path": "/x/y.epub"})
    assert result["extraction_type"] == "file"
    assert len(result["chapter_files"]) == 2

    with db() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.total_chapters == 2
        assert run.extraction_method == ExtractionMethod.FILE
        assert run.images_in_separate_chapters is False


def test_analyse_epub_block_path(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with db() as s:
        upsert_provider_config(s, AIProviderEnum.STUB, api_key="test-key")
        s.commit()
        book = _make_book(s)
        run = _make_run(s, book)
        run_id, book_id = str(run.id), str(book.id)

    monkeypatch.setattr(
        graph, "get_chapterlike_files_from_epub", lambda _p: [f"c{i}.xhtml" for i in range(200)]
    )
    monkeypatch.setattr(graph, "has_separate_image_chapters", lambda _f: True)
    monkeypatch.setattr(graph, "get_sample_chapters_content", lambda _p, _f: "sample")

    result = graph.analyse_epub({"report_id": run_id, "book_id": book_id, "epub_path": "/x/y.epub"})
    assert result["extraction_type"] == "block"  # stub image-match answers "yes"

    with db() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.extraction_method == ExtractionMethod.BLOCK
        assert run.images_can_be_matched is True


def test_analyse_epub_respects_preset_image_match(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pre-set images_can_be_matched short-circuits the (fallible) model check: the
    eval uses this to force the block path for a book the check misjudges."""
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run.images_can_be_matched = True  # forced
        s.commit()
        run_id, book_id = str(run.id), str(book.id)

    monkeypatch.setattr(
        graph, "get_chapterlike_files_from_epub", lambda _p: [f"c{i}.xhtml" for i in range(200)]
    )
    monkeypatch.setattr(graph, "has_separate_image_chapters", lambda _f: True)

    def _should_not_run(*_a: object, **_k: object) -> str:
        raise AssertionError("image-match check must be skipped when pre-set")

    monkeypatch.setattr(graph, "get_sample_chapters_content", _should_not_run)

    result = graph.analyse_epub({"report_id": run_id, "book_id": book_id, "epub_path": "/x/y.epub"})
    assert result["extraction_type"] == "block"

    with db() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.extraction_method == ExtractionMethod.BLOCK


def test_resolve_images_sets_book_fields(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run_id, book_id = str(run.id), str(book.id)

    monkeypatch.setattr(graph, "build_image_path_lookup", lambda _p: {})
    monkeypatch.setattr(graph, "resolve_image_path_in_epub", lambda _img, _lookup: None)

    state: ExtractionState = {
        "report_id": run_id,
        "book_id": book_id,
        "epub_path": "/x.epub",
        "raw_recipes": [
            {"name": "R1", "recipeIngredients": [{"text": "a"}], "recipeInstructions": ["b"]},
        ],
    }
    result = graph.resolve_images(state)
    recipe = result["raw_recipes"][0]
    assert recipe["bookOrder"] == 1
    assert recipe["author"] == "Test Author"
    assert recipe["bookTitle"] == "Test Cookbook"
    assert recipe["image"] is None


def test_finalise_marks_done(db: sessionmaker[Session]) -> None:
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run_id, book_id = str(run.id), str(book.id)

    graph.finalise(
        {
            "report_id": run_id,
            "book_id": book_id,
            "epub_path": "/x",
            "raw_recipes": [{"name": "a"}, {"name": "b"}],
        }
    )

    with db() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.recipes_found == 2
        assert run.status == TaskStatus.DONE
        assert run.completed_at is not None


# --------------------------------------------------------------------------- #
# Save / reconcile
# --------------------------------------------------------------------------- #


def test_save_creates_recipes_with_extracted_keywords(db: sessionmaker[Session]) -> None:
    raw = [
        {
            "name": "Pasta",
            "recipeIngredients": [{"text": "x"}],
            "recipeInstructions": ["y"],
            "keywords": ["Italian", "Quick"],
            "bookOrder": 1,
        }
    ]
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        count = save_recipes_from_graph_state(s, book, run, raw)
        assert count == 1
        recipes = s.scalars(select(Recipe)).all()
        assert len(recipes) == 1
        assert [keyword.name for keyword in recipes[0].keywords] == ["italian", "quick"]
        assert recipes[0].order == 1


def test_save_records_each_new_shared_keyword_once(db: sessionmaker[Session]) -> None:
    raw = [
        {
            "name": name,
            "recipeIngredients": [{"text": "x"}],
            "recipeInstructions": ["y"],
            "keywords": ["Pasta", "Quick" if name == "One" else "Pasta"],
        }
        for name in ["One", "Two"]
    ]
    with db() as session:
        book = _make_book(session)
        run = _make_run(session, book)
        created: list[Keyword] = []
        save_recipes_from_graph_state(session, book, run, raw, created_keywords=created)

        assert sorted(keyword.name for keyword in created) == ["pasta", "quick"]


def test_save_with_only_existing_keywords_records_no_new_rows(db: sessionmaker[Session]) -> None:
    with db() as session:
        book = _make_book(session)
        run = _make_run(session, book)
        session.add(Keyword(name="pasta"))
        session.commit()
        created: list[Keyword] = []

        save_recipes_from_graph_state(
            session,
            book,
            run,
            [
                {
                    "name": "One",
                    "recipeIngredients": [{"text": "x"}],
                    "recipeInstructions": ["y"],
                    "keywords": ["Pasta"],
                }
            ],
            created_keywords=created,
        )

        assert created == []


def test_classification_finaliser_skips_empty_and_contains_failures(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    def fail(_session: Session, _keywords: list[Keyword]) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr("app.tasks.extraction.classify_keyword_rows", fail)
    with db() as session:
        keyword = Keyword(name="new")
        session.add(keyword)
        session.commit()
        _classify_new_keywords(session, [])
        _classify_new_keywords(session, [keyword])
        session.refresh(keyword)

    assert calls == 1
    assert keyword.classified_at is None


def test_save_reconciles_by_name_in_place(db: sessionmaker[Session]) -> None:
    first = [
        {
            "name": "Pasta",
            "recipeIngredients": [{"text": "x"}],
            "recipeInstructions": ["y"],
            "bookOrder": 1,
        }
    ]
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        save_recipes_from_graph_state(s, book, run, first)
        recipe_id = s.scalars(select(Recipe)).one().id

    second = [
        {
            "name": "Pasta",
            "description": "updated",
            "recipeIngredients": [{"text": "x2"}],
            "recipeInstructions": ["y2"],
            "keywords": ["Italian"],
            "bookOrder": 5,
        }
    ]
    with db() as s:
        book = s.scalars(select(Book)).one()
        run2 = _make_run(s, book)
        save_recipes_from_graph_state(s, book, run2, second)
        recipes = s.scalars(select(Recipe)).all()
        assert len(recipes) == 1  # reconciled in place, not duplicated
        assert recipes[0].id == recipe_id  # stable identity across re-extraction
        assert recipes[0].description == "updated"
        assert recipes[0].order == 5
        assert [keyword.name for keyword in recipes[0].keywords] == ["italian"]


def test_reextraction_preserves_existing_structured_data(db: sessionmaker[Session]) -> None:
    first = [
        {
            "name": "Pasta",
            "recipeIngredients": [{"text": "100g pasta"}],
            "recipeInstructions": ["Cook."],
            "keywords": ["Italian", "Quick"],
        }
    ]
    with db() as session:
        book = _make_book(session)
        run = _make_run(session, book)
        save_recipes_from_graph_state(session, book, run, first)
        recipe = session.scalars(select(Recipe)).one()
        canonical = CanonicalIngredient(name="Pasta")
        facet_value = RecipeFacetValue(
            kind=RecipeFacetKind.COURSE,
            value_id="main",
            name="Main",
            vocabulary_version="test",
        )
        session.add_all([canonical, facet_value])
        session.flush()
        recipe.ingredients[0].canonical_ingredient_id = canonical.id
        recipe.ingredients[0].is_key = True
        original_line_id = recipe.ingredients[0].id
        recipe.facets = [RecipeFacet(facet_value_id=facet_value.id)]
        recipe.cuisines = [RecipeCuisine(cuisine_id="italian")]
        recipe.alternate_name = "Pasta Supper"
        recipe.summary = "A quick pasta dish."
        assert recipe.enrichment_state is not None
        recipe.enrichment_state.status = RecipeEnrichmentStatus.COMPLETE
        original_fingerprint = recipe.enrichment_state.source_fingerprint
        session.commit()

    second = [
        {
            "name": "Pasta",
            "description": "A revised source description.",
            "recipeIngredients": [{"text": "100g pasta"}, {"text": "salt"}],
            "recipeInstructions": ["Cook well."],
        }
    ]
    with db() as session:
        book = session.scalars(select(Book)).one()
        run = _make_run(session, book)
        save_recipes_from_graph_state(session, book, run, second)
        recipe = session.scalars(select(Recipe)).one()

        assert [line.text for line in recipe.ingredients] == ["100g pasta", "salt"]
        assert recipe.ingredients[0].id == original_line_id
        assert recipe.ingredients[0].canonical_ingredient_id is not None
        assert recipe.ingredients[0].is_key is True
        assert recipe.ingredients[1].canonical_ingredient_id is None
        assert [fact.facet_value.name for fact in recipe.facets] == ["Main"]
        assert [cuisine.cuisine_id for cuisine in recipe.cuisines] == ["italian"]
        assert recipe.alternate_name == "Pasta Supper"
        assert recipe.summary == "A quick pasta dish."
        assert {keyword.name for keyword in recipe.keywords} == {"italian", "quick"}
        assert recipe.enrichment_state is not None
        assert recipe.enrichment_state.status == RecipeEnrichmentStatus.COMPLETE
        assert recipe.enrichment_state.source_fingerprint == original_fingerprint


def test_finalisation_preserves_extracted_keywords_then_embeds_and_tags(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run.status = TaskStatus.DONE
        s.commit()
        run_id = str(run.id)

    calls: list[str] = []

    def embed(session: Session, recipes: list[Recipe]) -> None:
        assert calls == []
        assert [keyword.name for keyword in recipes[0].keywords] == ["italian", "quick"]
        calls.append("embed")

    def tag(session: Session, book: Book) -> None:
        assert calls == ["embed"]
        calls.append("tag")

    def classify(session: Session, keywords: list[Keyword]) -> None:
        assert calls == ["embed", "tag"]
        assert sorted(keyword.name for keyword in keywords) == ["italian", "quick"]
        calls.append("classify")

    monkeypatch.setattr("app.tasks.extraction.generate_recipe_embeddings", embed)
    monkeypatch.setattr("app.tasks.extraction._generate_book_keywords", tag)
    monkeypatch.setattr("app.tasks.extraction._classify_new_keywords", classify)

    message = _finalise_result(
        run_id,
        {
            "raw_recipes": [
                {
                    "name": "Pasta",
                    "recipeIngredients": [{"text": "pasta"}],
                    "recipeInstructions": ["Cook."],
                    "keywords": ["Italian", "Quick"],
                }
            ]
        },
    )

    assert message == "Extracted 1 recipes for Test Cookbook"
    assert calls == ["embed", "tag", "classify"]


def test_embedding_failure_does_not_stop_extraction(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with db() as session:
        book = _make_book(session)
        recipe = Recipe(book_id=book.id, name="Pasta", order=1)
        session.add(recipe)
        session.commit()

    def fail(*_args: object) -> None:
        raise RuntimeError("embedding provider unavailable")

    monkeypatch.setattr("app.tasks.extraction.embed_recipes", fail)

    generate_recipe_embeddings(session, [recipe])


# --------------------------------------------------------------------------- #
# Graph compilation + end-to-end (Stub, review pause, resume)
# --------------------------------------------------------------------------- #


def test_graph_compiles_with_checkpointer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app_settings, "db_path", tmp_path / "graph.sqlite3")
    get_extraction_graph.cache_clear()
    compiled = get_extraction_graph()
    assert isinstance(compiled.checkpointer, SqliteSaver)
    get_extraction_graph.cache_clear()


@pytest.fixture
def e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[sessionmaker[Session], Path]]:
    db_file = tmp_path / "app.sqlite3"
    library = tmp_path / "library"
    library.mkdir()
    monkeypatch.setattr(app_settings, "db_path", db_file)
    monkeypatch.setattr(app_settings, "calibre_library_path", library)

    engine = _make_engine(db_file)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr("app.services.extraction.graph.SessionLocal", factory)
    monkeypatch.setattr("app.tasks.extraction.SessionLocal", factory)
    get_extraction_graph.cache_clear()
    yield factory, library
    get_extraction_graph.cache_clear()
    engine.dispose()


def test_end_to_end_stub_review_then_resume(e2e: tuple[sessionmaker[Session], Path]) -> None:
    factory, library = e2e

    with factory() as s:
        upsert_provider_config(s, AIProviderEnum.STUB, api_key="test-key")
        s.commit()
        book = Book(
            calibre_id=1,
            title="E2E Cookbook",
            author="Stub Author",
            path="Stub Author/E2E (1)",
        )
        s.add(book)
        s.commit()
        book_id = str(book.id)

    book_dir = library / "Stub Author" / "E2E (1)"
    book_dir.mkdir(parents=True)
    _write_epub(book_dir / "book.epub")

    # First pass: zero images -> pauses for human review, nothing saved yet.
    message = extract_recipes_from_book(book_id)
    assert "paused for review" in message.lower()
    with factory() as s:
        run = s.scalars(select(TaskRun)).one()
        assert run.status == TaskStatus.REVIEW
        run_id = str(run.id)
        assert s.scalars(select(Recipe)).all() == []

    # Resume answering "no_images" -> resolves, finalises, saves two recipes.
    message = resume_extraction(run_id, "no_images")
    assert "Extracted 2 recipes" in message
    with factory() as s:
        recipes = s.scalars(select(Recipe)).all()
        assert len(recipes) == 2
        assert all(r.book_id == uuid.UUID(book_id) for r in recipes)
        assert all({keyword.name for keyword in r.keywords} == {"dev", "stub"} for r in recipes)
        run = s.scalars(select(TaskRun)).one()
        assert run.status == TaskStatus.DONE
        assert run.recipes_found == 2


def test_end_to_end_run_fails_when_every_recipe_is_rejected(
    e2e: tuple[sessionmaker[Session], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run must fail, not pause to ask about photos, and must keep the stored recipes."""
    factory, library = e2e
    with factory() as session:
        upsert_provider_config(session, AIProviderEnum.STUB, api_key="test-key")
        book = _make_book(session)
        run = _make_run(session, book)
        session.add(Recipe(book_id=book.id, name="Harbour Pie", order=1, instructions=["Stored"]))
        session.commit()
        book_id, run_id, book_dir = str(book.id), run.id, library / book.path
    book_dir.mkdir(parents=True)
    _write_epub(book_dir / "book.epub")
    monkeypatch.setattr(
        StubProvider, "extract_recipes", lambda *_args, **_kwargs: ([INVENTED_PIE], Usage())
    )

    with pytest.raises(ValueError, match="All 2 extracted recipes were rejected"):
        extract_recipes_from_book_task(book_id, str(run_id))

    with factory() as session:
        run = session.get_one(TaskRun, run_id)
        assert run.status == TaskStatus.FAILED
        assert "All 2 extracted recipes were rejected" in run.errors[0]
        assert run.detail["recipes_rejected"] == 2
        [stored] = session.scalars(select(Recipe)).all()
        assert stored.instructions == ["Stored"]


def test_end_to_end_pdf_ocr_reuses_cache_and_reconciles(
    e2e: tuple[sessionmaker[Session], Path],
) -> None:
    factory, library = e2e
    with factory() as session:
        upsert_provider_config(session, AIProviderEnum.STUB, api_key="test-key")
        session.commit()
        book = Book(calibre_id=4, title="PDF Cookbook", author="Stub Author", path="Stub/PDF (4)")
        session.add(book)
        session.commit()
        book_id = str(book.id)
    book_dir = library / "Stub" / "PDF (4)"
    book_dir.mkdir(parents=True)
    _write_pdf(book_dir / "book.pdf")

    assert "Extracted 1 recipes" in extract_recipes_from_book(book_id)
    cache_path = book_dir / "cookmarks-ocr.json"
    cache_before = cache_path.read_text()
    assert "Extracted 1 recipes" in extract_recipes_from_book(book_id)
    assert cache_path.read_text() == cache_before

    with factory() as session:
        recipes = session.scalars(select(Recipe)).all()
        runs = session.scalars(select(TaskRun).order_by(TaskRun.created_at)).all()
        assert len(recipes) == 1
        assert len(runs) == 2
        assert all(run.status == TaskStatus.DONE for run in runs)
        assert all(run.extraction_method == ExtractionMethod.PDF_OCR for run in runs)
        assert all(run.detail["ocr_model"] == "stub-vision" for run in runs)
        assert all(run.detail["extraction_model"] == "stub-extract" for run in runs)
        assert all(run.chapters_processed == ["pages 1-2"] for run in runs)
        detail = TaskRunRead.from_run(runs[0]).detail
        assert detail["ocr_model"] == "stub-vision"
        assert detail["extraction_model"] == "stub-extract"


def test_pdf_run_lists_the_pages_that_the_model_refused(
    e2e: tuple[sessionmaker[Session], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    factory, library = e2e
    with factory() as session:
        upsert_provider_config(session, AIProviderEnum.STUB, api_key="test-key")
        book = Book(calibre_id=5, title="PDF Cookbook", author="Stub Author", path="Stub/PDF (5)")
        session.add(book)
        session.commit()
        book_id = str(book.id)
    book_dir = library / "Stub" / "PDF (5)"
    book_dir.mkdir(parents=True)
    _write_pdf(book_dir / "book.pdf")

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise PageRefusedError("refused", Usage(input_tokens=10))

    monkeypatch.setattr(StubProvider, "read_page", refuse)
    monkeypatch.setattr(StubProvider, "extract_recipes", lambda *_args, **_kwargs: ([], Usage()))
    extract_recipes_from_book(book_id)

    with factory() as session:
        [run] = session.scalars(select(TaskRun)).all()
        assert run.status == TaskStatus.DONE
        assert "refused to copy 2 page(s): 1, 2." in run.errors[0]
        # Two pages, each tried by both PDF steps.
        assert (run.input_tokens or 0) >= 40


def test_unreadable_epub_fails_the_run_instead_of_asking_for_review(
    e2e: tuple[sessionmaker[Session], Path],
) -> None:
    """A corrupt/DRM'd EPUB reads as zero chapters. The run must FAIL, not sail through
    an empty extraction and pause asking the human about photos in a book that never
    opened (which is what shipped: the whole batch's failures showed up as REVIEW)."""
    factory, library = e2e

    with factory() as s:
        upsert_provider_config(s, AIProviderEnum.STUB, api_key="test-key")
        s.commit()
        book = Book(calibre_id=2, title="Corrupt", author="A", path="A/Corrupt (2)")
        s.add(book)
        run = TaskRun(task_type=TaskType.EXTRACTION, book_id=book.id, status=TaskStatus.QUEUED)
        s.add(run)
        s.commit()
        book_id, run_id = str(book.id), str(run.id)

    book_dir = library / "A" / "Corrupt (2)"
    book_dir.mkdir(parents=True)
    (book_dir / "book.epub").write_bytes(b"not a zip file at all")

    with pytest.raises(ValueError, match="missing or corrupt"):
        extract_recipes_from_book_task(book_id, run_id)

    with factory() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.status == TaskStatus.FAILED
        assert run.completed_at is not None


def test_resume_without_a_checkpoint_fails_the_run(
    e2e: tuple[sessionmaker[Session], Path],
) -> None:
    """Answering the review question on a run whose graph state is gone (DB replaced,
    or paused by an older build) used to fabricate a stateless resume and die on a bare
    KeyError, wedging the run in REVIEW forever. It now fails the run with a reason."""
    factory, _library = e2e

    with factory() as s:
        book = Book(calibre_id=3, title="Orphan", author="A", path="A/Orphan (3)")
        s.add(book)
        run = TaskRun(task_type=TaskType.EXTRACTION, book_id=book.id, status=TaskStatus.REVIEW)
        s.add(run)
        s.commit()
        run_id = str(run.id)

    with pytest.raises(RuntimeError, match="saved graph state is gone"):
        resume_extraction_task(run_id, "has_images")

    with factory() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.status == TaskStatus.FAILED
        assert any("saved graph state is gone" in e for e in run.errors)


def test_resume_rejects_invalid_response() -> None:
    with pytest.raises(ValueError):
        resume_extraction(str(uuid.uuid4()), "maybe")


def test_task_marks_run_failed_on_error(
    db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A crash inside the worker task records FAILED + the error on the run row (and
    stamps completed_at) rather than leaving it wedged in RUNNING, then re-raises so
    Celery captures the traceback."""
    with db() as s:
        book = _make_book(s)
        run = _make_run(s, book)
        run_id, book_id = str(run.id), str(book.id)

    def boom(*_a: object, **_k: object) -> str:
        raise RuntimeError("kaboom")

    monkeypatch.setattr("app.tasks.extraction.extract_recipes_from_book", boom)

    with pytest.raises(RuntimeError, match="kaboom"):
        extract_recipes_from_book_task(book_id, run_id)

    with db() as s:
        run = s.get(TaskRun, uuid.UUID(run_id))
        assert run is not None
        assert run.status == TaskStatus.FAILED
        assert run.completed_at is not None
        assert any("kaboom" in e for e in run.errors)


# Black fills read as line art; the mid-tone colour marks an image as photographic.
_INK = (0, 0, 0)
_PHOTO = (180, 90, 40)


def _epub_with_images(
    path: Path, images: dict[str, tuple[tuple[int, int], tuple[int, int, int]]]
) -> Path:
    epub = path / "book.epub"
    with zipfile.ZipFile(epub, "w") as archive:
        for member, (size, colour) in images.items():
            buffer = io.BytesIO()
            Image.new("RGB", size, colour).save(buffer, format="JPEG")
            archive.writestr(member, buffer.getvalue())
    return epub


def test_find_decorative_images_keeps_dish_photos(tmp_path: Path) -> None:
    epub = _epub_with_images(
        tmp_path,
        {
            "photo.jpg": ((800, 600), _PHOTO),
            "group.jpg": ((1200, 1600), _PHOTO),
            "strip.jpg": ((512, 148), _PHOTO),
            "titlebar.jpg": ((512, 148), _INK),
            "icon.jpg": ((40, 40), _PHOTO),
            "rule.jpg": ((900, 10), _PHOTO),
            "banner.jpg": ((2100, 325), _PHOTO),
            "nameplate.jpg": ((250, 200), _PHOTO),
        },
    )
    members = [
        "photo.jpg",
        *["group.jpg"] * 5,
        "strip.jpg",
        "titlebar.jpg",
        "icon.jpg",
        "rule.jpg",
        "banner.jpg",
        *["nameplate.jpg"] * 3,
        "gone.jpg",
    ]

    assert find_decorative_images(epub, members) == {
        "titlebar.jpg",
        "icon.jpg",
        "rule.jpg",
        "banner.jpg",
        "nameplate.jpg",
        "gone.jpg",
    }


def test_find_decorative_images_keeps_all_when_epub_unreadable(tmp_path: Path) -> None:
    assert find_decorative_images(tmp_path / "missing.epub", ["photo.jpg"]) == set()
