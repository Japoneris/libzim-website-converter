"""Tests for MIME type lookup."""

import pytest

from converter.mime_types import MIME_TYPES, get_mime_type


@pytest.mark.parametrize(
    ("extension", "expected"),
    [
        ("png", "image/png"),
        ("CSS", "text/css"),
        ("JpEg", "image/jpeg"),
        ("woff2", "font/woff2"),
    ],
)
def test_get_mime_type_returns_a_known_type(extension, expected):
    assert get_mime_type(extension) == expected


def test_get_mime_type_returns_none_for_unknown_extension():
    assert get_mime_type("xyz") is None


def test_get_mime_type_handles_empty_extension():
    assert get_mime_type("") is None


def test_common_web_extensions_are_registered():
    assert MIME_TYPES["css"] == "text/css"
    assert MIME_TYPES["js"] == "application/javascript"
    assert MIME_TYPES["png"] == "image/png"
