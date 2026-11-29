"""Tests for the zim_metadata command-line interface."""

import json

import pytest
from libzim.reader import Archive

import zim_metadata


def test_show_prints_metadata_as_text(sample_zim, capsys):
    zim_metadata.main(["show", str(sample_zim)])

    output = capsys.readouterr().out
    assert "Title: Old Title" in output
    assert "Creator: Ada" in output
    assert "Language: eng" in output


def test_show_supports_json_output(sample_zim, capsys):
    zim_metadata.main(["show", str(sample_zim), "--json"])

    data = json.loads(capsys.readouterr().out)
    assert data["Title"] == "Old Title"
    assert data["Creator"] == "Ada"


def test_export_writes_a_profile(sample_zim, tmp_path, capsys):
    profile = tmp_path / "profile.json"

    zim_metadata.main(["export", str(sample_zim), "--output", str(profile)])

    assert json.loads(profile.read_text(encoding="utf-8"))["Title"] == "Old Title"
    assert "Profile saved" in capsys.readouterr().out


def test_edit_applies_command_line_overrides(sample_zim, tmp_path, capsys):
    output = tmp_path / "edited.zim"

    zim_metadata.main(
        ["edit", str(sample_zim), "--title", "CLI Title", "--creator", "Grace", "--output", str(output)]
    )

    archive = Archive(str(output))
    assert archive.get_metadata("Title") == b"CLI Title"
    assert archive.get_metadata("Creator") == b"Grace"
    assert bytes(archive.get_entry_by_path("index.html").get_item().content) == b"<h1>Home</h1>"
    assert "ZIM written" in capsys.readouterr().out


def test_edit_applies_a_profile(sample_zim, tmp_path):
    profile = tmp_path / "config.json"
    profile.write_text(
        json.dumps({"title": "Profile Title", "description": "From a profile"}),
        encoding="utf-8",
    )
    output = tmp_path / "edited.zim"

    zim_metadata.main(["edit", str(sample_zim), "--profile", str(profile), "--output", str(output)])

    archive = Archive(str(output))
    assert archive.get_metadata("Title") == b"Profile Title"
    assert archive.get_metadata("Description") == b"From a profile"


def test_edit_flags_override_the_profile(sample_zim, tmp_path):
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps({"title": "From Profile"}), encoding="utf-8")
    output = tmp_path / "edited.zim"

    zim_metadata.main(
        ["edit", str(sample_zim), "--profile", str(profile), "--title", "From Flag", "--output", str(output)]
    )

    assert Archive(str(output)).get_metadata("Title") == b"From Flag"


def test_edit_can_replace_the_source_archive(sample_zim):
    zim_metadata.main(["edit", str(sample_zim), "--title", "Replaced", "--replace"])

    assert Archive(str(sample_zim)).get_metadata("Title") == b"Replaced"


def test_edit_refuses_to_overwrite_an_existing_output(sample_zim, tmp_path, capsys):
    output = tmp_path / "edited.zim"
    output.write_text("keep", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        zim_metadata.main(["edit", str(sample_zim), "--title", "New", "--output", str(output)])

    assert exc.value.code == 1
    assert "already exists" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "keep"


def test_edit_dry_run_does_not_write_a_file(sample_zim, tmp_path, capsys):
    output = tmp_path / "edited.zim"

    zim_metadata.main(
        ["edit", str(sample_zim), "--title", "Planned", "--output", str(output), "--dry-run"]
    )

    assert not output.exists()
    assert "Dry run" in capsys.readouterr().out


def test_bare_invocation_prints_help(capsys):
    zim_metadata.main([])

    assert "show" in capsys.readouterr().out


def test_edit_without_overrides_reports_no_changes(sample_zim, tmp_path, capsys):
    zim_metadata.main(["edit", str(sample_zim), "--output", str(tmp_path / "copy.zim"), "--dry-run"])

    assert "No metadata changes requested" in capsys.readouterr().out


def test_edit_reports_a_missing_source(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        zim_metadata.main(["edit", str(tmp_path / "absent.zim"), "--title", "X"])

    assert exc.value.code == 1
    assert "ZIM file not found" in capsys.readouterr().err


def test_edit_warns_about_non_metadata_profile_keys(sample_zim, tmp_path, caplog):
    profile = tmp_path / "config.json"
    profile.write_text(json.dumps({"title": "New", "site_path": "ignored"}), encoding="utf-8")

    zim_metadata.main(
        ["edit", str(sample_zim), "--profile", str(profile), "--output", str(tmp_path / "out.zim")]
    )

    assert "Ignoring non-metadata profile keys: site_path" in caplog.text


def test_edit_rejects_a_non_object_profile(sample_zim, tmp_path, capsys):
    profile = tmp_path / "profile.json"
    profile.write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        zim_metadata.main(
            ["edit", str(sample_zim), "--profile", str(profile), "--output", str(tmp_path / "out.zim")]
        )

    assert exc.value.code == 1
    assert "JSON object" in capsys.readouterr().err


def test_cli_runs_when_executed_as_a_script(sample_zim, capsys):
    import runpy
    import sys

    old_argv = sys.argv
    try:
        sys.argv = ["zim_metadata.py", "show", str(sample_zim)]
        runpy.run_path("zim_metadata.py", run_name="__main__")
    finally:
        sys.argv = old_argv

    assert "Title: Old Title" in capsys.readouterr().out
