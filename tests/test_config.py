"""Tests for configuration loading and logging setup."""

import json
import logging

import pytest

from converter import config


def _capture_basic_config(monkeypatch):
    calls = []
    monkeypatch.setattr(config.logging, "basicConfig", lambda **kwargs: calls.append(kwargs))
    return calls


def test_setup_logging_uses_info_level_by_default(monkeypatch):
    calls = _capture_basic_config(monkeypatch)

    logger = config.setup_logging()

    assert calls[0]["level"] == logging.INFO
    assert calls[0]["stream"] is config.sys.stdout
    assert logger.name == config.__name__


def test_setup_logging_uses_debug_level_when_verbose(monkeypatch):
    calls = _capture_basic_config(monkeypatch)

    config.setup_logging(verbose=True)

    assert calls[0]["level"] == logging.DEBUG


def test_setup_logging_uses_error_level_when_quiet(monkeypatch):
    calls = _capture_basic_config(monkeypatch)

    config.setup_logging(quiet=True)

    assert calls[0]["level"] == logging.ERROR


def test_quiet_takes_precedence_over_verbose(monkeypatch):
    calls = _capture_basic_config(monkeypatch)

    config.setup_logging(verbose=True, quiet=True)

    assert calls[0]["level"] == logging.ERROR


def test_load_config_reads_json_file(tmp_path):
    path = tmp_path / "site.json"
    path.write_text(json.dumps({"name": "mysite", "main_page": "home.html"}), encoding="utf-8")

    assert config.load_config(path) == {"name": "mysite", "main_page": "home.html"}


def test_load_config_exits_when_file_is_missing(tmp_path, caplog):
    with pytest.raises(SystemExit) as exc:
        config.load_config(tmp_path / "absent.json")

    assert exc.value.code == 1
    assert "Config file not found" in caplog.text


def test_load_config_exits_on_invalid_json(tmp_path, caplog):
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        config.load_config(path)

    assert exc.value.code == 1
    assert "Invalid JSON in config file" in caplog.text


def test_load_config_exits_on_other_read_errors(tmp_path, caplog):
    with pytest.raises(SystemExit) as exc:
        config.load_config(tmp_path)

    assert exc.value.code == 1
    assert "Failed to load config file" in caplog.text


def test_validate_config_exits_when_required_fields_are_missing(caplog):
    with pytest.raises(SystemExit) as exc:
        config.validate_config({"name": "mysite", "title": ""})

    assert exc.value.code == 1
    assert "Missing required config fields: site_path, title, creator, description, language" in caplog.text


def test_validate_config_applies_defaults_without_overriding_explicit_values():
    supplied = {
        "site_path": "downloads/site",
        "name": "mysite",
        "title": "My site",
        "creator": "Ada",
        "description": "Example",
        "language": "eng",
        "main_page": "home.html",
        "optimize_images": True,
    }

    result = config.validate_config(supplied)

    assert result is supplied
    assert result["main_page"] == "home.html"
    assert result["optimize_images"] is True
    for key, default in config.CONFIG_DEFAULTS.items():
        if key not in ("main_page", "optimize_images"):
            assert result[key] == default
