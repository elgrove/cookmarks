import logging
import sqlite3
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, configure_sqlite_connection
from app.models.book import Book
from app.models.enums import ExtractionMethod, TaskStatus
from app.models.task_run import TaskRun
from app.schemas.extraction import RecipeData
from app.services.ai import ModelRole, Usage, get_config, require_task
from app.services.epub import (
    MANY_RECIPES_PER_FILE_THRESHOLD,
    get_block_content,
    get_chapterlike_files_from_epub,
    get_sample_chapters_content,
    has_separate_image_chapters,
    split_chapters_into_blocks,
)
from app.services.extraction.review import REVIEW_QUESTION
from app.services.extraction.state import ExtractionState
from app.services.extraction.utils import (
    MIN_SOURCE_SUPPORT,
    build_image_path_lookup,
    deduplicate_recipes_by_title,
    find_decorative_images,
    resolve_image_path_in_epub,
    source_support,
    source_words,
)
from app.services.pdf import ocr_book, page_count
from app.services.rate_limiter import RateLimitedExecutor

logger = logging.getLogger(__name__)

_EMPTY_USAGE = Usage()
WINDOW_PAGES = 10
OVERLAP_PAGES = 2


def _load_run(session: Session, report_id: str) -> TaskRun:
    run = session.get(TaskRun, uuid.UUID(report_id))
    if run is None:
        raise ValueError(f"TaskRun {report_id} not found")
    return run


def _apply_usage(run: TaskRun, usage: Usage) -> None:
    """Accumulate one call's cost/tokens onto the run, leaving unreported (None)
    components untouched. Cost is rounded to 4dp as it lands, matching v1."""
    if usage.cost_usd is not None:
        run.cost_usd = round((run.cost_usd or Decimal(0)) + usage.cost_usd, 4)
    if usage.input_tokens is not None:
        run.input_tokens = (run.input_tokens or 0) + usage.input_tokens
    if usage.output_tokens is not None:
        run.output_tokens = (run.output_tokens or 0) + usage.output_tokens


def _score_support(recipes: list[RecipeData], content: str) -> list[tuple[RecipeData, float]]:
    """Pair each recipe with its support in the exact content the model was given."""
    words = source_words(content)
    return [(recipe, source_support(recipe, words)) for recipe in recipes]


def _select_recipes(run: TaskRun, found: list[tuple[str, RecipeData, float]]) -> list[RecipeData]:
    """Reject recipes their source does not support, then keep one version per title.
    `found` holds (source label, recipe, support) in book order. Rejections are logged and
    replace any that an earlier extraction pass recorded on the run."""
    supported: list[tuple[RecipeData, float]] = []
    rejected: list[dict] = []
    for source, recipe, support in found:
        if support >= MIN_SOURCE_SUPPORT:
            supported.append((recipe, support))
            continue
        logger.warning(
            f"Rejected recipe {recipe.name!r} from {source}: ingredients and method are not "
            f"supported by the source text (support {support:.2f}, minimum {MIN_SOURCE_SUPPORT})"
        )
        rejected.append({"name": recipe.name, "source": source, "support": round(support, 2)})
    run.detail = {
        **run.detail,
        "recipes_rejected": len(rejected),
        "rejected_recipes": rejected,
    }
    return deduplicate_recipes_by_title(supported)


def analyse_epub(state: ExtractionState) -> dict:
    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        epub_path = Path(state["epub_path"])

        logger.info(f"Analysing EPUB: {epub_path}")

        chapter_files = get_chapterlike_files_from_epub(epub_path)
        if not chapter_files:
            # A missing/corrupt/DRM'd EPUB reads as zero chapters. Without this the run
            # extracts nothing, finds no images, and pauses at the review interrupt —
            # asking the human about photos in a book that never opened.
            raise ValueError(f"No readable chapters in EPUB {epub_path}; missing or corrupt")
        run.total_chapters = len(chapter_files)

        images_in_separate = has_separate_image_chapters(chapter_files)
        run.images_in_separate_chapters = images_in_separate

        logger.info(f"Found {len(chapter_files)} chapters, images_in_separate={images_in_separate}")

        if images_in_separate:
            if run.images_can_be_matched is not None:
                # A pre-set decision (e.g. from the eval) overrides the model check,
                # which can misjudge a book and force a wasteful fallback extraction.
                images_can_be_matched = run.images_can_be_matched
                logger.info(f"Using pre-set image-match decision: {images_can_be_matched}")
            else:
                sample_content = get_sample_chapters_content(epub_path, chapter_files)
                provider, image_model = require_task(
                    session, ModelRole.IMAGE_MATCH, model_override=run.model_name
                )
                images_can_be_matched, usage = provider.check_if_can_match_images(
                    sample_content, model=image_model
                )
                _apply_usage(run, usage)
                run.images_can_be_matched = images_can_be_matched

            extraction_type = "block" if images_can_be_matched else "file"
            logger.info(
                f"Images can be matched: {images_can_be_matched}, "
                f"using extraction type: {extraction_type}"
            )
        else:
            extraction_type = "file"
            logger.info("Images in same file as recipes, using file extraction")

        run.extraction_method = ExtractionMethod(extraction_type)
        session.commit()

    return {
        "chapter_files": chapter_files,
        "extraction_type": extraction_type,
        "images_in_separate_chapters": images_in_separate,
    }


