"""Tests for the HTTrack download wrapper."""

import io
import json
from pathlib import Path

import pytest
from PIL import Image

import httrack_wrapper as httrack


class _Result:
    returncode = 0


class _Headers(dict):
    pass


class _Response:
    def __init__(self, data=b"", status=200, content_type=""):
        self.data = data
        self.status = status
        self.headers = _Headers({"Content-Type": content_type})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.data


def _png_bytes():
    output = io.BytesIO()
    Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(output, format="PNG")
    return output.getvalue()


def _argv(monkeypatch, *args):
    monkeypatch.setattr(httrack.sys, "argv", ["httrack_wrapper.py", *args])


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://www.example.com/docs/", "docs"),
        ("https://example.com/", "example"),
        ("https://sub.example.org/my_page.html", "my-pagehtml"),
        ("https://example.com/A B/file.html", "filehtml"),
    ],
)
def test_derive_name_from_url(url, expected):
    assert httrack.derive_name_from_url(url) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/", "index.html"),
        ("https://example.com/docs/", "docs/index.html"),
        ("https://example.com/docs", "docs"),
        ("https://example.com/pages/foo.html", "pages/foo.html"),
    ],
)
def test_derive_main_page_from_url(url, expected):
    assert httrack.derive_main_page_from_url(url) == expected


def test_create_config_file_detects_downloaded_site_and_main_page(tmp_path):
    download = tmp_path / "downloads" / "project"
    site = download / "example.com"
    (site / "docs").mkdir(parents=True)
    (site / "docs" / "index.html").write_text("ok", encoding="utf-8")
    (download / "hts-cache").mkdir()
    (download / "_external").mkdir()

    config_file = httrack.create_config_file(
        "site",
        "https://www.example.com/docs",
        download,
        config_dir=tmp_path / "config",
        resolve_external=False,
        icon="icons/site.png",
        single_page=True,
    )

    config = json.loads(config_file.read_text(encoding="utf-8"))
    assert config_file == tmp_path / "config" / "site.json"
    assert config["site_path"] == str(site)
    assert config["main_page"] == "docs/index.html"
    assert config["title"] == "Example"
    assert config["icon"] == "icons/site.png"
    assert config["resolve_external"] is False
    assert config["single_page"] is True


def test_create_config_file_falls_back_to_the_domain_directory(tmp_path):
    download = tmp_path / "downloads" / "project"

    config_file = httrack.create_config_file(
        "site", "https://www.example.com/", download, config_dir=tmp_path / "config"
    )

    config = json.loads(config_file.read_text(encoding="utf-8"))
    assert config["site_path"] == str(download / "www.example.com")
    assert config["main_page"] == "index.html"
    assert "icon" not in config


@pytest.mark.parametrize(
    ("relpath", "expected"),
    [("guide", "guide"), ("guide.html", "guide.html"), ("guide/index.html", "guide/index.html")],
)
def test_create_config_file_checks_all_main_page_candidates(tmp_path, relpath, expected):
    download = tmp_path / "downloads" / "project"
    site = download / "example.com"
    target = site / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("ok", encoding="utf-8")

    config_file = httrack.create_config_file(
        "site", "https://example.com/guide", download, config_dir=tmp_path / "config"
    )

    assert json.loads(config_file.read_text(encoding="utf-8"))["main_page"] == expected


def test_run_httrack_builds_the_command_and_returns_success(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        httrack.subprocess,
        "run",
        lambda command, check: calls.append((command, check)) or _Result(),
    )
    output = tmp_path / "downloads" / "site"

    assert httrack.run_httrack("https://example.com", output, ["-r3", "--foo"]) is True
    assert output.is_dir()
    assert calls == [(
        ["httrack", "https://example.com", "-O", str(output), "-r3", "--foo"], True
    )]
    assert "Running httrack to download https://example.com" in capsys.readouterr().out


