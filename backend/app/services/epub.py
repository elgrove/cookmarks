import base64
import html
import logging
import os
import posixpath
import random
import re
import zipfile
from pathlib import Path
from urllib.parse import unquote

from lxml import etree  # ty: ignore[unresolved-import]

logger = logging.getLogger(__name__)

SEPARATE_IMAGE_CHAPTERS_THRESHOLD = 150
MANY_RECIPES_PER_FILE_THRESHOLD = 20
IMAGE_MATCHING_SAMPLE_SIZE = 10
CHAPTER_BLOCK_COUNT = 16

# Not a numbered name: "index_split_012.html" or "index_012.html" is any part of a split book.
INDEX_FILE_NAME = re.compile(r"(?:^|[\W\d_])(?:index|idx)(?![\W_]*(?:split|\d))(?:[\W_]|$)", re.I)
INDEX_LABEL = re.compile(r"(?:(?:general|ingredients?|recipes?|subject) )?index\b", re.I)
FIRST_HEADING = re.compile(r"<h[1-3]\b[^>]*>(.*?)</h[1-3]>", re.I | re.S)
EPUB_INDEX_TYPES = {"index", "doc-index"}


def _index_files_from_toc(epub: zipfile.ZipFile) -> set[str]:
    """Files that the EPUB 2 table of contents labels as an index and lists nothing else in."""
    index_files: set[str] = set()
    other_files: set[str] = set()
    for ncx in (name for name in epub.namelist() if name.lower().endswith(".ncx")):
        tree = etree.fromstring(epub.read(ncx), etree.XMLParser(recover=True))
        if tree is None:
            continue
        for point in tree.xpath("//*[local-name()='navPoint']"):
            label = point.xpath("normalize-space(*[local-name()='navLabel'])")
            target = unquote(point.xpath("string(*[local-name()='content']/@src)")).split("#")[0]
            path = posixpath.normpath(posixpath.join(posixpath.dirname(ncx), target))
            (index_files if INDEX_LABEL.match(label) else other_files).add(path)
    return index_files - other_files


def _has_index_type(content: str) -> bool:
    """Whether EPUB types or roles label all the text of a file as an index. An index beside
    other text, or a link to an index, does not count."""
    root = etree.fromstring(content.encode(), etree.HTMLParser(encoding="utf-8"))
    body = root.find("body") if root is not None else None
    if body is None:
        return False
    text = "".join("".join(body.itertext()).split())
    return bool(text) and any(
        EPUB_INDEX_TYPES & set(f"{part.get('epub:type', '')} {part.get('role', '')}".split())
        and "".join("".join(part.itertext()).split()) == text
        for part in body.iter("body", "section", "div")
    )


def _without_index_files(epub: zipfile.ZipFile, files: list[str]) -> list[str]:
    """Drop files labelled as an index by file name, first heading, EPUB type or table of
    contents. An index only lists dish names, which invites the model to invent recipes.
    Labels can be wrong, so if they cover half of the text or more, every file is kept."""
    toc_index_files = _index_files_from_toc(epub)
    names = set(epub.namelist())

    def is_index(path: str) -> bool:
        if path in toc_index_files or INDEX_FILE_NAME.search(os.path.basename(path)):
            return True
        if path not in names:
            return False
        content = epub.read(path).decode("utf-8", errors="ignore")
        heading = FIRST_HEADING.search(content)
        text = html.unescape(re.sub(r"<[^>]+>", "", heading[1])).strip() if heading else ""
        return bool(INDEX_LABEL.match(text)) or ("index" in content and _has_index_type(content))

    def size(paths: list[str]) -> int:
        return sum(epub.getinfo(path).file_size for path in paths if path in names)

    skipped = [path for path in files if is_index(path)]
    # The main file of a book can be called index.html. Real indexes hold under a quarter.
    if not skipped or 2 * size(skipped) >= size(files):
        return files
    logger.info(f"Skipping {len(skipped)} index files: {skipped}")
    return [path for path in files if path not in skipped]


def get_chapterlike_files_from_epub(epub_path: Path) -> list[str]:
    """Resolve the EPUB spine to the subset of XHTML files that look like recipe
    chapters, filtering out navigation/front-matter. Falls back to all non-ignored
    spine files when too few chapter-like names are found."""
    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            container_xml = epub.read("META-INF/container.xml")
            container_tree = etree.fromstring(container_xml)
            opf_path = container_tree.xpath("string(//*[local-name()='rootfile']/@full-path)")

            if not opf_path:
                try:
                    opf_path = next(name for name in epub.namelist() if name.endswith(".opf"))
                except StopIteration:
                    logger.error(f"Could not find OPF file in {epub_path}")
                    return []

            opf_xml = etree.fromstring(epub.read(opf_path))

            # Match on local name: OPFs declare the IDPF namespace as a default, as a
            # prefix (opf:package), or not at all, and a prefixed one matches neither a
            # default-namespaced nor an unprefixed XPath.
            manifest_items = opf_xml.xpath("//*[local-name()='manifest']/*[local-name()='item']")
            spine_refs = opf_xml.xpath(
                "//*[local-name()='spine']/*[local-name()='itemref'][not(@linear) or @linear!='no']"
            )

            manifest = {
                i.get("id"): {
                    "href": i.get("href"),
                    "media": i.get("media-type"),
                    "props": (i.get("properties") or ""),
                }
                for i in manifest_items
            }
            spine_ids = [i.get("idref") for i in spine_refs]

            base = os.path.dirname(opf_path)
            spine_files = [
                os.path.join(base, manifest[sid]["href"])
                for sid in spine_ids
                if manifest.get(sid)
                and manifest[sid]["media"] in ("application/xhtml+xml", "application/x-dtbook+xml")
                and "nav" not in manifest[sid]["props"]
            ]

            chapter_like_pattern = r"p\d+|ch[_-]?\d[\d_-]*|(chapter|part)\d|chapter|part|_?c\d+|recipe\d"
            ignore_pattern = r"(toc|nav|cover|copyright|dedication|acknowledg|appendix)"

            chapter_like_files = [
                f
                for f in spine_files
                if re.search(chapter_like_pattern, os.path.basename(f), re.I)
                and not re.search(ignore_pattern, os.path.basename(f), re.I)
            ]

            if len(chapter_like_files) <= 4:
                logger.warning(
                    f"Too few chapter-like files ({len(chapter_like_files)}) found for "
                    f"{epub_path}, returning all spine files."
                )
                chapter_like_files = [
                    f
                    for f in spine_files
                    if not re.search(ignore_pattern, os.path.basename(f), re.I)
                ]

            try:
                return _without_index_files(epub, chapter_like_files)
            except Exception as e:
                logger.warning(f"Could not look for index files in {epub_path}: {e}")
                return chapter_like_files

    except Exception as e:
        logger.error(f"Error processing {epub_path}: {e}", exc_info=True)
        return []