def route_on_format(state: ExtractionState) -> str:
    if state.get("epub_path"):
        return "analyse_epub"
    if state.get("pdf_path"):
        return "ocr_pdf"
    raise ValueError("Extraction state has no EPUB or PDF path")


def _pdf_windows(page_total: int, start_page: int) -> list[tuple[int, int]]:
    windows: list[tuple[int, int]] = []
    offset = 0
    step = WINDOW_PAGES - OVERLAP_PAGES
    while offset < page_total:
        end_offset = min(offset + WINDOW_PAGES, page_total)
        windows.append((start_page + offset, start_page + end_offset - 1))
        if end_offset == page_total:
            break
        offset += step
    return windows


def ocr_pdf(state: ExtractionState) -> dict:
    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        book = session.get(Book, uuid.UUID(state["book_id"]))
        if book is None:
            raise ValueError(f"Book {state['book_id']} not found")
        provider, model = require_task(
            session, ModelRole.OCR, model_override=run.model_name
        )
        if not provider.supports_vision:
            raise NotImplementedError(f"{provider.name} cannot read images")
        run.model_name = model
        _, extraction_model = require_task(session, ModelRole.BLOCKS_OF_FILES)
        run.detail = {
            **run.detail,
            "ocr_model": model,
            "extraction_model": extraction_model,
        }
        run.extraction_method = ExtractionMethod.PDF_OCR
        total_pages = page_count(Path(state["pdf_path"]))
        page_range = state.get("page_range")
        start, end = tuple(page_range) if page_range else (1, total_pages)
        windows = _pdf_windows(end - start + 1, start)
        run.total_chapters = len(windows)
        session.commit()

        def record_page(_page_number: int, usage: Usage) -> None:
            _apply_usage(run, usage)
            session.commit()

        ocr_book(
            book,
            provider,
            pages=(start, end),
            force=state.get("force_ocr", False),
            model=model,
            on_page=record_page,
        )

    return {"page_count": end - start + 1, "page_range": [start, end]}