def test_run_httrack_without_extra_arguments(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        httrack.subprocess,
        "run",
        lambda command, check: calls.append(command) or _Result(),
    )

    assert httrack.run_httrack("https://example.com", tmp_path / "site") is True
    assert calls[0] == ["httrack", "https://example.com", "-O", str(tmp_path / "site")]


def test_run_httrack_reports_a_nonzero_return_code(tmp_path, monkeypatch):
    class _Failed:
        returncode = 1

    monkeypatch.setattr(httrack.subprocess, "run", lambda command, check: _Failed())

    assert httrack.run_httrack("https://example.com", tmp_path / "site") is False


def test_run_httrack_reports_a_failed_process(tmp_path, monkeypatch, capsys):
    def failing_run(command, check):
        raise httrack.subprocess.CalledProcessError(2, command)

    monkeypatch.setattr(httrack.subprocess, "run", failing_run)

    assert httrack.run_httrack("https://example.com", tmp_path / "site") is False
    assert "httrack failed with return code 2" in capsys.readouterr().err


def test_run_httrack_reports_a_missing_binary(tmp_path, monkeypatch, capsys):
    def missing_run(command, check):
        raise FileNotFoundError("httrack")

    monkeypatch.setattr(httrack.subprocess, "run", missing_run)

    assert httrack.run_httrack("https://example.com", tmp_path / "site") is False
    assert "httrack not found" in capsys.readouterr().err


def test_find_favicon_in_download_prefers_common_names(tmp_path):
    site = tmp_path / "example.com"
    site.mkdir()
    (site / "favicon.png").write_bytes(b"png")
    (site / "favicon.ico").write_bytes(b"ico")

    assert httrack.find_favicon_in_download(tmp_path) == site / "favicon.ico"


def test_find_favicon_in_download_follows_a_link_tag(tmp_path):
    site = tmp_path / "example.com"
    (site / "img").mkdir(parents=True)
    (site / "img" / "custom.png").write_bytes(b"icon")
    (site / "index.html").write_text(
        '<link rel="shortcut icon" href="img/custom.png">', encoding="utf-8"
    )

    assert httrack.find_favicon_in_download(tmp_path) == site / "img" / "custom.png"


def test_find_favicon_in_download_accepts_href_before_rel(tmp_path):
    site = tmp_path / "example.com"
    site.mkdir()
    (site / "icon.ico").write_bytes(b"icon")
    (site / "index.html").write_text(
        '<link href="icon.ico" rel="ICON">', encoding="utf-8"
    )

    assert httrack.find_favicon_in_download(tmp_path) == site / "icon.ico"


def test_find_favicon_in_download_resolves_absolute_hrefs_in_subdirectories(tmp_path):
    site = tmp_path / "example.com"
    (site / "static").mkdir(parents=True)
    (site / "static" / "icon.png").write_bytes(b"icon")
    (site / "index.html").write_text(
        '<link rel="icon" href="/static/icon.png">', encoding="utf-8"
    )

    assert httrack.find_favicon_in_download(tmp_path) == site / "static" / "icon.png"


def test_find_favicon_in_download_ignores_external_hrefs(tmp_path):
    site = tmp_path / "example.com"
    site.mkdir()
    (site / "index.html").write_text(
        '<link rel="icon" href="https://cdn.example.com/icon.png">', encoding="utf-8"
    )

    assert httrack.find_favicon_in_download(tmp_path) is None


def test_find_favicon_in_download_skips_unreadable_html(tmp_path, monkeypatch):
    site = tmp_path / "example.com"
    site.mkdir()
    broken = site / "index.html"
    broken.write_text('<link rel="icon" href="missing.png">', encoding="utf-8")
    real_read_text = Path.read_text

    def failing_read_text(self, *args, **kwargs):
        if self == broken:
            raise OSError("unreadable")
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", failing_read_text)

    assert httrack.find_favicon_in_download(tmp_path) is None


