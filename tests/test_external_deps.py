"""Tests for external URL discovery, download and rewriting."""

import hashlib
import logging
from pathlib import Path

import pytest

from converter import external_deps


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_find_external_urls_ignores_navigation_links():
    content = """<script src="https://cdn.example.com/app.js"></script>
<link rel="stylesheet" href="//cdn.example.com/site.css">
<style>body { background: url("https://img.example.com/bg.png"); }</style>
@import "https://cdn.example.com/fonts.css";
<a href="https://outside.example.com/page">Navigation</a>"""

    assert external_deps.find_external_urls(content) == {
        "https://cdn.example.com/app.js",
        "//cdn.example.com/site.css",
        "https://img.example.com/bg.png",
        "https://cdn.example.com/fonts.css",
    }


def test_find_relative_urls_in_css_excludes_absolute_and_data_uris():
    content = (
        'url(../fonts/a.woff2) url("#icon") url(data:image/png;base64,AA)'
        ' url(https://cdn.example.com/x.png) url(//cdn.example.com/y.png)'
    )

    assert external_deps.find_relative_urls_in_css(content) == {"../fonts/a.woff2", "#icon"}


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("//cdn.example.com/a@2x.js", "_external/cdn.example.com/a_2x.js"),
        ("https://example.com/dir/", "_external/example.com/dir/index"),
        ("https://example.com/a%20b.png", "_external/example.com/a b.png"),
        (
            "https://example.com/style.css?v=1",
            f"_external/example.com/style_q_{hashlib.md5(b'v=1').hexdigest()[:8]}.css",
        ),
        (
            "https://example.com/api/font?v=2",
            f"_external/example.com/api/font_q_{hashlib.md5(b'v=2').hexdigest()[:8]}.css",
        ),
        (
            "https://example.com/script.js?v=2",
            f"_external/example.com/script_q_{hashlib.md5(b'v=2').hexdigest()[:8]}.js",
        ),
    ],
)
def test_url_to_local_path(url, expected):
    assert external_deps.url_to_local_path(url) == expected


def test_download_resource_skips_an_existing_non_empty_file(tmp_path, monkeypatch):
    dest = tmp_path / "cached.js"
    dest.write_bytes(b"cached")

    def unexpected_download(*args, **kwargs):
        raise AssertionError("an existing file must not be downloaded again")

    monkeypatch.setattr(external_deps.urllib.request, "urlopen", unexpected_download)

    assert external_deps.download_resource("https://cdn.example.com/app.js", dest) is True
    assert dest.read_bytes() == b"cached"


def test_download_resource_writes_the_response_with_a_browser_user_agent(tmp_path, monkeypatch):
    calls = []

    def fake_urlopen(req, timeout=None, context=None):
        calls.append((req, timeout, context))
        return _FakeResponse(b"downloaded")

    monkeypatch.setattr(external_deps.urllib.request, "urlopen", fake_urlopen)
    dest = tmp_path / "nested" / "app.js"

    assert external_deps.download_resource("//cdn.example.com/app.js", dest) is True
    assert dest.read_bytes() == b"downloaded"
    assert calls[0][0].full_url == "https://cdn.example.com/app.js"
    assert calls[0][0].get_header("User-agent") == (
        "Mozilla/5.0 (X11; Linux x86_64; rv:109.0) Gecko/20100101 Firefox/115.0"
    )
    assert calls[0][1] == 30
    assert calls[0][2] is not None


