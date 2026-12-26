import html
import io
import logging
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from app.schemas.extraction import RecipeData

logger = logging.getLogger(__name__)

# Cookbook EPUBs carry page furniture — dietary icons, dingbats, chapter name-plates,
# rules set as images rather than markup — that the extractor happily attaches to a
# recipe. None of it is a dish photo, and all of it is either too small, the wrong
# shape, or repeated across the book.
MIN_SHORT_SIDE = 150
REUSED_SHORT_SIDE = 300
REUSE_LIMIT = 3
MIN_ASPECT_RATIO = 0.25
MAX_ASPECT_RATIO = 4.0
# A multi-panel step strip is a single wide image of numbered method photos, and is
# worth keeping despite its odd shape. Colour is what tells it from the typeset
# recipe title bars and line drawings that share those proportions: the strip is
# full of mid-tone colour, the title bar is black on white.
STRIP_MIN_WIDTH = 400
STRIP_MIN_SHORT_SIDE = 100
STRIP_MAX_ASPECT_RATIO = 6.0
STRIP_MIN_COLOURED_FRACTION = 0.2

# A recipe is kept when at least this share of its distinct words occur together in one
# passage of its source. Replayed over 29,000 past extractions, recipes invented from a
# dish name mostly score below 0.5; recipes the model shortened or reworded score above.
MIN_SOURCE_SUPPORT = 0.5
# Below this many distinct words, a recipe says nothing beyond its name. Copied lines of a
# pronunciation guide are in the source word for word, so support alone cannot catch them.
MIN_EVIDENCE_WORDS = 7
MIN_PASSAGE_WORDS = 100
# Dropped without a space, because books split words with them: drop caps, small caps.
INLINE_TAG = re.compile(r"</?(?:a|b|big|em|font|i|small|span|strong|sub|sup|u)\b[^>]*>", re.I)
HIDDEN_ELEMENT = re.compile(r"<(head|script|style)\b.*?</\1\s*>", re.I | re.S)
TAG = re.compile(r"</?[a-z!?][^>]*>", re.I)
COMMON_WORDS = frozenset(
    "the a an and or of in to with for on at from into it is as by until then if are be your "  # noqa: SIM905
    "you this that them over about each all not out up off".split()
)


def build_image_path_lookup(epub_path: Path) -> dict[str, list[str]]:
    """Index every image in the EPUB by its lowercased basename, so a recipe's
    (often relative) image reference can be resolved to a real archive path."""
    cache: dict[str, list[str]] = {}
    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            for file_path in epub.namelist():
                if file_path.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp")):
                    filename = Path(file_path).name.lower()
                    cache.setdefault(filename, []).append(file_path)
    except Exception as e:
        logger.error(f"Error building image cache for {epub_path}: {e}")
    return cache


def resolve_image_path_in_epub(
    relative_image_path: str | None, image_cache: dict[str, list[str]]
) -> str | None:
    """Map a recipe's image reference to an actual path inside the EPUB, matching
    on basename and disambiguating multiple hits by the relative suffix."""
    if not relative_image_path:
        return None

    filename = Path(relative_image_path).name.lower()
    matches = image_cache.get(filename, [])

    if not matches:
        return None

    if len(matches) == 1:
        return matches[0]

    relative_lower = relative_image_path.lower()
    for match in matches:
        if match.lower().endswith(relative_lower):
            return match

    logger.warning(f"Multiple matches for {filename}, using first: {matches[0]}")
    return matches[0]


def _is_photographic(image: Image.Image) -> bool:
    hsv = image.convert("HSV").resize((32, 32))
    saturation = hsv.getchannel("S").tobytes()
    value = hsv.getchannel("V").tobytes()
    coloured = sum(1 for s, v in zip(saturation, value, strict=True) if s > 45 and 25 < v < 245)
    return coloured / 1024 >= STRIP_MIN_COLOURED_FRACTION


