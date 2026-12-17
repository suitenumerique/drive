"""
Detect ODT files hit by the OnlyOffice / Euro-Office style multiplication bug.

On each editing session, these editors write the named styles of an ODT file
again as new numbered copies. After enough sessions, styles.xml holds tens of
thousands of styles and the editor no longer opens the file. The mark of the
bug is the number of named styles sharing one family and display name.
"""

import collections
import lzma
import zipfile
import zlib
from dataclasses import dataclass
from xml.etree.ElementTree import ParseError

from defusedxml.ElementTree import iterparse

STYLE_NS = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
OFFICE_STYLES = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}styles"

ODT_MIMETYPES = (
    "application/vnd.oasis.opendocument.text",
    "application/vnd.oasis.opendocument.text-template",
)


class OdtStylesError(Exception):
    """The styles of the file could not be read."""


@dataclass(frozen=True)
class OdtStylesReport:
    """What styles.xml says about the style multiplication bug."""

    named_styles: int
    styles_xml_bytes: int
    copies: int
    most_copied: str


def _count_named_styles(styles_file):
    """Count the named styles of office:styles by (family, display name)."""
    copies = collections.Counter()
    depth = 0
    section = None
    for event, element in iterparse(styles_file, events=("start", "end")):
        if event == "start":
            depth += 1
            if depth == 2:
                section = element
            continue

        depth -= 1
        if depth != 2:
            continue
        # A child of a section of the document (office:styles, office:automatic-styles...)
        name = element.get(STYLE_NS + "name")
        if section.tag == OFFICE_STYLES and element.tag == STYLE_NS + "style" and name:
            family = element.get(STYLE_NS + "family") or "-"
            copies[(family, element.get(STYLE_NS + "display-name") or name)] += 1
        # Drop what was read, so that the memory used does not grow with the file.
        section.clear()
    return copies


def analyse_odt_styles(file, max_styles_xml_bytes=100 * 1024 * 1024):
    """
    Analyse the named styles of an ODT file (a path or a seekable binary file).

    styles.xml is read as a stream, up to max_styles_xml_bytes once uncompressed:
    zipfile never reads more than the declared size. Raises OdtStylesError when
    the file is not a readable ODT file.
    """
    try:
        with zipfile.ZipFile(file) as archive:
            info = archive.getinfo("styles.xml")
            if info.file_size > max_styles_xml_bytes:
                raise OdtStylesError(f"styles.xml is too large ({info.file_size} bytes)")
            with archive.open(info) as styles_file:
                copies = _count_named_styles(styles_file)
    except (
        zipfile.BadZipFile,
        # No styles.xml (KeyError), or an unknown XML encoding.
        LookupError,
        zlib.error,
        lzma.LZMAError,
        EOFError,
        # Also an unsupported compression method (NotImplementedError).
        RuntimeError,
        OSError,
        ParseError,
        # Also the refused XML constructs (DefusedXmlException) and multi-byte encodings.
        ValueError,
    ) as exc:
        raise OdtStylesError(str(exc)) from exc

    if copies:
        (family, name), count = copies.most_common(1)[0]
        most_copied = f"{name} ({family})"
    else:
        count, most_copied = 0, "-"

    return OdtStylesReport(
        named_styles=copies.total(),
        styles_xml_bytes=info.file_size,
        copies=count,
        most_copied=most_copied,
    )
