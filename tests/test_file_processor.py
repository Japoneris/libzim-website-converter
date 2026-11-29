"""Tests for HTML path rewriting, asset discovery and file processing."""

import builtins
import logging
from pathlib import Path
from types import SimpleNamespace

from converter import file_processor
from converter.file_processor import (
    cleanup_unreferenced,
    find_referenced_assets,
    process_dry_run,
    process_files,
    process_html_content,
)


def _site(tmp_path: Path) -> Path:
    (tmp_path / "about").mkdir()
    (tmp_path / "about" / "index.html").write_text("ok", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "page.html").write_text("ok", encoding="utf-8")
    return tmp_path


def _write(root: Path, relpath: str, text: str) -> Path:
    path = root / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _args(**overrides):
    values = dict(
        no_progress=True,
        quiet=False,
        verbose=False,
        optimize_images=False,
        max_image_width=1920,
        image_quality=85,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class _Creator:
    def __init__(self):
        self.items = []

    def add_item(self, item):
        self.items.append(item)


def test_absolute_link_to_existing_index_is_rewritten(tmp_path):
    root = _site(tmp_path)
    warnings = []
    out = process_html_content(
        '<a href="/about/">About</a>', 0, root / "index.html", root, warnings, "index.html"
    )
    assert out == '<a href="about/index.html">About</a>'
    assert warnings == []


def test_missing_index_warns_once_and_keeps_valid_html(tmp_path):
    root = _site(tmp_path)
    warnings = []
    out = process_html_content(
        '<a href="/missing/">A</a><a href="/missing/">B</a>',
        0, root / "index.html", root, warnings, "index.html",
    )
    assert out == '<a href="missing/">A</a><a href="missing/">B</a>'
    assert warnings == ["index.html -> Link 'missing/' has no index.html"]


def test_relative_link_at_depth_one_resolves_against_file_directory(tmp_path):
    root = _site(tmp_path)
    warnings = []
    out = process_html_content(
        '<a href="../about/">Up</a>', 1, root / "sub" / "page.html",
        root, warnings, "sub/page.html",
    )
    assert out == '<a href="../about/index.html">Up</a>'
    assert warnings == []


def test_css_url_at_depth_two_is_prefixed(tmp_path):
    root = _site(tmp_path)
    warnings = []
    out = process_html_content(
        '<link rel="stylesheet" href="/style.css">', 2,
        root / "a" / "b" / "page.html", root, warnings, "a/b/page.html",
    )
    assert out == '<link rel="stylesheet" href="../../style.css">'


def test_find_referenced_assets_collects_html_and_css_references(tmp_path):
    _write(
        tmp_path,
        "index.html",
        '<link href="/css/style.css" rel="stylesheet">'
        '<script src="js/app.js"></script>'
        '<video poster="img/poster.jpg"></video>'
        '<img data-src="img/lazy.png">'
        '<img srcset="img/a.png 1x, img/b.png 2x">'
        '<a href="https://cdn.example.com/x.png">external</a>'
        '<a href="#local">anchor</a>'
        '<a href="/about/">about</a>',
    )
    _write(tmp_path, "css/style.css", 'body { background: url("../img/bg.png"); }')
    _write(tmp_path, "notes.txt", 'url("img/ignored.png")')

    referenced = find_referenced_assets([p for p in tmp_path.rglob("*") if p.is_file()], tmp_path)

    assert {
        "css/style.css",
        "js/app.js",
        "img/poster.jpg",
        "img/lazy.png",
        "img/a.png",
        "img/b.png",
        "img/bg.png",
        "about",
        "about/index.html",
    } <= referenced
    assert not any(
        ref.startswith(("https:", "#", "data:")) or "ignored.png" in ref for ref in referenced
    )


def test_find_referenced_assets_skips_unreadable_and_outside_paths(tmp_path, monkeypatch):
    index = _write(tmp_path, "index.html", '<img src="../outside.png"><link href="/bad.css">')
    unreadable_css = _write(tmp_path, "bad.css", 'url("img/from-css.png")')
    real_read_text = Path.read_text

    def failing_read_text(self, *args, **kwargs):
        if self.name == "bad.css":
            raise OSError("unreadable")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failing_read_text)

    assert find_referenced_assets([index, unreadable_css], tmp_path) == {"bad.css"}


