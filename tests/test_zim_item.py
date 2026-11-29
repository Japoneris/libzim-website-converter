"""Tests for the libzim item wrapper."""

from libzim.writer import FileProvider, Hint, StringProvider

from converter.zim_item import MyItem


def test_item_exposes_path_title_and_default_mimetype():
    item = MyItem("Guide", "docs/guide.html", content="body")

    assert item.get_path() == "docs/guide.html"
    assert item.get_title() == "Guide"
    assert item.get_mimetype() == "text/html"


def test_item_uses_the_mimetype_given_by_the_caller():
    item = MyItem("Logo", "logo.png", mimetype="image/png")

    assert item.get_mimetype() == "image/png"


def test_string_content_is_served_by_a_string_provider():
    provider = MyItem("Page", "index.html", content="<p>ok</p>").get_contentprovider()

    assert isinstance(provider, StringProvider)
    assert provider.content == b"<p>ok</p>"
    assert provider.get_size() == len(b"<p>ok</p>")


def test_bytes_content_is_served_as_a_blob():
    provider = MyItem("Image", "logo.png", content=b"\x89PNG", mimetype="image/png").get_contentprovider()

    assert not isinstance(provider, StringProvider)
    assert provider.size() == 4


def test_file_path_content_is_served_by_a_file_provider(tmp_path):
    page = tmp_path / "page.html"
    page.write_bytes(b"hello")
    item = MyItem("Page", "page.html", fpath=str(page))

    provider = item.get_contentprovider()

    assert isinstance(provider, FileProvider)
    assert provider.get_size() == page.stat().st_size


def test_file_path_takes_precedence_over_inline_content(tmp_path):
    page = tmp_path / "page.html"
    page.write_bytes(b"disk")
    item = MyItem("Page", "page.html", content="memory", fpath=str(page))

    assert isinstance(item.get_contentprovider(), FileProvider)


def test_item_is_marked_as_a_front_article():
    assert MyItem("Page", "index.html").get_hints() == {Hint.FRONT_ARTICLE: True}
