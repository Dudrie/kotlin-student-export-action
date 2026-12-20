#!/usr/bin/env python3
"""Spielt ein Delta-ZIP oder -Verzeichnis sicher in ein bestehendes Projekt ein."""

import argparse
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

IGNORED_NAMES = {"__MACOSX", ".DS_Store", "Thumbs.db", ".gitkeep"}


def is_ignored(rel_path: Path) -> bool:
    return any(part in IGNORED_NAMES for part in rel_path.parts)


def files_have_same_content(file_a: Path, file_b: Path) -> bool:
    return file_a.read_bytes() == file_b.read_bytes()


def find_latest_zip(update_dir: Path) -> Path | None:
    """Sucht die zuletzt geänderte .zip-Datei im angegebenen Ordner."""
    if not update_dir.exists() or not update_dir.is_dir():
        print(f"Hinweis: Der Update-Ordner '{update_dir}' wurde nicht gefunden.")
        print("Lege die heruntergeladene .zip-Datei in den Ordner 'update/' und starte den Vorgang erneut.")
        return None

    zips = sorted(
        (p for p in update_dir.glob("*.zip") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not zips:
        print(f"Kein Update-ZIP im Ordner '{update_dir}' gefunden – es gibt aktuell nichts einzuspielen.")
        print("Falls du ein neues Update erhalten hast, lege die .zip-Datei in 'update/' ab und führe den Task erneut aus.")
        return None

    return zips[0]


def apply_from_directory(update_dir: Path, target_dir: Path, dry_run: bool = False) -> dict[str, int]:
    stats = {"added": 0, "unchanged": 0, "conflict_update": 0}

    for src_file in sorted(update_dir.rglob("*")):
        if not src_file.is_file():
            continue

        rel_path = src_file.relative_to(update_dir)
        if is_ignored(rel_path):
            continue

        dst_file = target_dir / rel_path

        if not dst_file.exists():
            print(f"[NEU]       {rel_path}")
            if not dry_run:
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, dst_file)
            stats["added"] += 1
        elif files_have_same_content(src_file, dst_file):
            print(f"[IDENTISCH] {rel_path} (übersprungen)")
            stats["unchanged"] += 1
        else:
            conflict_file = dst_file.with_name(f"{dst_file.name}.update")
            rel_conflict = conflict_file.relative_to(target_dir)
            print(f"[GESCHÜTZT] {rel_path} existiert bereits -> gespeichert als {rel_conflict}")
            if not dry_run:
                conflict_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, conflict_file)
            stats["conflict_update"] += 1

    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Spielt ein Delta-Paket (ZIP oder Ordner) in ein bestehendes Projekt ein, ohne bestehende Dateien zu überschreiben."
    )
    parser.add_argument(
        "--source",
        type=Path,
        help="Pfad zum Delta-ZIP oder entpackten Delta-Ordner",
    )
    parser.add_argument(
        "--from-update-dir",
        type=Path,
        help="Sucht automatisch die neueste .zip-Datei aus diesem Ordner (z. B. update)",
    )
    parser.add_argument(
        "--target",
        required=True,
        type=Path,
        help="Zielverzeichnis des bestehenden Schülerprojekts",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Nur anzeigen, was passieren würde, ohne Dateien zu schreiben",
    )
    args = parser.parse_args()

    if args.from_update_dir is not None:
        selected_zip = find_latest_zip(args.from_update_dir.resolve())
        if selected_zip is None:
            return 0
        source_path = selected_zip
    elif args.source is not None:
        source_path = args.source.resolve()
    else:
        print("Hinweis: Bitte entweder --source oder --from-update-dir angeben.")
        return 0

    target_dir = args.target.resolve()

    if not source_path.exists():
        print(f"Hinweis: Die angegebene Quelle wurde nicht gefunden: {source_path}")
        return 0

    print(f"Verwende Update-Quelle: {source_path}")

    if not args.dry_run:
        target_dir.mkdir(parents=True, exist_ok=True)

    try:
        if source_path.is_file() and source_path.suffix.lower() == ".zip":
            with tempfile.TemporaryDirectory(prefix="delta-apply-") as tmp_dir:
                tmp_path = Path(tmp_dir)
                with zipfile.ZipFile(source_path, "r") as zf:
                    zf.extractall(tmp_path)
                stats = apply_from_directory(tmp_path, target_dir, dry_run=args.dry_run)
        elif source_path.is_dir():
            stats = apply_from_directory(source_path, target_dir, dry_run=args.dry_run)
        else:
            print(f"Hinweis: Ungültige Quelle (erwartet wird ein Ordner oder eine .zip-Datei): {source_path}")
            return 0
    except zipfile.BadZipFile:
        print(f"Hinweis: '{source_path.name}' ist kein gültiges oder vollständiges ZIP-Archiv.")
        print("Bitte lade die Datei erneut herunter und versuche es noch einmal.")
        return 0

    print("\nZusammenfassung:")
    print(f"  Neu angelegt:         {stats['added']}")
    print(f"  Unverändert:          {stats['unchanged']}")
    print(f"  Als .update abgelegt: {stats['conflict_update']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())