def test_cleanup_unreferenced_keeps_html_css_and_referenced_assets(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger="test.cleanup")
    index = _write(tmp_path, "index.html", '<img src="img/keep.png">')
    style = _write(tmp_path, "style.css", "body {}")
    keep = _write(tmp_path, "img/keep.png", "keep")
    unused = _write(tmp_path, "img/unused.png", "unused")
    script = _write(tmp_path, "app.js", "script")
    all_files = [index, style, keep, unused, script]

    filtered, removed = cleanup_unreferenced(all_files, tmp_path, logging.getLogger("test.cleanup"))

    assert filtered == [index, style, keep]
    assert removed == 2
    assert "removing 2 unreferenced assets" in caplog.text
    assert "Unreferenced: img/unused.png" in caplog.text
    assert "Unreferenced: app.js" in caplog.text


def test_cleanup_unreferenced_without_removals_stays_quiet(tmp_path, caplog):
    index = _write(tmp_path, "index.html", "<p>ok</p>")
    caplog.set_level(logging.INFO, logger="test.cleanup")

    filtered, removed = cleanup_unreferenced([index], tmp_path, logging.getLogger("test.cleanup"))

    assert filtered == [index]
    assert removed == 0
    assert "removing" not in caplog.text


def test_process_dry_run_flags_unknown_extension_and_missing_index(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    index = _write(tmp_path, "index.html", '<a href="/missing/">x</a>')
    unknown_ext = _write(tmp_path, "file.xyz", "x")
    unknown, missing, errors = [], [], []

    result = process_dry_run(
        [index, unknown_ext], tmp_path, _args(verbose=True), unknown, missing, errors
    )

    assert result == (0, 0)
    assert unknown == ["xyz"]
    assert missing == ["index.html -> Link '/missing/' has no index.html"]
    assert errors == []
    assert "Analyzing: index.html" in caplog.text


def test_process_dry_run_counts_optimized_images(tmp_path, monkeypatch):
    image = _write(tmp_path, "photo.png", "image")
    monkeypatch.setattr(
        file_processor, "optimize_image", lambda *args: (b"smaller", 1000, 400)
    )
    args = _args(optimize_images=True)

    assert process_dry_run([image], tmp_path, args, [], [], []) == (1, 600)

    monkeypatch.setattr(file_processor, "optimize_image", lambda *args: None)
    assert process_dry_run([image], tmp_path, args, [], [], []) == (0, 0)


def test_process_dry_run_records_file_errors(tmp_path):
    (tmp_path / "index.html").mkdir()  # open() raises IsADirectoryError
    errors = []

    result = process_dry_run([tmp_path / "index.html"], tmp_path, _args(), [], [], errors)

    assert result == (0, 0)
    assert errors == ["index.html (IsADirectoryError)"]


def test_process_dry_run_can_show_a_progress_bar(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(file_processor, "TQDM_AVAILABLE", True)
    monkeypatch.setattr(
        file_processor, "tqdm", lambda files, **kwargs: seen.append(kwargs) or files
    )
    index = _write(tmp_path, "index.html", "<p>ok</p>")

    process_dry_run([index], tmp_path, _args(no_progress=False), [], [], [])

    assert seen == [{"desc": "Analyzing", "unit": "file"}]


def test_process_files_adds_known_mime_types_as_file_items(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    guide = _write(tmp_path, "docs/guide.pdf", "%PDF")
    creator = _Creator()

    result = process_files(creator, [guide], tmp_path, _args(verbose=True), [], [], [])

    assert result == (0, 0)
    assert len(creator.items) == 1
    item = creator.items[0]
    assert (item.get_title(), item.get_path()) == ("guide", "docs/guide.pdf")
    assert item.get_mimetype() == "application/pdf"
    assert item.fpath == str(guide)
    assert item.content == ""
    assert "Depth: 1 \tdocs/guide.pdf" in caplog.text


def test_process_files_rewrites_html_links_and_external_urls(tmp_path):
    _site(tmp_path)
    index = _write(tmp_path, "index.html", '<a href="/about/"><img src="EXTERNAL"></a>')
    nested = _write(tmp_path, "sub/page.html", '<a href="/about/">Up</a>')
    mapping = {"EXTERNAL": "_external/cdn.example.com/logo.png"}
    creator = _Creator()

    process_files(creator, [index, nested], tmp_path, _args(), [], [], [], mapping)

    assert 'href="about/index.html"' in creator.items[0].content
    assert '_external/cdn.example.com/logo.png' in creator.items[0].content
    assert 'href="../about/index.html"' in creator.items[1].content


def test_process_files_rewrites_css_and_falls_back_when_rewrite_fails(tmp_path, monkeypatch, caplog):
    good = _write(tmp_path, "good.css", 'url("EXTERNAL")')
    bad = _write(tmp_path, "bad.css", "broken css")
    mapping = {"EXTERNAL": "_external/cdn.example.com/bg.png"}

    def fake_replace(content, url_mapping, depth):
        if "broken" in content:
            raise ValueError("bad css")
        return content.replace("EXTERNAL", "../" * depth + url_mapping["EXTERNAL"])

    monkeypatch.setattr(file_processor, "replace_external_urls", fake_replace)
    creator = _Creator()

    process_files(
        creator, [good, bad], tmp_path, _args(), [], [], [], mapping
    )

    assert creator.items[0].content == 'url("_external/cdn.example.com/bg.png")'
    assert creator.items[0].fpath is None
    assert creator.items[1].content == ""
    assert creator.items[1].fpath == str(bad)
    assert "CSS rewrite failed for bad.css" in caplog.text


def test_process_files_uses_optimized_image_data_when_available(tmp_path, monkeypatch):
    image = _write(tmp_path, "photo.png", "image")
    monkeypatch.setattr(
        file_processor, "optimize_image", lambda *args: (b"optimized", 1000, 400)
    )
    creator = _Creator()

    result = process_files(
        creator, [image], tmp_path, _args(optimize_images=True, verbose=True), [], [], []
    )

    assert result == (1, 600)
    assert creator.items[0].content == b"optimized"
    assert creator.items[0].fpath is None

    monkeypatch.setattr(file_processor, "optimize_image", lambda *args: None)
    creator = _Creator()
    result = process_files(creator, [image], tmp_path, _args(optimize_images=True), [], [], [])

    assert result == (0, 0)
    assert creator.items[0].fpath == str(image)


def test_process_files_flags_unknown_extensions(tmp_path):
    unknown_file = _write(tmp_path, "file.xyz", "x")
    creator = _Creator()
    unknown = []

    process_files(creator, [unknown_file], tmp_path, _args(), unknown, [], [])

    assert unknown == ["xyz"]
    assert creator.items[0].fpath == str(unknown_file)
    assert creator.items[0].get_mimetype() == "text/html"


def test_process_files_records_permission_and_encoding_errors(tmp_path, monkeypatch):
    index = _write(tmp_path, "index.html", "<p>ok</p>")
    denied = _write(tmp_path, "denied.html", "no access")
    ugly = _write(tmp_path, "ugly.html", "bad bytes")
    real_open = builtins.open

    def fake_open(file, *args, **kwargs):
        name = Path(file).name
        if name == "denied.html":
            raise PermissionError("denied")
        if name == "ugly.html":
            raise UnicodeDecodeError("utf-8", b"", 0, 1, "invalid byte")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)
    errors = []

    process_files(_Creator(), [index, denied, ugly], tmp_path, _args(), [], [], errors)

    assert errors == ["denied.html (Permission denied)", "ugly.html (Encoding error)"]


def test_process_files_records_unexpected_item_errors(tmp_path, monkeypatch):
    script = _write(tmp_path, "app.js", "script")

    def broken_item(**kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(file_processor, "MyItem", broken_item)
    errors = []

    process_files(_Creator(), [script], tmp_path, _args(), [], [], errors)

    assert errors == ["app.js (RuntimeError)"]


def test_process_files_can_show_a_progress_bar(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(file_processor, "TQDM_AVAILABLE", True)
    monkeypatch.setattr(
        file_processor, "tqdm", lambda files, **kwargs: seen.append(kwargs) or files
    )
    index = _write(tmp_path, "index.html", "<p>ok</p>")

    process_files(_Creator(), [index], tmp_path, _args(no_progress=False), [], [], [])

    assert seen == [{"desc": "Processing", "unit": "file"}]