def extract_image_from_epub(
    epub_path: Path, image_ref: str, opf_base_path: str | None = None
) -> str:
    """Read an image out of the EPUB by its (possibly relative) reference and
    return it as a base64 data URI. Returns "" if the image cannot be located."""
    if not image_ref:
        return ""

    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            if opf_base_path is None:
                container_xml = epub.read("META-INF/container.xml")
                container_tree = etree.fromstring(container_xml)
                opf_path = container_tree.xpath("string(//*[local-name()='rootfile']/@full-path)")
                opf_base_path = os.path.dirname(opf_path)

            image_path = os.path.normpath(os.path.join(opf_base_path, image_ref))
            image_basename = os.path.basename(image_ref)

            try:
                image_data = epub.read(image_path)
            except KeyError:
                possible_paths = [image_ref, image_path]

                for name in epub.namelist():
                    if name.endswith("/" + image_basename) or name == image_basename:
                        possible_paths.append(name)

                for path in possible_paths:
                    try:
                        image_data = epub.read(path)
                        break
                    except KeyError:
                        continue
                else:
                    logger.warning(f"Image not found in EPUB: {image_ref}")
                    return ""

            ext = os.path.splitext(image_ref)[1].lower()
            mime_type = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".gif": "image/gif",
                ".webp": "image/webp",
            }.get(ext, "image/jpeg")

            base64_data = base64.b64encode(image_data).decode("utf-8")
            return f"data:{mime_type};base64,{base64_data}"

    except Exception as e:
        logger.error(f"Error extracting image {image_ref} from {epub_path}: {e}")
        return ""


def has_separate_image_chapters(chapter_files: list[str]) -> bool:
    return len(chapter_files) > SEPARATE_IMAGE_CHAPTERS_THRESHOLD


def get_sample_chapters_content(epub_path: Path, chapter_files: list[str]) -> str:
    """Concatenate a small sample of chapters from the middle 50% of the book, used
    to ask the model whether images can be matched to recipes."""
    total_chapters = len(chapter_files)
    mid_start = int(total_chapters * 0.25)
    mid_end = int(total_chapters * 0.75)
    mid_len = mid_end - mid_start

    if total_chapters <= IMAGE_MATCHING_SAMPLE_SIZE:
        sample_files = chapter_files
    elif mid_len <= IMAGE_MATCHING_SAMPLE_SIZE:
        sample_files = chapter_files[mid_start:mid_end]
    else:
        max_start = mid_len - IMAGE_MATCHING_SAMPLE_SIZE
        start_idx = random.randint(0, max_start) + mid_start
        sample_files = chapter_files[start_idx : start_idx + IMAGE_MATCHING_SAMPLE_SIZE]

    contents = []
    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            for file_path in sample_files:
                try:
                    html_content = epub.read(file_path).decode("utf-8")
                    contents.append(f"--- FILE: {os.path.basename(file_path)} ---\n{html_content}")
                except Exception as e:
                    logger.warning(f"Could not read {file_path}: {e}")
                    continue
    except Exception as e:
        logger.error(f"Error reading sample chapters from {epub_path}: {e}")

    return "\n\n".join(contents)


def split_chapters_into_blocks(chapter_files: list[str]) -> list[list[str]]:
    """Partition chapters into CHAPTER_BLOCK_COUNT overlapping blocks for the
    block extraction strategy (one overlap file between adjacent blocks)."""
    if len(chapter_files) <= CHAPTER_BLOCK_COUNT:
        return [chapter_files]

    block_size = len(chapter_files) // CHAPTER_BLOCK_COUNT
    blocks = []

    for i in range(CHAPTER_BLOCK_COUNT):
        start_idx = i * block_size
        # Last block runs to the end; others overlap their successor by one file.
        is_last = i == CHAPTER_BLOCK_COUNT - 1
        end_idx = len(chapter_files) if is_last else start_idx + block_size + 1
        blocks.append(chapter_files[start_idx:end_idx])

    return blocks


def get_block_content(epub_path: Path, chapter_files: list[str]) -> str:
    contents = []
    try:
        with zipfile.ZipFile(epub_path, "r") as epub:
            for file_path in chapter_files:
                try:
                    html_content = epub.read(file_path).decode("utf-8")
                    contents.append(html_content)
                except Exception as e:
                    logger.warning(f"Could not read {file_path}: {e}")
                    continue
    except Exception as e:
        logger.error(f"Error reading block content from {epub_path}: {e}")

    return "\n\n".join(contents)