def extract_pdf(state: ExtractionState) -> dict:
    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        book = session.get(Book, uuid.UUID(state["book_id"]))
        if book is None:
            raise ValueError(f"Book {state['book_id']} not found")
        provider, ocr_model = require_task(
            session, ModelRole.OCR, model_override=run.model_name
        )
        _, extraction_model = require_task(session, ModelRole.BLOCKS_OF_FILES)
        page_range = state.get("page_range")
        start, end = tuple(page_range) if page_range else (1, state["page_count"])
        refused: list[int] = []

        def record_page(_page_number: int, usage: Usage) -> None:
            _apply_usage(run, usage)
            session.commit()

        # Every page that ocr_pdf read comes from the cache. A page that the model refused
        # gets one more try here.
        page_text = ocr_book(
            book,
            provider,
            pages=(start, end),
            model=ocr_model,
            on_page=record_page,
            on_refused=refused.append,
        )
        if refused:
            numbers = ", ".join(str(page) for page in sorted(refused))
            run.errors = [
                *run.errors,
                f"The AI model refused to copy {len(refused)} page(s): {numbers}. "
                "Recipes on these pages are missing.",
            ]
            session.commit()
        window_bounds = _pdf_windows(len(page_text), start)
        config = get_config(session)
        rate_limiter = RateLimitedExecutor(
            max_workers=settings.extraction_threads,
            rate_per_minute=config.extraction_rate_limit_per_minute,
        )

        def process_window(
            index: int, bounds: tuple[int, int]
        ) -> tuple[int, str, list[tuple[RecipeData, float]], Usage]:
            first, last = bounds
            content = "\n\n".join(
                f"[PAGE {page_number}]\n{page_text[page_number - start]}"
                for page_number in range(first, last + 1)
            )
            with rate_limiter:
                recipes, usage = provider.extract_recipes(content, model=extraction_model)
            return index, f"pages {first}-{last}", _score_support(recipes, content), usage

        found: list[tuple[int, str, RecipeData, float]] = []
        processed = list(run.chapters_processed)
        with ThreadPoolExecutor(max_workers=settings.extraction_threads) as executor:
            futures = {
                executor.submit(process_window, index, bounds): index
                for index, bounds in enumerate(window_bounds)
            }
            for future in as_completed(futures):
                index, label, recipes, usage = future.result()
                processed.append(label)
                _apply_usage(run, usage)
                found.extend((index, label, recipe, support) for recipe, support in recipes)
                run.chapters_processed = processed
                session.commit()

        found.sort(key=lambda item: item[0])
        recipes = _select_recipes(run, [item[1:] for item in found])
        session.commit()
        raw_recipes: list[dict] = []
        for order, recipe in enumerate(recipes, start=1):
            data = recipe.model_dump(by_alias=True)
            data["bookOrder"] = order
            data["author"] = book.author
            data["bookTitle"] = book.title
            data["image"] = None
            raw_recipes.append(data)

    return {"raw_recipes": raw_recipes}


def extract_file(state: ExtractionState) -> dict:
    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        run.extraction_method = ExtractionMethod.FILE
        epub_path = Path(state["epub_path"])
        chapter_files = state["chapter_files"]

        config = get_config(session)
        is_many_per_file = len(chapter_files) <= MANY_RECIPES_PER_FILE_THRESHOLD
        role = (
            ModelRole.MANY_RECIPES_PER_FILE if is_many_per_file else ModelRole.ONE_RECIPE_PER_FILE
        )
        provider, resolved_model = require_task(session, role)
        rate_limiter = RateLimitedExecutor(
            max_workers=settings.extraction_threads,
            rate_per_minute=config.extraction_rate_limit_per_minute,
        )

        if run.model_name:
            model = run.model_name
            logger.info(f"Using user-specified model override: {model}")
        else:
            model = resolved_model
            run.model_name = model
            session.commit()

        logger.info(
            f"Extracting recipes using file method: {role.value} ({len(chapter_files)} chapters)"
        )

        def process_chapter(
            chapter_index: int, file_path: str
        ) -> tuple[int, str, list[tuple[RecipeData, float]], Usage]:
            try:
                with zipfile.ZipFile(epub_path, "r") as epub:
                    html_content = epub.read(file_path).decode("utf-8")

                with rate_limiter:
                    recipes, usage = provider.extract_recipes(html_content, model=model)

                logger.info(f"Found {len(recipes)} recipes in {file_path}")
                return (chapter_index, file_path, _score_support(recipes, html_content), usage)
            except Exception as e:
                logger.error(f"Error processing {file_path}: {e}")
                return (chapter_index, file_path, [], _EMPTY_USAGE)

        all_recipes: list[tuple[int, str, RecipeData, float]] = []
        processed = list(run.chapters_processed)
        with ThreadPoolExecutor(max_workers=settings.extraction_threads) as executor:
            futures = {
                executor.submit(process_chapter, i, file_path): file_path
                for i, file_path in enumerate(chapter_files)
            }

            for future in as_completed(futures):
                try:
                    chapter_index, processed_path, recipes, usage = future.result()
                    processed.append(processed_path)
                    _apply_usage(run, usage)
                    for recipe, support in recipes:
                        all_recipes.append((chapter_index, processed_path, recipe, support))
                except Exception as e:
                    logger.error(f"Error processing future: {e}")

        all_recipes.sort(key=lambda x: x[0])
        selected = _select_recipes(run, [item[1:] for item in all_recipes])
        raw_recipes = [recipe.model_dump(by_alias=True) for recipe in selected]

        run.chapters_processed = processed
        session.commit()

    return {"raw_recipes": raw_recipes}