def test_fetch_favicon_from_url_prefers_the_link_in_the_page(monkeypatch):
    requested = []

    def fake_urlopen(req, timeout):
        requested.append((req.full_url, req.get_header("User-agent"), timeout))
        if req.full_url == "https://example.com/docs/":
            return _Response(
                b'<link rel="icon" href="/images/favicon.png">',
                content_type="text/html",
            )
        return _Response(_png_bytes(), content_type="image/png")

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    result = httrack.fetch_favicon_from_url("https://example.com/docs/")

    assert result is not None
    data, favicon_url = result
    assert favicon_url == "https://example.com/images/favicon.png"
    assert data.startswith(b"\x89PNG")
    assert requested[1][0] == "https://example.com/images/favicon.png"
    assert requested[1][1] == "Mozilla/5.0"
    assert requested[1][2] == 10


def test_fetch_favicon_from_url_accepts_reversed_link_order(monkeypatch):
    def fake_urlopen(req, timeout):
        if req.full_url == "https://example.com/":
            return _Response(b'<link href="fav.ico" rel="shortcut icon">')
        return _Response(b"icon", status=200)

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    result = httrack.fetch_favicon_from_url("https://example.com/")

    assert result == (b"icon", "https://example.com/fav.ico")


def test_fetch_favicon_from_url_accepts_icon_extensions_without_image_content_type(monkeypatch):
    def fake_urlopen(req, timeout):
        if req.full_url == "https://example.com/":
            return _Response(b"no link")
        if req.full_url == "https://example.com/favicon.ico":
            return _Response(b"ico", content_type="application/octet-stream")
        raise AssertionError(f"unexpected URL {req.full_url}")

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    assert httrack.fetch_favicon_from_url("https://example.com/") == (
        b"ico", "https://example.com/favicon.ico"
    )


def test_fetch_favicon_from_url_skips_bad_status_and_wrong_content_type(monkeypatch):
    def fake_urlopen(req, timeout):
        if req.full_url == "https://example.com/":
            return _Response(b'<link rel="icon" href="/icon">')
        if req.full_url == "https://example.com/icon":
            return _Response(b"html", content_type="text/html")
        return _Response(b"error", status=404)

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    assert httrack.fetch_favicon_from_url("https://example.com/") is None


def test_fetch_favicon_from_url_survives_a_failed_page_request(monkeypatch):
    def fake_urlopen(req, timeout):
        if req.full_url == "https://example.com/":
            raise OSError("offline")
        return _Response(b"icon")

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    assert httrack.fetch_favicon_from_url("https://example.com/") == (
        b"icon", "https://example.com/favicon.ico"
    )


def test_fetch_favicon_from_url_returns_none_without_urllib(monkeypatch):
    monkeypatch.setattr(httrack, "URLLIB_AVAILABLE", False)

    assert httrack.fetch_favicon_from_url("https://example.com/") is None


def test_convert_favicon_to_png_resizes_with_pillow(tmp_path):
    source = io.BytesIO()
    Image.new("RGBA", (64, 32), (1, 2, 3, 255)).save(source, format="PNG")
    output = tmp_path / "icon.png"

    assert httrack.convert_favicon_to_png(source.getvalue(), output) is True
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.size == (48, 48)


def test_convert_favicon_to_png_handles_multi_frame_icos(tmp_path, monkeypatch):
    source = io.BytesIO()
    Image.new("RGBA", (32, 32), (4, 5, 6, 255)).save(
        source, format="ICO", sizes=[(16, 16), (32, 32)]
    )

    class _MultiFrame:
        def __init__(self, image):
            self._image = image
            self.n_frames = 2
            self.format = image.format

        def __getattr__(self, name):
            return getattr(self._image, name)

    real_open = httrack.Image.open
    monkeypatch.setattr(
        httrack.Image,
        "open",
        lambda data: _MultiFrame(real_open(data)),
    )
    output = tmp_path / "icon.png"

    assert httrack.convert_favicon_to_png(source.getvalue(), output, size=16) is True
    with real_open(output) as image:
        assert image.size == (16, 16)


