"""Tests of the detection of the ODT style multiplication bug."""

import io
import struct
import tracemalloc
import zipfile
from unittest import mock

import pytest

from wopi.tests.odt_files import NAMESPACES, bloated_styles, make_odt, make_styles_xml, make_zip
from wopi.utils.odt_styles import OdtStylesError, analyse_odt_styles


def corrupt_lzma_styles_xml():
    """An archive whose LZMA-compressed styles.xml has invalid compression properties."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_LZMA) as archive:
        archive.writestr("styles.xml", make_styles_xml())
    content = bytearray(buffer.getvalue())
    # After the local header (30 bytes), the name, then the version and size of the
    # LZMA properties (4 bytes): the first byte of the properties.
    content[30 + len("styles.xml") + 4] = 0xFF
    return bytes(content)


def analyse(content, **kwargs):
    """Analyse the styles of an ODT file given as bytes."""
    return analyse_odt_styles(io.BytesIO(content), **kwargs)


def test_analyse_odt_styles_clean_file():
    """Distinct styles are not copies."""
    report = analyse(
        make_odt(
            '<style:style style:name="Standard" style:family="paragraph"/>'
            '<style:style style:name="Heading" style:family="paragraph" '
            'style:parent-style-name="Standard"/>'
        )
    )

    assert report.named_styles == 2
    assert report.copies == 1


def test_analyse_odt_styles_bloated_file():
    """Styles sharing a family and a display name are counted as copies."""
    report = analyse(make_odt(bloated_styles(12) + bloated_styles(3, "P1")))

    assert report.named_styles == 15
    assert report.copies == 12
    assert report.most_copied == "T1 (text)"


def test_analyse_odt_styles_display_name():
    """Copies are grouped by display name, which can differ from the style name."""
    report = analyse(
        make_odt(
            '<style:style style:name="Heading_20_1" style:display-name="Heading 1" '
            'style:family="paragraph"/>'
            '<style:style style:name="Heading_20_1_1" style:display-name="Heading 1" '
            'style:family="paragraph" style:parent-style-name="Heading_20_1"/>'
        )
    )

    assert report.copies == 2
    assert report.most_copied == "Heading 1 (paragraph)"


def test_analyse_odt_styles_same_name_other_family():
    """Styles with the same name in different families are not copies."""
    report = analyse(
        make_odt(
            '<style:style style:name="T1" style:family="text"/>'
            '<style:style style:name="T1" style:family="paragraph"/>'
        )
    )

    assert report.copies == 1


def test_analyse_odt_styles_only_office_styles():
    """
    Only the named style:style of office:styles are counted, with their children,
    whatever the order of the sections.
    """
    report = analyse(
        make_zip(
            {
                "styles.xml": f"<office:document-styles {NAMESPACES}>"
                "<office:automatic-styles>"
                '<style:style style:name="A" style:family="text"/>'
                "</office:automatic-styles>"
                "<office:styles>"
                '<style:style style:family="text"/>'
                '<style:default-style style:family="text"/>'
                '<style:style style:name="Standard"><style:text-properties/>'
                '<style:style style:name="Nested" style:family="text"/>'
                "</style:style>"
                "</office:styles>"
                "<office:automatic-styles>"
                '<style:style style:name="A_1" style:display-name="A" style:family="text"/>'
                '<style:style style:name="A_2" style:display-name="A" style:family="text"/>'
                "</office:automatic-styles>"
                "</office:document-styles>"
            }
        )
    )

    assert report.named_styles == 1
    assert report.most_copied == "Standard (-)"


def test_analyse_odt_styles_memory_does_not_grow_with_nested_content():
    """Elements read are dropped at any depth, also inside a style."""
    nested = "<style:text-properties/>" * 50_000
    content = make_zip(
        {
            "styles.xml": f"<office:document-styles {NAMESPACES}><office:styles>"
            f'<style:style style:name="Standard">{nested}</style:style>'
            "</office:styles></office:document-styles>"
        }
    )

    tracemalloc.start()
    try:
        report = analyse(content)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert report.named_styles == 1
    # Keeping the 50 000 elements would take more than 10 megabytes.
    assert peak < 2 * 1024 * 1024


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(make_odt(), id="empty-office-styles"),
        pytest.param(
            make_zip({"styles.xml": f"<office:document-styles {NAMESPACES}/>"}),
            id="no-office-styles",
        ),
    ],
)
def test_analyse_odt_styles_no_styles(content):
    """A file without named styles is reported as empty."""
    report = analyse(content)

    assert report.named_styles == 0
    assert report.copies == 0
    assert report.most_copied == "-"


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"not a zip file", id="not-a-zip"),
        pytest.param(b"", id="empty"),
        pytest.param(make_zip({"content.xml": "<a/>"}), id="no-styles-xml"),
        pytest.param(make_zip({"styles.xml": "<unclosed>"}), id="invalid-xml"),
        pytest.param(
            make_zip({"styles.xml": '<?xml version="1.0" encoding="not-an-encoding"?><a/>'}),
            id="unknown-encoding",
        ),
        pytest.param(
            make_zip({"styles.xml": '<?xml version="1.0" encoding="UTF-32"?><a/>'}),
            id="multi-byte-encoding",
        ),
        pytest.param(corrupt_lzma_styles_xml(), id="corrupt-lzma"),
        # Entities are what billion laughs attacks use.
        pytest.param(
            make_zip({"styles.xml": '<!DOCTYPE a [<!ENTITY e "lol">]><a>&e;</a>'}),
            id="entities",
        ),
    ],
)
def test_analyse_odt_styles_unreadable(content):
    """A file that is not a readable ODT file raises OdtStylesError."""
    with pytest.raises(OdtStylesError):
        analyse(content)


def test_analyse_odt_styles_styles_xml_too_large():
    """A styles.xml declared larger than the limit is refused before being read."""
    with pytest.raises(OdtStylesError, match="too large"):
        analyse(make_odt(bloated_styles(50)), max_styles_xml_bytes=100)


def test_analyse_odt_styles_lying_declared_size():
    """zipfile reads no more than the declared size: a lying size gives an error, not more data."""
    content = make_zip({"styles.xml": make_styles_xml(bloated_styles(50))})
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        size = archive.getinfo("styles.xml").file_size
    # Declare a smaller uncompressed size in both the local and the central headers.
    content = content.replace(struct.pack("<I", size), struct.pack("<I", 10))

    with pytest.raises(OdtStylesError):
        analyse(content, max_styles_xml_bytes=100)


@pytest.mark.parametrize("error", [EOFError, NotImplementedError])
def test_analyse_odt_styles_zip_read_errors(error):
    """A truncated stream (EOFError) or an unsupported compression raises OdtStylesError."""
    with (
        mock.patch.object(zipfile.ZipExtFile, "read", side_effect=error),
        pytest.raises(OdtStylesError),
    ):
        analyse(make_odt(bloated_styles(2)))
