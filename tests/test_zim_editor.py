"""Tests for rebuilding a ZIM archive with updated metadata."""

import json
from pathlib import Path

import pytest
from libzim.reader import Archive

from converter import zim_editor


def test_read_metadata_returns_raw_values(sample_zim):
    metadata = zim_editor.read_metadata(sample_zim)

    assert metadata["Title"] == b"Old Title"
    assert metadata["Creator"] == b"Ada"
    assert metadata["Language"] == b"eng"


def test_export_profile_writes_reusable_json(sample_zim, tmp_path):
    profile = tmp_path / "profile.json"

    result = zim_editor.export_profile(sample_zim, profile)

    data = json.loads(profile.read_text(encoding="utf-8"))
    assert result == profile
    assert data["Title"] == "Old Title"
    assert data["Creator"] == "Ada"
    assert "Counter" not in data
    assert not any(key.startswith("Illustration_") for key in data)


def test_rewrite_preserves_content_redirect_main_page_and_illustration(sample_zim, tmp_path):
    output = tmp_path / "edited.zim"

    result = zim_editor.rewrite_zim(sample_zim, output, {"Title": "New Title"})

    archive = Archive(str(result))
    assert archive.get_metadata("Title") == b"New Title"
    assert archive.get_metadata("Creator") == b"Ada"
    assert archive.get_metadata("Description") == b"A sample site"
    assert bytes(archive.get_entry_by_path("index.html").get_item().content) == b"<h1>Home</h1>"
    assert bytes(archive.get_entry_by_path("about.html").get_item().content) == b"<h1>About</h1>"
    assert archive.get_entry_by_path("alias.html").get_redirect_entry().path == "index.html"
    assert archive.main_entry.get_item().path == "index.html"
    assert 48 in zim_editor.illustration_sizes(archive)
    assert Archive(str(sample_zim)).get_metadata("Title") == b"Old Title"


def test_rewrite_sanitizes_name_and_falls_back_to_english(sample_zim, tmp_path, caplog):
    output = tmp_path / "edited.zim"

    zim_editor.rewrite_zim(sample_zim, output, {"Name": "bad:name", "Language": "english"})

    archive = Archive(str(output))
    assert archive.get_metadata("Name") == b"badname"
    assert archive.get_metadata("Language") == b"eng"
    assert "Invalid language code" in caplog.text


def test_additional_metadata_keys_can_be_added(sample_zim, tmp_path):
    output = tmp_path / "edited.zim"

    zim_editor.rewrite_zim(sample_zim, output, {"Revision": "2"})

    assert Archive(str(output)).get_metadata("Revision") == b"2"


def test_apply_profile_accepts_config_style_lowercase_keys(sample_zim, tmp_path):
    profile = tmp_path / "config.json"
    profile.write_text(
        json.dumps(
            {
                "name": "new-name",
                "title": "From Config",
                "creator": "Bob",
                "site_path": "downloads/example.com",
                "optimize_images": True,
            }
        ),
        encoding="utf-8",
    )
    output = tmp_path / "edited.zim"

    zim_editor.apply_profile(sample_zim, profile, output)

    archive = Archive(str(output))
    assert archive.get_metadata("Title") == b"From Config"
    assert archive.get_metadata("Creator") == b"Bob"
    assert archive.get_metadata("Name") == b"new-name"
    assert "Site_path" not in archive.metadata_keys
    assert "Optimize_images" not in archive.metadata_keys


def test_export_then_apply_roundtrip(sample_zim, tmp_path):
    profile = tmp_path / "profile.json"
    zim_editor.export_profile(sample_zim, profile)
    data = json.loads(profile.read_text(encoding="utf-8"))
    data["Title"] = "Round Trip"
    profile.write_text(json.dumps(data), encoding="utf-8")
    output = tmp_path / "edited.zim"

    zim_editor.apply_profile(sample_zim, profile, output)

    assert Archive(str(output)).get_metadata("Title") == b"Round Trip"


def test_rewrite_refuses_to_overwrite_an_existing_file(sample_zim, tmp_path):
    output = tmp_path / "edited.zim"
    output.write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="already exists"):
        zim_editor.rewrite_zim(sample_zim, output, {"Title": "New"})

    assert output.read_text(encoding="utf-8") == "keep"


def test_replace_metadata_updates_the_archive_in_place(sample_zim):
    result = zim_editor.replace_metadata(sample_zim, {"Title": "Replaced"})

    assert result == sample_zim
    archive = Archive(str(result))
    assert archive.get_metadata("Title") == b"Replaced"
    assert bytes(archive.get_entry_by_path("index.html").get_item().content) == b"<h1>Home</h1>"


def test_rewrite_reports_a_missing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        zim_editor.rewrite_zim(tmp_path / "absent.zim", tmp_path / "out.zim")


@pytest.mark.parametrize(
    ("path", "expected"),
    [("index.html", "index.html"), ("A/index.html", "index.html"), ("M/Title", None), ("X/index", None)],
)
def test_clean_path_handles_namespaces(path, expected):
    assert zim_editor._clean_path(path) == expected


@pytest.mark.parametrize(
    ("characters", "expected"),
    [("abc", b"abc"), (b"abc", b"abc"), (42, b"42")],
)
def test_as_bytes(characters, expected):
    assert zim_editor._as_bytes(characters) == expected


@pytest.mark.parametrize(("value", "expected"), [(b"abc", "abc"), ("abc", "abc"), (42, "42")])
def test_as_text(value, expected):
    assert zim_editor._as_text(value) == expected


def test_invalid_language_already_in_the_archive_is_replaced(make_zim, tmp_path, caplog):
    source = make_zim(metadata_language="english")

    result = zim_editor.rewrite_zim(source, tmp_path / "edited.zim")

    assert Archive(str(result)).get_metadata("Language") == b"eng"
    assert "Invalid language code 'english'" in caplog.text


def test_apply_profile_rejects_non_object_json(sample_zim, tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object"):
        zim_editor.apply_profile(sample_zim, profile, tmp_path / "out.zim")


def test_replace_removes_its_temporary_file_on_failure(sample_zim, monkeypatch):
    def failing_rewrite(source, destination, updates):
        Path(destination).write_bytes(b"partial archive")
        raise RuntimeError("boom")

    monkeypatch.setattr(zim_editor, "rewrite_zim", failing_rewrite)

    with pytest.raises(RuntimeError, match="boom"):
        zim_editor.replace_metadata(sample_zim, {"Title": "New"})

    assert not list(sample_zim.parent.glob(".*-*.zim"))
    assert Archive(str(sample_zim)).get_metadata("Title") == b"Old Title"
