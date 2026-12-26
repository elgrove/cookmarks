import zipfile
from pathlib import Path

import pytest

from app.services.epub import get_chapterlike_files_from_epub

CONTAINER_XML = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
"""

DEFAULT_NS_OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="c1" href="chapter01.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter02.xhtml" media-type="application/xhtml+xml"/>
    <item id="img" href="cover.jpg" media-type="image/jpeg"/>
  </manifest>
  <spine>
    <itemref idref="nav"/>
    <itemref idref="c1"/>
    <itemref idref="c2"/>
  </spine>
</package>
"""

PREFIXED_NS_OPF = """<?xml version="1.0"?>
<opf:package xmlns:opf="http://www.idpf.org/2007/opf"
             xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0">
  <opf:manifest>
    <opf:item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <opf:item id="c1" href="chapter01.xhtml" media-type="application/xhtml+xml"/>
    <opf:item id="c2" href="chapter02.xhtml" media-type="application/xhtml+xml"/>
    <opf:item id="img" href="cover.jpg" media-type="image/jpeg"/>
  </opf:manifest>
  <opf:spine>
    <opf:itemref idref="nav"/>
    <opf:itemref idref="c1"/>
    <opf:itemref idref="c2"/>
  </opf:spine>
</opf:package>
"""

NO_NS_OPF = """<?xml version="1.0"?>
<package version="2.0">
  <manifest>
    <item id="c1" href="chapter01.xhtml" media-type="application/xhtml+xml"/>
    <item id="c2" href="chapter02.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="c1"/>
    <itemref idref="c2"/>
  </spine>
</package>
"""


def _write_epub(path: Path, opf: str) -> Path:
    with zipfile.ZipFile(path, "w") as epub:
        epub.writestr("mimetype", "application/epub+zip")
        epub.writestr("META-INF/container.xml", CONTAINER_XML)
        epub.writestr("OEBPS/content.opf", opf)
        for name in ("nav.xhtml", "chapter01.xhtml", "chapter02.xhtml"):
            epub.writestr(f"OEBPS/{name}", "<html/>")
    return path


@pytest.mark.parametrize(
    "opf", [DEFAULT_NS_OPF, PREFIXED_NS_OPF, NO_NS_OPF], ids=["default-ns", "prefixed-ns", "no-ns"]
)
def test_reads_the_spine_however_the_opf_declares_its_namespace(tmp_path: Path, opf: str) -> None:
    epub = _write_epub(tmp_path / "book.epub", opf)

    assert get_chapterlike_files_from_epub(epub) == [
        "OEBPS/chapter01.xhtml",
        "OEBPS/chapter02.xhtml",
    ]


def test_corrupt_epub_reads_as_no_chapters(tmp_path: Path) -> None:
    not_a_zip = tmp_path / "book.epub"
    not_a_zip.write_bytes(b"BOOKMOBI not a zip at all")

    assert get_chapterlike_files_from_epub(not_a_zip) == []


def test_one_recipe_per_file_book_is_not_pruned_to_its_essay_chapters(tmp_path: Path) -> None:
    """American Sfoglino shape: prose chapters match the name whitelist, the recipe
    files that carry the actual recipes do not."""
    names = (
        [f"{i:02d}-chapter{i:02d}.xhtml" for i in range(1, 35)]
        + [f"{i}-recipe{i}.xhtml" for i in range(35, 103)]
        + ["toc.xhtml"]
    )
    items = "\n".join(
        f'<item id="i{n}" href="{name}" media-type="application/xhtml+xml"/>'
        for n, name in enumerate(names)
    )
    refs = "\n".join(f'<itemref idref="i{n}"/>' for n in range(len(names)))
    opf = '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    opf += f"<manifest>{items}</manifest><spine>{refs}</spine></package>"

    epub_path = tmp_path / "book.epub"
    with zipfile.ZipFile(epub_path, "w") as epub:
        epub.writestr("META-INF/container.xml", CONTAINER_XML)
        epub.writestr("OEBPS/content.opf", opf)
        for name in names:
            epub.writestr(f"OEBPS/{name}", "<html/>")

    selected = get_chapterlike_files_from_epub(epub_path)

    assert "OEBPS/35-recipe35.xhtml" in selected
    assert len(selected) == len(names) - 1


def test_skips_files_labelled_as_an_index(tmp_path: Path) -> None:
    pages = {
        "index_split_001.html": "<h1>Soups</h1><p>Leek soup</p>",
        "index_split_002.html": "<h1>The index card box</h1><p>A story</p>",
        "index_split_003.html": "<p>leeks 4</p>",
        "part4.html": "<h2><b>Recipe Index</b></h2><p>leeks 4</p>",
        "part5.html": '<section epub:type="index"><p>leeks 4</p></section>',
        "30_Index.html": "<p>leeks 4</p>",
        "part7.html": "<h1>Breads</h1><p>Soda bread</p>",
    }
    items = "".join(
        f'<item id="i{n}" href="{name}" media-type="application/xhtml+xml"/>'
        for n, name in enumerate(pages)
    )
    refs = "".join(f'<itemref idref="i{n}"/>' for n in range(len(pages)))
    # part7 holds a chapter and an index, so its label in the contents must not drop it.
    points = "".join(
        f"<navPoint><navLabel><text>{label}</text></navLabel><content src='{src}'/></navPoint>"
        for label, src in [
            ("Soups", "index_split_001.html"),
            ("INDEX", "index_split_003.html"),
            ("Breads", "part7.html"),
            ("Index", "part7.html#index"),
        ]
    )
    path = tmp_path / "book.epub"
    with zipfile.ZipFile(path, "w") as epub:
        epub.writestr("META-INF/container.xml", CONTAINER_XML)
        epub.writestr(
            "OEBPS/content.opf",
            f"<package><manifest>{items}</manifest><spine>{refs}</spine></package>",
        )
        epub.writestr("OEBPS/toc.ncx", f"<ncx><navMap>{points}</navMap></ncx>")
        for name, page in pages.items():
            epub.writestr(f"OEBPS/{name}", f"<html><body>{page}</body></html>")

    assert get_chapterlike_files_from_epub(path) == [
        "OEBPS/index_split_001.html",
        "OEBPS/index_split_002.html",
        "OEBPS/part7.html",
    ]