def test_convert_favicon_to_png_rejects_invalid_data(tmp_path, capsys):
    output = tmp_path / "icon.png"

    assert httrack.convert_favicon_to_png(b"not an image", output) is False
    assert "Failed to convert favicon with Pillow" in capsys.readouterr().out


def test_convert_favicon_to_png_without_pillow_keeps_raw_png(tmp_path, monkeypatch):
    monkeypatch.setattr(httrack, "PILLOW_AVAILABLE", False)
    data = _png_bytes()
    output = tmp_path / "icon.png"

    assert httrack.convert_favicon_to_png(data, output) is True
    assert output.read_bytes() == data


def test_convert_favicon_to_png_without_pillow_rejects_other_formats(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(httrack, "PILLOW_AVAILABLE", False)

    assert httrack.convert_favicon_to_png(b"GIF89a", tmp_path / "icon.png") is False
    assert "Pillow not installed, cannot convert" in capsys.readouterr().out


def test_fetch_and_save_favicon_uses_a_local_file(tmp_path, monkeypatch, capsys):
    favicon = tmp_path / "favicon.png"
    favicon.write_bytes(_png_bytes())
    monkeypatch.setattr(httrack, "find_favicon_in_download", lambda directory: favicon)
    monkeypatch.setattr(
        httrack,
        "fetch_favicon_from_url",
        lambda url: pytest.fail("no network fetch expected"),
    )
    icons = tmp_path / "icons"

    result = httrack.fetch_and_save_favicon("https://example.com", tmp_path, "site", icons)

    assert result == str(icons / "site.png")
    assert (icons / "site.png").is_file()
    assert "Found local favicon" in capsys.readouterr().out


def test_fetch_and_save_favicon_falls_back_to_the_website(tmp_path, monkeypatch):
    monkeypatch.setattr(httrack, "find_favicon_in_download", lambda directory: None)
    monkeypatch.setattr(
        httrack,
        "fetch_favicon_from_url",
        lambda url: (_png_bytes(), "https://example.com/favicon.png"),
    )

    result = httrack.fetch_and_save_favicon(
        "https://example.com", tmp_path, "site", tmp_path / "icons"
    )

    assert result == str(tmp_path / "icons" / "site.png")
    assert (tmp_path / "icons" / "site.png").is_file()


def test_fetch_and_save_favicon_returns_none_when_nothing_is_found(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(httrack, "find_favicon_in_download", lambda directory: None)
    monkeypatch.setattr(httrack, "fetch_favicon_from_url", lambda url: None)

    result = httrack.fetch_and_save_favicon(
        "https://example.com", tmp_path, "site", tmp_path / "icons"
    )

    assert result is None
    assert "No favicon found." in capsys.readouterr().out


def test_main_skips_download_and_favicon_with_explicit_flags(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        httrack, "run_httrack", lambda *args: pytest.fail("download must be skipped")
    )
    _argv(
        monkeypatch,
        "https://www.example.com/docs/",
        "--output",
        str(tmp_path / "downloads"),
        "--config-dir",
        str(tmp_path / "config"),
        "--skip-download",
        "--no-favicon",
    )

    httrack.main()

    output = capsys.readouterr().out
    assert "Auto-generated name: docs" in output
    assert "Skipping download (--skip-download)" in output
    assert "Next steps" not in output
    config = json.loads((tmp_path / "config" / "docs.json").read_text(encoding="utf-8"))
    assert config["site_path"] == str(tmp_path / "downloads" / "docs" / "www.example.com")
    assert config["main_page"] == "docs/index.html"


def test_main_downloads_with_extra_arguments_and_favicon(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        httrack, "run_httrack", lambda url, output, args: calls.append((url, output, args)) or True
    )
    monkeypatch.setattr(httrack, "fetch_and_save_favicon", lambda *args: "icons/site.png")
    _argv(
        monkeypatch,
        "https://example.com/docs/page.html",
        "--name",
        "site",
        "--output",
        str(tmp_path / "downloads"),
        "--config-dir",
        str(tmp_path / "config"),
        "--httrack-args",
        "-r3 --max-rate=1000",
        "--single-page",
    )

    httrack.main()

    assert calls[0][2] == ["-r1", "-r3", "--max-rate=1000"]
    assert calls[0][1] == tmp_path / "downloads" / "site"
    config = json.loads((tmp_path / "config" / "site.json").read_text(encoding="utf-8"))
    assert config["icon"] == "icons/site.png"
    assert config["single_page"] is True
    assert "Next steps:" in capsys.readouterr().out


def test_main_still_creates_a_config_after_a_failed_download(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(httrack, "run_httrack", lambda *args: False)
    _argv(
        monkeypatch,
        "https://example.com/",
        "--name",
        "site",
        "--output",
        str(tmp_path / "downloads"),
        "--config-dir",
        str(tmp_path / "config"),
        "--no-favicon",
    )

    httrack.main()

    captured = capsys.readouterr()
    assert "Download failed. Config file will still be created." in captured.err
    assert (tmp_path / "config" / "site.json").is_file()


def test_main_continues_when_no_favicon_is_found(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(httrack, "run_httrack", lambda *args: True)
    monkeypatch.setattr(httrack, "fetch_and_save_favicon", lambda *args: None)
    _argv(
        monkeypatch,
        "https://example.com/",
        "--name",
        "site",
        "--output",
        str(tmp_path / "downloads"),
        "--config-dir",
        str(tmp_path / "config"),
    )

    httrack.main()

    assert "Icon: not found (using default)" in capsys.readouterr().out
    assert (tmp_path / "config" / "site.json").is_file()


def test_fetch_favicon_from_url_continues_after_a_failed_candidate(monkeypatch):
    def fake_urlopen(req, timeout):
        if req.full_url == "https://example.com/":
            return _Response(b"no link")
        if req.full_url == "https://example.com/favicon.ico":
            raise OSError("offline")
        return _Response(_png_bytes(), content_type="image/png")

    monkeypatch.setattr(httrack.urllib.request, "urlopen", fake_urlopen)

    result = httrack.fetch_favicon_from_url("https://example.com/")

    assert result is not None
    assert result[1] == "https://example.com/favicon.png"


def test_urllib_import_failure_disables_remote_favicon_lookup(monkeypatch):
    import importlib
    import sys

    original = sys.modules["urllib.request"]
    try:
        monkeypatch.setitem(sys.modules, "urllib.request", None)
        importlib.reload(httrack)
        assert httrack.URLLIB_AVAILABLE is False
        assert httrack.fetch_favicon_from_url("https://example.com/") is None
    finally:
        monkeypatch.setitem(sys.modules, "urllib.request", original)
        importlib.reload(httrack)
    assert httrack.URLLIB_AVAILABLE is True


def test_pillow_import_failure_disables_favicon_conversion(monkeypatch, tmp_path):
    import importlib
    import sys

    original = sys.modules["PIL"]
    data = _png_bytes()
    output = tmp_path / "icon.png"
    try:
        monkeypatch.setitem(sys.modules, "PIL", None)
        importlib.reload(httrack)
        assert httrack.PILLOW_AVAILABLE is False
        assert httrack.convert_favicon_to_png(data, output) is True
        assert output.read_bytes() == data
    finally:
        monkeypatch.setitem(sys.modules, "PIL", original)
        importlib.reload(httrack)
    assert httrack.PILLOW_AVAILABLE is True


def test_main_runs_when_executed_as_a_script(tmp_path):
    import runpy
    import sys

    old_argv = sys.argv
    argv = [
        "httrack_wrapper.py",
        "https://example.com/",
        "--name",
        "site",
        "--output",
        str(tmp_path / "downloads"),
        "--config-dir",
        str(tmp_path / "config"),
        "--skip-download",
        "--no-favicon",
    ]
    try:
        sys.argv = argv
        runpy.run_path("httrack_wrapper.py", run_name="__main__")
    finally:
        sys.argv = old_argv

    assert (tmp_path / "config" / "site.json").is_file()