def test_download_resource_returns_false_on_network_failure(tmp_path, monkeypatch, caplog):
    def failing_urlopen(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(external_deps.urllib.request, "urlopen", failing_urlopen)
    dest = tmp_path / "app.js"

    assert external_deps.download_resource("https://cdn.example.com/app.js", dest) is False
    assert not dest.exists()
    assert "Failed to download https://cdn.example.com/app.js" in caplog.text


def test_replace_external_urls_rewrites_longest_url_first():
    mapping = {
        "https://cdn.example.com/x": "_external/cdn.example.com/x",
        "https://cdn.example.com/x/y": "_external/cdn.example.com/x/y",
    }

    result = external_deps.replace_external_urls(
        "a https://cdn.example.com/x/y b https://cdn.example.com/x", mapping, 1
    )

    assert result == "a ../_external/cdn.example.com/x/y b ../_external/cdn.example.com/x"


def test_replace_external_urls_with_empty_mapping_leaves_content_unchanged():
    content = '<img src="https://cdn.example.com/logo.png">'

    assert external_deps.replace_external_urls(content, {}, 2) == content


def test_resolve_external_dependencies_returns_empty_mapping_without_urls(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    (tmp_path / "index.html").write_text("<p>no external resources</p>", encoding="utf-8")
    monkeypatch.setattr(
        external_deps,
        "download_resource",
        lambda *args, **kwargs: pytest.fail("nothing should be downloaded"),
    )

    result = external_deps.resolve_external_dependencies(tmp_path, logging.getLogger("test"))

    assert result == {}
    assert "No external dependencies found." in caplog.text


def test_resolve_external_dependencies_downloads_nested_css_resources(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    (tmp_path / "index.html").write_text(
        '<link href="https://cdn.example.com/main.css">'
        '<img src="//cdn.example.com/logo.png">',
        encoding="utf-8",
    )
    (tmp_path / "_external").mkdir()
    (tmp_path / "_external" / "stale.css").write_text(
        'url("https://stale.example.com/ignored.png")', encoding="utf-8"
    )
    (tmp_path / "broken.css").mkdir()  # glob sees it, but it cannot be read

    resources = {
        "https://cdn.example.com/main.css": (
            b'@import "https://fonts.example.com/fonts.css";'
            b' body { background: url("../icons/badge.png"); }'
        ),
        "//cdn.example.com/logo.png": b"logo",
        "https://fonts.example.com/fonts.css": b"fonts",
        "https://cdn.example.com/icons/badge.png": b"badge",
    }

    def fake_download(url, dest):
        payload = resources.get(url)
        if payload is None:
            return False
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        return True

    monkeypatch.setattr(external_deps, "download_resource", fake_download)
    monkeypatch.setattr(external_deps, "TQDM_AVAILABLE", False)

    mapping = external_deps.resolve_external_dependencies(tmp_path, logging.getLogger("test"))

    # Relative css url() references are downloaded but deliberately not mapped:
    # _external/ preserves the directory structure, so they keep resolving locally.
    assert set(mapping) == (
        set(resources)
        - {"https://cdn.example.com/icons/badge.png"}
        | {
            "https://cdn.example.com/logo.png",
            "//cdn.example.com/main.css",
            "//fonts.example.com/fonts.css",
        }
    )
    assert mapping["https://cdn.example.com/main.css"] == "_external/cdn.example.com/main.css"
    assert mapping["//cdn.example.com/logo.png"] == "_external/cdn.example.com/logo.png"
    assert (tmp_path / "_external/cdn.example.com/icons/badge.png").read_bytes() == b"badge"
    assert "https://stale.example.com/ignored.png" not in mapping
    assert "Failed to scan" in caplog.text
    assert "Resolved" in caplog.text


def test_resolve_external_dependencies_skips_failed_downloads(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    (tmp_path / "index.html").write_text('<img src="https://cdn.example.com/offline.png">', encoding="utf-8")
    monkeypatch.setattr(external_deps, "download_resource", lambda url, dest: False)
    monkeypatch.setattr(external_deps, "TQDM_AVAILABLE", False)

    mapping = external_deps.resolve_external_dependencies(tmp_path, logging.getLogger("test"))

    assert mapping == {}
    assert "Resolved 0 external dependencies." in caplog.text


def test_resolve_external_dependencies_handles_nested_css_edge_cases(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    (tmp_path / "index.html").write_text(
        '<link href="https://cdn.example.com/main.css">', encoding="utf-8"
    )

    class _Progress:
        def __init__(self):
            self.updates = 0
            self.closed = False

        def update(self, count=1):
            self.updates += count

        def close(self):
            self.closed = True

    progress = _Progress()
    monkeypatch.setattr(external_deps, "TQDM_AVAILABLE", True)
    monkeypatch.setattr(
        external_deps,
        "tqdm",
        lambda iterable=None, **kwargs: progress
        if kwargs.get("desc") == "Resolving nested CSS"
        else iterable,
    )

    payloads = {
        "https://cdn.example.com/main.css": (
            b'@import "https://cdn.example.com/main.css";'
            b'url("https://cdn.example.com/extra.png");'
            b'url("../nested/deep.css");'
            b'url("https://cdn.example.com/missing.css");'
            b'url("https://cdn.example.com/unreadable.css");'
        ),
        "https://cdn.example.com/extra.png": b"extra",
        "https://cdn.example.com/unreadable.css": b"unreadable",
        "https://cdn.example.com/nested/deep.css": b'url("../fonts/tiny.woff2");',
        "https://cdn.example.com/fonts/tiny.woff2": b"font",
    }

    def fake_download(url, dest):
        if "missing.css" in url:
            return True  # claims success but writes nothing
        if url not in payloads:
            return False
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if "unreadable.css" in url:
            dest.mkdir(exist_ok=True)  # exists, but cannot be opened as a file
        else:
            dest.write_bytes(payloads[url])
        return True

    monkeypatch.setattr(external_deps, "download_resource", fake_download)

    mapping = external_deps.resolve_external_dependencies(tmp_path, logging.getLogger("test"))

    assert mapping["https://cdn.example.com/extra.png"] == "_external/cdn.example.com/extra.png"
    # Relative nested css references are downloaded but not registered in the mapping.
    assert "https://cdn.example.com/nested/deep.css" not in mapping
    assert (tmp_path / "_external/cdn.example.com/nested/deep.css").read_bytes() == (
        b'url("../fonts/tiny.woff2");'
    )
    assert (tmp_path / "_external/cdn.example.com/fonts/tiny.woff2").exists()
    assert progress.updates >= 3
    assert progress.closed is True
    assert "Failed to scan nested CSS" in caplog.text