def extract_block(state: ExtractionState) -> dict:
    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        run.extraction_method = ExtractionMethod.BLOCK
        epub_path = Path(state["epub_path"])
        chapter_files = state["chapter_files"]

        blocks = split_chapters_into_blocks(chapter_files)
        logger.info(f"Split {len(chapter_files)} chapters into {len(blocks)} blocks")

        config = get_config(session)
        provider, resolved_model = require_task(session, ModelRole.BLOCKS_OF_FILES)

        if run.model_name:
            model = run.model_name
            logger.info(f"Using user-specified model override: {model}")
        else:
            model = resolved_model
            run.model_name = model
            session.commit()

        logger.info(f"Extracting recipes using block method with model {model}")

        rate_limiter = RateLimitedExecutor(
            max_workers=settings.extraction_threads,
            rate_per_minute=config.extraction_rate_limit_per_minute,
        )

        def process_block(
            block_info: tuple[int, list[str]],
        ) -> tuple[int, list[str], list[tuple[RecipeData, float]], Usage]:
            block_index, block = block_info
            logger.info(f"Processing block {block_index + 1}/{len(blocks)} ({len(block)} chapters)")
            block_content = get_block_content(epub_path, block)

            if not block_content:
                logger.warning(f"No content in block {block_index + 1}")
                return (block_index, block, [], _EMPTY_USAGE)

            with rate_limiter:
                recipes, usage = provider.extract_recipes(block_content, model=model)

            logger.info(f"Found {len(recipes)} recipes in block {block_index + 1}")
            return (block_index, block, _score_support(recipes, block_content), usage)

        all_recipes: list[tuple[int, str, RecipeData, float]] = []
        processed = list(run.chapters_processed)
        with ThreadPoolExecutor(max_workers=settings.extraction_threads) as executor:
            futures = {
                executor.submit(process_block, (i, block)): i for i, block in enumerate(blocks)
            }

            for future in as_completed(futures):
                try:
                    block_index, block_chapters, recipes, usage = future.result()
                    processed.extend(block_chapters)
                    _apply_usage(run, usage)
                    label = f"block {block_index + 1}"
                    for recipe, support in recipes:
                        all_recipes.append((block_index, label, recipe, support))
                except Exception as e:
                    logger.error(f"Error processing block: {e}")

        all_recipes.sort(key=lambda x: x[0])
        selected = _select_recipes(run, [item[1:] for item in all_recipes])
        raw_recipes = [recipe.model_dump(by_alias=True) for recipe in selected]

        run.chapters_processed = processed
        session.commit()

    already_tried = state.get("already_tried", [])
    if "block" not in already_tried:
        already_tried = [*already_tried, "block"]

    return {"raw_recipes": raw_recipes, "already_tried": already_tried}


def validate(state: ExtractionState) -> dict:
    raw_recipes = state.get("raw_recipes", [])
    logger.info(f"Validation: Found {len(raw_recipes)} recipes")
    with SessionLocal() as session:
        rejected = _load_run(session, state["report_id"]).detail.get("recipes_rejected", 0)
    if rejected and not raw_recipes:
        # Fail before the photo question: photos are not the problem. Failing leaves the
        # book's stored recipes as they were.
        raise ValueError(
            f"All {rejected} extracted recipes were rejected: none is supported by the book text"
        )
    return {}


def await_human_decision(state: ExtractionState) -> dict:
    if state.get("human_response"):
        logger.info(f"Resuming with existing human response: {state['human_response']}")
        return {}

    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        run.status = TaskStatus.REVIEW
        session.commit()

    logger.info("Awaiting human decision on image availability")

    response = interrupt(
        {
            "question": REVIEW_QUESTION,
            "book_id": state["book_id"],
            "report_id": state["report_id"],
        }
    )

    logger.info(f"Received human response: {response}")

    return {"human_response": response}


