"""Shared pytest fixtures for ZIM archive tests."""

import io

import pytest
from libzim.writer import Creator, Hint, Item, StringProvider
from PIL import Image


class _TextItem(Item):
    def __init__(self, path, title, content, mimetype="text/html"):
        super().__init__()
        self._path = path
        self._title = title
        self._content = content
        self._mimetype = mimetype

    def get_path(self):
        return self._path

    def get_title(self):
        return self._title

    def get_mimetype(self):
        return self._mimetype

    def get_contentprovider(self):
        return StringProvider(self._content)

    def get_hints(self):
        return {Hint.FRONT_ARTICLE: True}


@pytest.fixture
def make_zim(tmp_path):
    """Build a tiny archive; metadata_language may differ from the indexing language."""

    def _make(metadata_language="eng"):
        path = tmp_path / "site.zim"
        image = io.BytesIO()
        Image.new("RGBA", (48, 48), (10, 20, 30, 255)).save(image, format="PNG")

        with Creator(str(path)).config_indexing(True, "eng") as creator:
            creator.add_item(_TextItem("index.html", "Home", "<h1>Home</h1>"))
            creator.add_item(_TextItem("about.html", "About", "<h1>About</h1>"))
            creator.add_redirection("alias.html", "Alias", "index.html", {})
            creator.add_metadata("Name", "site")
            creator.add_metadata("Title", "Old Title")
            creator.add_metadata("Creator", "Ada")
            creator.add_metadata("Publisher", "Example Press")
            creator.add_metadata("Description", "A sample site")
            creator.add_metadata("Language", metadata_language)
            creator.add_illustration(48, image.getvalue())
            creator.set_mainpath("index.html")
        return path

    return _make


@pytest.fixture
def sample_zim(make_zim):
    return make_zim()
