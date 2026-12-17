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
    # The elements being read, from the root: a section of the document
    # (office:styles, office:automatic-styles...) is the second one.
    open_elements = []
    for event, element in iterparse(styles_file, events=("start", "end")):
        if event == "end":
            # Drop what was read, at any depth, so that the memory used does not grow
            # with the file. iterparse reads ahead: siblings parsed after the element
            # stay referenced by their own events.
            open_elements.pop()
            element.clear()
            if open_elements:
                open_elements[-1].clear()
            continue

        # The attributes of an element are known when it starts.
        if (
            len(open_elements) == 2
            and open_elements[1].tag == OFFICE_STYLES
            and element.tag == STYLE_NS + "style"
            and (name := element.get(STYLE_NS + "name"))
        ):
            family = element.get(STYLE_NS + "family") or "-"
            copies[(family, element.get(STYLE_NS + "display-name") or name)] += 1
        open_elements.append(element)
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