def resolve_images(state: ExtractionState) -> dict:
    epub_path = Path(state["epub_path"])
    raw_recipes = state.get("raw_recipes", [])

    with SessionLocal() as session:
        book = session.get(Book, uuid.UUID(state["book_id"]))
        if book is None:
            raise ValueError(f"Book {state['book_id']} not found")
        author = book.author
        book_title = book.title

    logger.info("Resolving image paths in EPUB")

    image_path_lookup = build_image_path_lookup(epub_path)

    images_attempted = 0
    images_resolved = 0

    for order, recipe_dict in enumerate(raw_recipes, start=1):
        recipe_dict["bookOrder"] = order
        recipe_dict["author"] = author
        recipe_dict["bookTitle"] = book_title

        original_image = recipe_dict.get("image")
        if original_image:
            images_attempted += 1

        recipe_dict["image"] = resolve_image_path_in_epub(original_image, image_path_lookup)

        if recipe_dict["image"]:
            images_resolved += 1

    decorative = find_decorative_images(epub_path, [r["image"] for r in raw_recipes if r["image"]])
    images_rejected = 0
    for recipe_dict in raw_recipes:
        if recipe_dict["image"] in decorative:
            recipe_dict["image"] = None
            images_rejected += 1

    logger.info(
        f"Image resolution: {images_resolved}/{images_attempted} images successfully resolved, "
        f"{images_rejected} rejected as decorative"
    )

    return {"raw_recipes": raw_recipes}


def finalise(state: ExtractionState) -> dict:
    raw_recipes = state.get("raw_recipes", [])

    with SessionLocal() as session:
        run = _load_run(session, state["report_id"])
        rejected = run.detail.get("recipes_rejected", 0)
        if rejected > len(raw_recipes):
            message = (
                f"Rejected {rejected} extracted recipes that the book text does not support, "
                f"more than the {len(raw_recipes)} kept. Check this book."
            )
            logger.warning(message)
            run.errors = [*run.errors, message]
        run.recipes_found = len(raw_recipes)
        run.completed_at = datetime.now(UTC)
        run.status = TaskStatus.DONE
        session.commit()

    logger.info(f"Extraction complete: {len(raw_recipes)} recipes found")

    return {}


def route_post_analyse(state: ExtractionState) -> str:
    extraction_type = state.get("extraction_type")
    if extraction_type == "block":
        return "extract_block"
    return "extract_file"


def route_post_validate(state: ExtractionState) -> str:
    if state.get("pdf_path"):
        return "finalise"
    raw_recipes = state.get("raw_recipes", [])
    has_image_paths = any(r.get("image") for r in raw_recipes)

    if has_image_paths:
        return "resolve_images"

    already_tried = state.get("already_tried", [])
    if "block" not in already_tried:
        return "await_human"

    return "resolve_images"


def route_post_human(state: ExtractionState) -> str:
    response = state.get("human_response")

    if response == "has_images":
        return "extract_block"
    return "resolve_images"


def route_post_resolve(state: ExtractionState) -> str:
    raw_recipes = state.get("raw_recipes", [])
    has_resolved_images = any(r.get("image") for r in raw_recipes)

    if has_resolved_images:
        return "finalise"

    if state.get("human_response"):
        return "finalise"

    already_tried = state.get("already_tried", [])
    if "block" not in already_tried:
        return "await_human"

    return "finalise"


@lru_cache(maxsize=1)
def get_extraction_graph():
    """Build and compile the extraction workflow, lazily, with a SQLite checkpointer
    pointed at the application database. Cached so the connection and compiled graph
    are reused; importing this module does not touch the database."""
    conn = sqlite3.connect(str(settings.db_path), check_same_thread=False)
    configure_sqlite_connection(conn)
    checkpointer = SqliteSaver(conn)

    workflow = StateGraph(ExtractionState)  # ty: ignore[invalid-argument-type]

    workflow.set_conditional_entry_point(route_on_format)

    workflow.add_node("analyse_epub", analyse_epub)
    workflow.add_conditional_edges("analyse_epub", route_post_analyse)

    workflow.add_node("ocr_pdf", ocr_pdf)
    workflow.add_edge("ocr_pdf", "extract_pdf")

    workflow.add_node("extract_pdf", extract_pdf)
    workflow.add_edge("extract_pdf", "validate")

    workflow.add_node("extract_file", extract_file)
    workflow.add_edge("extract_file", "validate")

    workflow.add_node("extract_block", extract_block)
    workflow.add_edge("extract_block", "validate")

    workflow.add_node("validate", validate)
    workflow.add_conditional_edges("validate", route_post_validate)

    workflow.add_node("await_human", await_human_decision)
    workflow.add_conditional_edges("await_human", route_post_human)

    workflow.add_node("resolve_images", resolve_images)
    workflow.add_conditional_edges("resolve_images", route_post_resolve)

    workflow.add_node("finalise", finalise)
    workflow.add_edge("finalise", END)

    return workflow.compile(checkpointer=checkpointer)
