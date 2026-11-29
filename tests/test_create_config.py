"""Tests for the interactive configuration builder."""

import json

import pytest

import create_config


def _answers(monkeypatch, values):
    answers = iter(values)
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))


def _argv(monkeypatch, *args):
    monkeypatch.setattr(create_config.sys, "argv", ["create_config.py", *args])


def _metadata_answers(name="my-site", description="A desc", resolve="n", cleanup="n", optimize="n"):
    return [
        name,            # name
        "",              # title -> derived from name
        "",              # creator -> Unknown
        "",              # publisher -> You
        description,     # description
        "",              # language -> eng
        "",              # output path -> zim_files
        "",              # icon -> icons/comment.png
        resolve,
        cleanup,
        optimize,
    ]


def test_prompt_uses_the_default_for_empty_input(monkeypatch):
    _answers(monkeypatch, [""])

    assert create_config.prompt("Title", default="Default") == "Default"


def test_prompt_retries_until_a_required_value_is_given(monkeypatch, capsys):
    _answers(monkeypatch, ["", "value"])

    assert create_config.prompt("Name", required=True) == "value"
    assert "This field is required." in capsys.readouterr().out


def test_prompt_retries_an_invalid_value(monkeypatch, capsys):
    _answers(monkeypatch, ["bad", "good"])

    result = create_config.prompt("Language", validator=lambda value: value == "good")

    assert result == "good"
    assert "Invalid input. Please try again." in capsys.readouterr().out


def test_prompt_sanitizes_an_invalid_value_when_a_sanitizer_is_given(monkeypatch, capsys):
    _answers(monkeypatch, ["a:b c"])

    result = create_config.prompt(
        "Name",
        validator=create_config.validate_filename,
        sanitizer=create_config.sanitize_filename,
    )

    assert result == "ab-c"
    assert "Using sanitized value: ab-c" in capsys.readouterr().out


def test_detect_site_path_returns_none_for_non_directories(tmp_path):
    assert create_config.detect_site_path(tmp_path / "absent") is None


def test_detect_site_path_ignores_hts_cache_and_external_dirs(tmp_path):
    base = tmp_path / "downloads"
    (base / "example.com").mkdir(parents=True)
    (base / "hts-cache").mkdir()
    (base / "_external").mkdir()

    assert create_config.detect_site_path(base) == str(base / "example.com")


def test_detect_site_path_returns_the_base_when_it_has_no_subdirectories(tmp_path):
    base = tmp_path / "site"
    base.mkdir()

    assert create_config.detect_site_path(base) == str(base)


def test_detect_site_path_uses_the_selected_candidate(tmp_path, monkeypatch):
    base = tmp_path / "downloads"
    (base / "a.com").mkdir(parents=True)
    (base / "b.com").mkdir()
    _answers(monkeypatch, ["2"])

    assert create_config.detect_site_path(base) == str(base / "b.com")


def test_detect_site_path_falls_back_to_the_first_candidate(tmp_path, monkeypatch):
    base = tmp_path / "downloads"
    (base / "a.com").mkdir(parents=True)
    (base / "b.com").mkdir()
    _answers(monkeypatch, ["99"])

    assert create_config.detect_site_path(base) == str(base / "a.com")


def test_main_writes_a_config_from_explicit_arguments(tmp_path, monkeypatch, capsys):
    site = tmp_path / "site"
    site.mkdir()
    out = tmp_path / "generated" / "cfg.json"
    _argv(monkeypatch, "--site-path", str(site), "--output", str(out))
    _answers(monkeypatch, _metadata_answers(cleanup="y"))

    create_config.main()

    assert json.loads(out.read_text(encoding="utf-8")) == {
        "site_path": str(site),
        "output_path": "zim_files",
        "icon": "icons/comment.png",
        "name": "my-site",
        "title": "My Site",
        "creator": "Unknown",
        "publisher": "You",
        "description": "A desc",
        "language": "eng",
        "resolve_external": False,
        "cleanup": True,
        "optimize_images": False,
    }
    assert f"Config saved to {out}" in capsys.readouterr().out


def test_main_uses_the_default_output_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "site"
    site.mkdir()
    _argv(monkeypatch, "--site-path", str(site))
    _answers(monkeypatch, _metadata_answers())

    create_config.main()

    assert (tmp_path / "config" / "my-site.json").is_file()


