"""Rebuild a ZIM archive with updated metadata.

ZIM archives are immutable: metadata cannot be patched in place. This module
copies the user entries, redirects, illustration and main page into a new
archive while replacing the metadata, so an existing ZIM can be "edited"
without re-downloading or re-processing the website.
"""

import json
import logging
import os
import tempfile
import warnings
from pathlib import Path

from libzim.reader import Archive
from libzim.writer import Creator, FileProvider, Item

from .validation import sanitize_filename, validate_language_code

# Keys used by create_config.py / config/*.json and their ZIM metadata names.
CONFIG_TO_METADATA = {
    "name": "Name",
    "title": "Title",
    "creator": "Creator",
    "publisher": "Publisher",
    "description": "Description",
    "language": "Language",
    "date": "Date",
}

# libzim regenerates the counter and stores illustrations as metadata entries;
# both are restored through dedicated Creator methods instead.
SKIP_METADATA = {"Counter"}


class _FileItem(Item):
    """A writer item backed by a temporary file, suitable for binary content."""

    def __init__(self, path, title, mimetype, content_file):
        super().__init__()
        self.path_value = path
        self.title_value = title
        self.mimetype_value = mimetype
        self.content_file = content_file

    def get_path(self):
        return self.path_value

    def get_title(self):
        return self.title_value or self.path_value

    def get_mimetype(self):
        return self.mimetype_value or "application/octet-stream"

    def get_contentprovider(self):
        return FileProvider(str(self.content_file))

    def get_hints(self):
        return {}


def _clean_path(path):
    """Return a path usable by the writer, or None for internal entries."""
    value = str(path)
    if value.startswith(("M/", "X/", "Z/")):
        return None
    if value.startswith("A/"):
        return value[2:]
    return value


def _as_bytes(value):
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return value.encode("utf-8")
    return str(value).encode("utf-8")


def _as_text(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _normalise_updates(updates):
    result = {}
    for key, value in (updates or {}).items():
        name = CONFIG_TO_METADATA.get(str(key).lower(), str(key))
        result[name] = _as_bytes(value)

    if "Name" in result:
        cleaned = sanitize_filename(_as_text(result["Name"]))
        result["Name"] = cleaned.encode("utf-8")

    if "Language" in result:
        language = _as_text(result["Language"]).strip()
        if not validate_language_code(language):
            logging.warning("Invalid language code '%s'. Using 'eng' as fallback.", language)
            result["Language"] = b"eng"
    return result


def illustration_sizes(archive):
    """Return illustration sizes without the deprecation warning of libzim 3.8."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        return archive.get_illustration_sizes()


def read_metadata(source):
    """Return {key: raw bytes} for every metadata entry in the archive."""
    archive = Archive(str(source))
    return {key: bytes(archive.get_metadata(key)) for key in archive.metadata_keys}


def metadata_profile(source):
    """Return a JSON-serialisable profile of the editable text metadata."""
    profile = {}
    for key, value in read_metadata(source).items():
        if key in SKIP_METADATA or key.startswith("Illustration_"):
            continue
        profile[key] = _as_text(value)
    return profile


def export_profile(source, output):
    """Write an existing archive's metadata to a reusable JSON profile."""
    destination = Path(output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with open(destination, "w", encoding="utf-8") as handle:
        json.dump(metadata_profile(source), handle, indent=2, ensure_ascii=False)
    return destination


def rewrite_zim(source, destination, updates=None):
    """Write ``source`` to ``destination`` with ``updates`` applied to metadata.

    The source archive is not modified. User entries, redirects, illustration
    sizes and the main page are preserved; libzim rebuilds its indexes.
    """
    source = Path(source)
    destination = Path(destination)
    if not source.is_file():
        raise FileNotFoundError(f"ZIM file not found: {source}")
    if destination.exists():
        raise ValueError(f"Output file already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    archive = Archive(str(source))
    normalised = _normalise_updates(updates)

    language = normalised.get("Language", archive.get_metadata("Language"))
    language = _as_text(language).strip()
    if not validate_language_code(language):
        logging.warning("Invalid language code '%s'. Using 'eng' as fallback.", language)
        language = "eng"
    normalised["Language"] = language.encode("utf-8")

    with tempfile.TemporaryDirectory() as scratch:
        scratch_dir = Path(scratch)
        with Creator(str(destination)).config_indexing(True, language) as creator:
            for index in range(archive.entry_count):
                entry = archive._get_entry_by_id(index)  # noqa: SLF001 - no public iterator
                path = _clean_path(entry.path)
                if path is None:
                    continue
                if entry.is_redirect:
                    target = _clean_path(entry.get_redirect_entry().path)
                    creator.add_redirection(path, entry.title, target, {})
                    continue
                item = entry.get_item()
                payload = scratch_dir / f"entry-{index}.bin"
                payload.write_bytes(bytes(item.content))
                creator.add_item(_FileItem(path, entry.title, item.mimetype, payload))

            for key in archive.metadata_keys:
                if key in SKIP_METADATA or key.startswith("Illustration_"):
                    continue
                creator.add_metadata(key, normalised.get(key, archive.get_metadata(key)))
            for key, value in normalised.items():
                if key not in archive.metadata_keys:
                    creator.add_metadata(key, value)

            for size in illustration_sizes(archive):
                illustration = archive.get_illustration_item(size)
                creator.add_illustration(size, bytes(illustration.content))

            main = archive.main_entry
            main_path = main.get_redirect_entry().path if main.is_redirect else main.path
            creator.set_mainpath(_clean_path(main_path) or main_path)

    return destination


def apply_profile(source, profile, destination):
    """Apply a JSON metadata profile (or config file) to an archive."""
    with open(profile, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Metadata profile must be a JSON object")
    return rewrite_zim(source, destination, data)


def replace_metadata(source, updates=None):
    """Rebuild an archive in place via a temporary sibling file."""
    source = Path(source)
    handle, temporary_name = tempfile.mkstemp(
        prefix=f".{source.stem}-", suffix=".zim", dir=str(source.parent)
    )
    os.close(handle)
    temporary = Path(temporary_name)
    temporary.unlink()
    try:
        rewrite_zim(source, temporary, updates)
        temporary.replace(source)
    finally:
        if temporary.exists():
            temporary.unlink()
    return source
