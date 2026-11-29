#!/usr/bin/env python3
"""Inspect and edit the metadata of an existing ZIM archive.

ZIM files are immutable, so ``edit`` rebuilds the archive with the same
content and new metadata. Use ``export`` to save a metadata profile once, then
``edit --profile`` to reuse it on any archive.
"""

import argparse
import json
import logging
import sys
from pathlib import Path

from converter import zim_editor

OVERRIDE_FLAGS = ("name", "title", "creator", "publisher", "description", "language", "date")


def _profile_updates(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Metadata profile must be a JSON object")
    known = set(zim_editor.CONFIG_TO_METADATA) | set(zim_editor.CONFIG_TO_METADATA.values())
    updates = {key: value for key, value in data.items() if str(key).lower() in known or key in known}
    ignored = sorted(set(data) - set(updates))
    if ignored:
        logging.warning("Ignoring non-metadata profile keys: %s", ", ".join(ignored))
    return updates


def _print_plan(source, destination, updates, replace):
    target = source if replace else destination
    print(f"Dry run: {source} -> {target}")
    if not updates:
        print("  No metadata changes requested")
    for key, value in sorted(updates.items()):
        print(f"  {key}: {value}")


def _build_parser():
    parser = argparse.ArgumentParser(
        description="Inspect and edit metadata of a ZIM archive without re-downloading the site.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  python3 zim_metadata.py show mysite.zim
  python3 zim_metadata.py export mysite.zim --output config/mysite-metadata.json
  python3 zim_metadata.py edit mysite.zim --title "My site" --output mysite-v2.zim
  python3 zim_metadata.py edit mysite.zim --profile config/mysite.json --replace
        """,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    show = subparsers.add_parser("show", help="Print the metadata of an archive")
    show.add_argument("zim_file", help="Path to the .zim file")
    show.add_argument("--json", action="store_true", help="Print metadata as JSON")

    export = subparsers.add_parser("export", help="Save metadata as a reusable JSON profile")
    export.add_argument("zim_file", help="Path to the .zim file")
    export.add_argument("--output", required=True, help="Profile path (JSON)")

    edit = subparsers.add_parser("edit", help="Rebuild an archive with updated metadata")
    edit.add_argument("zim_file", help="Path to the .zim file")
    edit.add_argument("--profile", help="JSON profile or config file with metadata values")
    for flag in OVERRIDE_FLAGS:
        edit.add_argument(f"--{flag}", dest=flag, help=f"Override {flag} metadata")
    edit.add_argument("--output", help="Destination .zim (default: <name>-edited.zim)")
    edit.add_argument("--replace", action="store_true", help="Replace the source archive in place")
    edit.add_argument("--force", action="store_true", help="Overwrite an existing output file")
    edit.add_argument("--dry-run", action="store_true", help="Print the changes without writing")
    return parser


def main(argv=None):
    parser = _build_parser()
    arguments = sys.argv[1:] if argv is None else argv
    if not arguments:
        parser.print_help()
        return 0
    args = parser.parse_args(arguments)
    source = Path(args.zim_file)

    try:
        if args.command == "show":
            profile = zim_editor.metadata_profile(source)
            if args.json:
                json.dump(profile, sys.stdout, indent=2, sort_keys=True, ensure_ascii=False)
                print()
            else:
                for key, value in sorted(profile.items()):
                    print(f"{key}: {value}")
            return 0

        if args.command == "export":
            destination = zim_editor.export_profile(source, args.output)
            print(f"Profile saved to: {destination}")
            return 0

        updates = {}
        if args.profile:
            updates.update(_profile_updates(args.profile))
        for flag in OVERRIDE_FLAGS:
            value = getattr(args, flag)
            if value is not None:
                updates[flag] = value

        destination = source if args.replace else (
            Path(args.output) if args.output else source.with_name(f"{source.stem}-edited.zim")
        )
        if args.dry_run:
            _print_plan(source, destination, updates, args.replace)
            return 0
        if not source.is_file():
            raise FileNotFoundError(f"ZIM file not found: {source}")
        if destination.exists() and not (args.force or args.replace):
            raise ValueError(f"Output file already exists: {destination}")

        if args.replace:
            result = zim_editor.replace_metadata(source, updates)
        else:
            result = zim_editor.rewrite_zim(source, destination, updates)
        print("ZIM written to:", result)
        return 0
    except (FileNotFoundError, ValueError, json.JSONDecodeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from error


if __name__ == "__main__":
    main()