def test_main_detects_a_site_with_html_files_from_an_interactive_hint(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--output", str(out))
    _answers(monkeypatch, [str(site), *_metadata_answers()])

    create_config.main()

    assert json.loads(out.read_text(encoding="utf-8"))["site_path"] == str(site)


def test_main_scans_a_parent_directory_for_the_site(tmp_path, monkeypatch):
    base = tmp_path / "downloads"
    (base / "example.com").mkdir(parents=True)
    (base / "example.com" / "index.html").write_text("<p>ok</p>", encoding="utf-8")
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--output", str(out))
    _answers(monkeypatch, [str(base), *_metadata_answers()])

    create_config.main()

    assert json.loads(out.read_text(encoding="utf-8"))["site_path"] == str(base / "example.com")


def test_main_requires_an_interactive_site_path(tmp_path, monkeypatch, capsys):
    _argv(monkeypatch)
    _answers(monkeypatch, [""])

    with pytest.raises(SystemExit) as exc:
        create_config.main()

    assert exc.value.code == 1
    assert "site path is required" in capsys.readouterr().out


def test_main_falls_back_to_an_existing_file_hint(tmp_path, monkeypatch):
    hint = tmp_path / "not-a-directory.txt"
    hint.write_text("hint", encoding="utf-8")
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--output", str(out))
    _answers(monkeypatch, [str(hint), "y", *_metadata_answers()])

    create_config.main()

    assert json.loads(out.read_text(encoding="utf-8"))["site_path"] == str(hint)


def test_main_rejects_a_nonexistent_interactive_path(tmp_path, monkeypatch, capsys):
    _argv(monkeypatch)
    _answers(monkeypatch, [str(tmp_path / "absent")])

    with pytest.raises(SystemExit) as exc:
        create_config.main()

    assert exc.value.code == 1
    assert "path does not exist" in capsys.readouterr().out


def test_main_can_continue_past_a_missing_explicit_site_path(tmp_path, monkeypatch, capsys):
    missing = tmp_path / "absent"
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--site-path", str(missing), "--output", str(out))
    _answers(monkeypatch, ["y", *_metadata_answers()])

    create_config.main()

    assert "does not exist or is not a directory" in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8"))["site_path"] == str(missing)


def test_main_aborts_when_a_missing_site_path_is_not_confirmed(tmp_path, monkeypatch, capsys):
    _argv(monkeypatch, "--site-path", str(tmp_path / "absent"))
    _answers(monkeypatch, ["n"])

    with pytest.raises(SystemExit) as exc:
        create_config.main()

    assert exc.value.code == 1


def test_main_records_image_optimization_settings(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--site-path", str(site), "--output", str(out))
    _answers(monkeypatch, [*_metadata_answers(resolve="y", optimize="y"), "800", "70"])

    create_config.main()

    config = json.loads(out.read_text(encoding="utf-8"))
    assert config["optimize_images"] is True
    assert config["resolve_external"] is True
    assert config["max_image_width"] == 800
    assert config["image_quality"] == 70


def test_main_falls_back_to_defaults_for_invalid_numeric_answers(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    out = tmp_path / "cfg.json"
    _argv(monkeypatch, "--site-path", str(site), "--output", str(out))
    _answers(monkeypatch, [*_metadata_answers(optimize="y"), "abc", "xyz"])

    create_config.main()

    config = json.loads(out.read_text(encoding="utf-8"))
    assert config["max_image_width"] == 1920
    assert config["image_quality"] == 85


def test_main_keeps_an_existing_config_when_overwrite_is_declined(tmp_path, monkeypatch, capsys):
    site = tmp_path / "site"
    site.mkdir()
    out = tmp_path / "cfg.json"
    out.write_text('{"keep": true}', encoding="utf-8")
    _argv(monkeypatch, "--site-path", str(site), "--output", str(out))
    _answers(monkeypatch, [*_metadata_answers(), "n"])

    with pytest.raises(SystemExit) as exc:
        create_config.main()

    assert exc.value.code == 0
    assert "Aborted." in capsys.readouterr().out
    assert json.loads(out.read_text(encoding="utf-8")) == {"keep": True}


def test_main_overwrites_an_existing_config_when_confirmed(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    out = tmp_path / "cfg.json"
    out.write_text('{"keep": true}', encoding="utf-8")
    _argv(monkeypatch, "--site-path", str(site), "--output", str(out))
    _answers(monkeypatch, [*_metadata_answers(), "y"])

    create_config.main()

    assert json.loads(out.read_text(encoding="utf-8"))["name"] == "my-site"
