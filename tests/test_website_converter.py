"""Tests for the website_converter CLI entry point."""

import json
import logging
from pathlib import Path

import pytest

import website_converter


def _config(tmp_path, site, **overrides):
    config = {
        "site_path": str(site),
        "name": "my-site",
        "title": "My Site",
        "creator": "Ada",
        "description": "Example site",
        "language": "eng",
        "output_path": str(tmp_path / "out"),
        "icon": str(tmp_path / "absent-icon.png"),
    }
    config.update(overrides)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


class _FakeCreator:
    instances = []

    def __init__(self, path):
        self.path = path
        self.calls = []
        type(self).instances.append(self)

    def config_indexing(self, enabled, language):
        self.calls.append(("config_indexing", enabled, language))
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def set_mainpath(self, main_page):
        self.calls.append(("set_mainpath", main_page))

    def add_illustration(self, size, content):
        self.calls.append(("add_illustration", size))

    def add_metadata(self, name, value):
        self.calls.append(("metadata", name, value))

    def add_item(self, item):
        self.calls.append(("item", item.get_path()))


def test_dry_run_reports_warnings_and_writes_html_report(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(
        '<a href="/missing/"><img src="asset.xyz"></a>', encoding="utf-8"
    )
    (site / "asset.xyz").write_text("asset", encoding="utf-8")
    (site / "unreadable.html").write_text("<p>unreadable</p>", encoding="utf-8")
    config = _config(
        tmp_path,
        site,
        optimize_images=True,
        cleanup=True,
        resolve_external=True,
    )
    real_open = open

    def failing_open(file, *args, **kwargs):
        if Path(file).name == "unreadable.html":
            raise OSError("boom")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", failing_open)
    monkeypatch.setattr(website_converter, "is_pillow_available", lambda: False)
    monkeypatch.setattr(
        website_converter,
        "resolve_external_dependencies",
        lambda load_path, logger: {"https://cdn.example.com/x.js": "_external/cdn.example.com/x.js"},
    )

    website_converter.main([str(config), "--dry-run", "--report", "--verbose"])

    assert (tmp_path / "out" / "conversion_report.html").is_file()
    assert "Dry Run Analysis Complete" in caplog.text
    assert "optimize_images requires Pillow" in caplog.text
    assert "Resolved 1 external dependency URLs" in caplog.text
    assert "After cleanup:" in caplog.text
    assert "no index.html found" in caplog.text
    assert "unreadable.html (OSError)" in caplog.text
    assert "Missing mimetypes for 1 extensions" in caplog.text
    assert "Icon file not found" in caplog.text
    assert "Report saved to:" in caplog.text


def test_dry_run_logs_tqdm_notice_and_image_statistics(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    config = _config(tmp_path, site, optimize_images=True)
    monkeypatch.setattr(website_converter, "TQDM_AVAILABLE", False)
    monkeypatch.setattr(website_converter, "is_pillow_available", lambda: True)
    monkeypatch.setattr(website_converter, "process_dry_run", lambda *args, **kwargs: (2, 2 * 1024 * 1024))

    website_converter.main([str(config), "--dry-run"])

    assert "tqdm not available" in caplog.text
    assert "Optimized 2 images" in caplog.text
    assert "Saved 2.00 MB" in caplog.text


def test_dry_run_report_failure_is_logged(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    config = _config(tmp_path, site)
    monkeypatch.setattr(website_converter, "generate_link_validation_report", lambda *args: None)

    website_converter.main([str(config), "--dry-run"])

    assert "Failed to generate report" in caplog.text


def test_dry_run_without_verbose_shortens_warning_and_error_lists(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text('<a href="/missing/">x</a>', encoding="utf-8")
    (site / "unreadable.html").write_text("<p>x</p>", encoding="utf-8")
    config = _config(tmp_path, site)
    real_open = open

    def failing_open(file, *args, **kwargs):
        if Path(file).name == "unreadable.html":
            raise OSError("boom")
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", failing_open)

    website_converter.main([str(config), "--dry-run"])

    assert "(use --verbose to see all warnings)" in caplog.text
    assert "(use --verbose to see all errors)" in caplog.text
    assert "index.html -> Link '/missing/'" not in caplog.text


def test_normal_mode_builds_archive_with_metadata_and_illustration(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>home</p>", encoding="utf-8")
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"fake png")
    config = _config(tmp_path, site, icon=str(icon))
    _FakeCreator.instances.clear()
    monkeypatch.setattr(website_converter, "Creator", _FakeCreator)

    website_converter.main([str(config)])

    creator = _FakeCreator.instances[0]
    assert creator.path == str(tmp_path / "out" / "my-site.zim")
    assert ("config_indexing", True, "eng") in creator.calls
    assert ("set_mainpath", "index.html") in creator.calls
    assert ("add_illustration", 48) in creator.calls
    assert ("metadata", "Creator", "Ada") in creator.calls
    assert ("item", "index.html") in creator.calls
    assert "ZIM Archive Created Successfully" in caplog.text


def test_archive_warns_about_missing_main_page_and_failed_illustration(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>home</p>", encoding="utf-8")
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"fake png")
    config = _config(tmp_path, site, icon=str(icon), main_page="missing.html")

    class _PartialCreator(_FakeCreator):
        def add_illustration(self, size, content):
            raise RuntimeError("bad icon")

        def add_metadata(self, name, value):
            raise RuntimeError("bad metadata")

    _PartialCreator.instances.clear()
    monkeypatch.setattr(website_converter, "Creator", _PartialCreator)

    website_converter.main([str(config)])

    assert "not found on disk" in caplog.text
    assert "Failed to add illustration: bad icon" in caplog.text
    assert "Failed to add metadata: bad metadata" in caplog.text


def test_archive_passes_illustration_arguments_in_libzim_order(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>home</p>", encoding="utf-8")
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"fake png")
    config = _config(tmp_path, site, icon=str(icon))

    class _StrictCreator(_FakeCreator):
        def add_illustration(self, size, content):
            assert isinstance(size, int), "libzim expects the size first"
            assert isinstance(content, bytes), "libzim expects the PNG bytes second"
            super().add_illustration(size, content)

    monkeypatch.setattr(website_converter, "Creator", _StrictCreator)
    _StrictCreator.instances.clear()

    website_converter.main([str(config)])

    assert ("add_illustration", 48) in _StrictCreator.instances[0].calls


def test_creator_failure_exits_with_error(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>home</p>", encoding="utf-8")
    config = _config(tmp_path, site)

    class _BrokenCreator(_FakeCreator):
        def __enter__(self):
            raise RuntimeError("cannot open")

    monkeypatch.setattr(website_converter, "Creator", _BrokenCreator)

    with pytest.raises(SystemExit) as exc:
        website_converter.main([str(config)])

    assert exc.value.code == 1
    assert "Failed to create ZIM archive: cannot open" in caplog.text


@pytest.mark.parametrize("as_file", [False, True], ids=["missing", "not-a-directory"])
def test_invalid_site_path_exits(tmp_path, as_file, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    if as_file:
        site.write_text("not a directory", encoding="utf-8")
    config = _config(tmp_path, site)

    with pytest.raises(SystemExit) as exc:
        website_converter.main([str(config)])

    assert exc.value.code == 1
    expected = "Site path is not a directory" if as_file else "Site path does not exist"
    assert expected in caplog.text


@pytest.mark.parametrize(
    ("error", "message"),
    [(PermissionError("no"), "Permission denied creating output directory"),
     (OSError("disk full"), "Failed to create output directory")],
)
def test_output_directory_errors_exit(tmp_path, monkeypatch, caplog, error, message):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    config = _config(tmp_path, site)
    save_path = tmp_path / "out"
    real_mkdir = Path.mkdir

    def failing_mkdir(self, *args, **kwargs):
        if self == save_path:
            raise error
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", failing_mkdir)

    with pytest.raises(SystemExit) as exc:
        website_converter.main([str(config)])

    assert exc.value.code == 1
    assert message in caplog.text


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (PermissionError("no"), "Permission denied reading icon"),
        (OSError("broken"), "Failed to read icon"),
    ],
)
def test_icon_read_errors_are_logged(tmp_path, monkeypatch, caplog, error, message):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    icon = tmp_path / "icon.png"
    icon.write_bytes(b"icon")
    config = _config(tmp_path, site, icon=str(icon))
    real_open = open

    def failing_open(file, *args, **kwargs):
        if Path(file) == icon:
            raise error
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr("builtins.open", failing_open)

    website_converter.main([str(config), "--dry-run"])

    assert message in caplog.text
    assert "Proceeding without icon" in caplog.text


def test_invalid_language_and_filename_are_sanitized(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    config = _config(tmp_path, site, name="bad:name", language="english")

    website_converter.main([str(config), "--dry-run"])

    assert "Invalid language code 'english'" in caplog.text
    assert "Sanitizing" in caplog.text
    assert "Sanitized filename: badname" in caplog.text


def test_cleanup_statistics_are_reported(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    (site / "unused.png").write_bytes(b"unused")
    config = _config(tmp_path, site, cleanup=True)

    website_converter.main([str(config), "--dry-run"])

    assert "Removed 1 unreferenced assets" in caplog.text
