"""Build small synthetic ODT files for the tests."""

import io
import zipfile

NAMESPACES = (
    'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
    'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
    'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
)


def make_zip(entries):
    """Return the bytes of a zip archive holding the given {name: content} entries."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def make_styles_xml(styles=""):
    """Return a styles.xml whose office:styles holds the given XML."""
    return (
        f"<office:document-styles {NAMESPACES}><office:styles>{styles}"
        "</office:styles></office:document-styles>"
    )


def make_odt(styles=""):
    """Return the bytes of an ODT file whose office:styles holds the given XML."""
    return make_zip(
        {
            "mimetype": "application/vnd.oasis.opendocument.text",
            "styles.xml": make_styles_xml(styles),
            "content.xml": f"<office:document-content {NAMESPACES}><office:body><office:text/>"
            "</office:body></office:document-content>",
        }
    )


def bloated_styles(copies, name="T1", family="text"):
    """XML of a style copied `copies` times, each copy parented on the previous one."""
    styles = [
        f'<style:style style:name="{name}" style:family="{family}"/>',
    ]
    for index in range(1, copies):
        parent = name if index == 1 else f"{name}_{index - 1}"
        styles.append(
            f'<style:style style:name="{name}_{index}" style:display-name="{name}" '
            f'style:family="{family}" style:parent-style-name="{parent}"/>'
        )
    return "".join(styles)