def find_decorative_images(epub_path: Path, members: list[str]) -> set[str]:
    """Of the images attached to a book's recipes, the ones that are page furniture
    rather than dish photos. Unreadable and missing members are rejected too, since
    they would only surface as a broken image. A book whose archive won't open keeps
    every image — a transient read failure must not strip a whole book."""
    if not members:
        return set()
    uses = Counter(members)
    decorative: set[str] = set()
    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            for member, count in uses.items():
                try:
                    with Image.open(io.BytesIO(epub.read(member))) as image:
                        width, height = image.size
                        short_side = min(width, height)
                        ratio = width / height if height else 0.0
                        reused_small = short_side < REUSED_SHORT_SIDE and count >= REUSE_LIMIT
                        odd_shape = (
                            short_side < MIN_SHORT_SIDE
                            or not MIN_ASPECT_RATIO <= ratio <= MAX_ASPECT_RATIO
                        )
                        # Decoding for the colour test is the expensive part, so only
                        # an image already headed for rejection is asked about.
                        rejected = reused_small or (
                            odd_shape
                            and not (
                                width >= STRIP_MIN_WIDTH
                                and short_side >= STRIP_MIN_SHORT_SIDE
                                and ratio <= STRIP_MAX_ASPECT_RATIO
                                and _is_photographic(image)
                            )
                        )
                except (KeyError, OSError, UnidentifiedImageError, ValueError):
                    decorative.add(member)
                    continue
                if rejected:
                    decorative.add(member)
    except (zipfile.BadZipFile, OSError) as e:
        logger.error(f"Cannot screen images in {epub_path}, keeping all: {e}")
        return set()
    return decorative


def source_words(content: str) -> list[str]:
    """The visible words of the HTML or plain text given to the model, in order. Case,
    accents and tags are dropped, and fractions become plain digits."""
    text = TAG.sub(" ", INLINE_TAG.sub("", HIDDEN_ELEMENT.sub(" ", content)))
    text = unicodedata.normalize("NFKD", html.unescape(text)).casefold()
    return re.findall(r"[^\W\d_]+|\d+", re.sub(r"[\u0300-\u036f]", "", text))


def _recipe_words(recipe: RecipeData) -> list[str]:
    lines = [*(line.text for line in recipe.ingredients), *recipe.instructions]
    return source_words(" \n ".join(lines))


def _evidence_words(recipe: RecipeData) -> set[str]:
    """The distinct ingredient and method words that can show a recipe is in its source."""
    return set(_recipe_words(recipe)) - COMMON_WORDS - set(source_words(recipe.name))


def source_support(recipe: RecipeData, source: list[str]) -> float:
    """The share (0 to 1) of a recipe's distinct ingredient and method words that occur
    together in one passage of its source. Words of the dish name do not count: a page
    that only lists dishes holds those too. One passage, because a long chapter holds most
    cooking words somewhere. A recipe too short to judge scores 0."""
    evidence = _evidence_words(recipe)
    if len(evidence) < MIN_EVIDENCE_WORDS:
        return 0.0

    passage_length = max(MIN_PASSAGE_WORDS, 2 * len(_recipe_words(recipe)))
    hits = [(position, word) for position, word in enumerate(source) if word in evidence]
    in_passage: Counter[str] = Counter()
    distinct = best = start = 0
    for position, word in hits:
        distinct += in_passage[word] == 0
        in_passage[word] += 1
        while hits[start][0] <= position - passage_length:
            dropped = hits[start][1]
            in_passage[dropped] -= 1
            distinct -= in_passage[dropped] == 0
            start += 1
        best = max(best, distinct)
    return best / len(evidence)


def deduplicate_recipes_by_title(recipes: list[tuple[RecipeData, float]]) -> list[RecipeData]:
    """Keep one recipe per title, in first-seen position: the version with the most distinct
    words supported by its source. The number of words, not the share, so that a complete
    recipe beats a fragment cut off at the edge of a block or page window. `recipes` pairs
    each recipe with its `source_support`, which breaks ties."""

    def rank(candidate: tuple[RecipeData, float]) -> tuple[int, float]:
        recipe, support = candidate
        return round(support * len(_evidence_words(recipe))), support

    best: dict[str, tuple[RecipeData, float]] = {}
    for candidate in recipes:
        title_key = candidate[0].name.casefold().strip()
        if title_key in best:
            logger.debug(f"Deduplicating recipe: {candidate[0].name}")
        if title_key not in best or rank(candidate) > rank(best[title_key]):
            best[title_key] = candidate
    return [recipe for recipe, _ in best.values()]
