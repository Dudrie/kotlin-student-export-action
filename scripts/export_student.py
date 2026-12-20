#!/usr/bin/env python3
"""Exportiert ein Schulprojekt anhand eines Tags (none = Voll-Export aus src/, sonst Delta-Export)."""

import argparse
import json
import re
import shutil
from pathlib import Path

EXPORT_TAG_RE = re.compile(r"^\s*//\s*@student-export:\s*([A-Za-z0-9_-]+)\s*$")
FILE_RESET_RE = re.compile(r"^\s*//\s*@student-file-reset(?::\s*\"(.*)\")?\s*$")
BLOCK_START_RE = re.compile(r"^(\s*)//\s*@student-block-start(?::\s*\"(.*)\")?\s*$")
BLOCK_END_RE = re.compile(r"^\s*//\s*@student-block-end\s*$")
PACKAGE_RE = re.compile(r"^\s*package\s+[A-Za-z0-9_.]+\s*$")
EWH_LINE_RE = re.compile(r"^\s*//\s*EWH:.*$")
EWH_INLINE_RE = re.compile(r"\s*//\s*EWH:.*$")

EXCLUDED_DIRS = {".git", ".github", ".gradle", "build", ".idea", ".vscode", "musterloesungen"}
IGNORED_FILES = {".gitkeep"}
ROOT_BUILD_FILES = {
    "build.gradle.kts",
    "settings.gradle.kts",
    "gradle.properties",
    "gradlew",
    "gradlew.bat",
}
BUILD_DIRS = {
    Path("gradle/wrapper"),
}
VSCODE_BUILD_FILES = {
    "extensions.json",
    "tasks.json",
    "launch.json",
    "settings.json",
}
IDEA_BUILD_FILES = {
    Path("inspectionProfiles/Project_Default.xml"),
}
BUILD_SCRIPT_FILES = {
    Path("scripts/apply_lesson_update.py"),
}


def normalize_tag(raw_tag: str | None) -> str | None:
    if raw_tag is None:
        return None
    cleaned = raw_tag.strip()
    if not cleaned or cleaned.lower() in {"none", "-", "null"}:
        return None
    return cleaned


def has_matching_ancestor_folder(rel_from_src: Path, tag: str) -> bool:
    """Prüft, ob ein Ordner/Unterordner im relativen Pfad unter src/ mit dem Tag beginnt (case-insensitive)."""
    tag_lower = tag.lower()
    # rel_from_src.parts[:-1] enthält alle Ordnernamen auf dem Weg zur Datei
    return any(part.lower().startswith(tag_lower) for part in rel_from_src.parts[:-1])


def file_has_export_tag(file_path: Path, target_tag: str) -> bool:
    """Prüft, ob eine Datei einen passenden @student-export:<tag>-Kommentar enthält (case-insensitive)."""
    target_lower = target_tag.lower()
    try:
        content = file_path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return False

    for line in content.splitlines():
        match = EXPORT_TAG_RE.match(line)
        if match and match.group(1).lower() == target_lower:
            return True
    return False


def transform_kotlin_source(content: str) -> str:
    lines = content.splitlines()

    # 1. Gesamte Datei zurücksetzen, falls @student-file-reset gesetzt ist
    for line in lines:
        m = FILE_RESET_RE.match(line)
        if m:
            hint = (m.group(1) or "Aufgabe gemäß Arbeitsblatt bearbeiten.").strip()
            pkg_line = next((l.strip() for l in lines if PACKAGE_RE.match(l)), None)
            out = []
            if pkg_line:
                out.append(pkg_line)
                out.append("")
            out.append(f"// TODO: {hint}")
            return "\n".join(out) + "\n"

    # 2. Block-Marker, @student-export und EWH-Kommentare verarbeiten
    result: list[str] = []
    in_block = False
    block_indent = ""
    block_hint = ""

    for line in lines:
        if not in_block:
            start_match = BLOCK_START_RE.match(line)
            if start_match:
                in_block = True
                block_indent = start_match.group(1) or ""
                block_hint = (start_match.group(2) or "Aufgabe bearbeiten.").strip()
                continue

            if EWH_LINE_RE.match(line) or EXPORT_TAG_RE.match(line):
                continue

            result.append(EWH_INLINE_RE.sub("", line))
        else:
            if BLOCK_END_RE.match(line):
                result.append(f"{block_indent}// TODO: {block_hint}")
                in_block = False
                block_indent = ""
                block_hint = ""

    if in_block:
        raise ValueError("Unvollständiger Block: @student-block-start ohne @student-block-end gefunden.")

    return "\n".join(result) + ("\n" if result else "")


def is_ignored(path: Path, *, allow_ide_config: bool = False) -> bool:
    for part in path.parts:
        if allow_ide_config and part in {".vscode", ".idea"}:
            continue
        if part in EXCLUDED_DIRS:
            return True
    return path.name in IGNORED_FILES


def copy_file_with_transform(src_file: Path, dst_file: Path) -> None:
    if is_ignored(src_file):
        return
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    if src_file.suffix == ".kt":
        transformed = transform_kotlin_source(src_file.read_text(encoding="utf-8"))
        dst_file.write_text(transformed, encoding="utf-8")
    else:
        shutil.copy2(src_file, dst_file)


def copy_subtree_preserving_rel(src_path: Path, src_root: Path, out_dir: Path) -> None:
    if not src_path.exists() or is_ignored(src_path):
        return

    if src_path.is_file():
        rel = src_path.relative_to(src_root)
        copy_file_with_transform(src_path, out_dir / rel)
        return

    for item in src_path.rglob("*"):
        if is_ignored(item) or not item.is_file():
            continue
        rel = item.relative_to(src_root)
        copy_file_with_transform(item, out_dir / rel)


def resolve_optional_include(src_dir: Path, rel_str: str) -> Path:
    rel_path = Path(rel_str)
    direct = src_dir / rel_path
    if direct.exists():
        return direct

    kotlin_src = src_dir / "src" / "main" / "kotlin" / rel_path
    if kotlin_src.exists():
        return kotlin_src

    raise FileNotFoundError(f"Include-Pfad nicht gefunden: {direct} (auch nicht unter {kotlin_src})")


def copy_build_and_vscode_files(src_dir: Path, out_dir: Path) -> None:
    for filename in sorted(ROOT_BUILD_FILES):
        candidate = src_dir / filename
        if candidate.exists() and candidate.is_file() and not is_ignored(candidate):
            dst = out_dir / filename
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, dst)

    for rel_dir in sorted(BUILD_DIRS):
        src_subdir = src_dir / rel_dir
        if src_subdir.exists() and src_subdir.is_dir():
            dst_subdir = out_dir / rel_dir
            dst_subdir.mkdir(parents=True, exist_ok=True)
            for item in src_subdir.rglob("*"):
                if item.is_file() and not is_ignored(item):
                    rel_item = item.relative_to(src_subdir)
                    dst_item = dst_subdir / rel_item
                    dst_item.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, dst_item)

    vscode_src = src_dir / ".vscode"
    if vscode_src.exists() and vscode_src.is_dir():
        for filename in sorted(VSCODE_BUILD_FILES):
            candidate = vscode_src / filename
            if candidate.exists() and candidate.is_file() and not is_ignored(candidate, allow_ide_config=True):
                dst = out_dir / ".vscode" / filename
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, dst)

    idea_src = src_dir / ".idea"
    if idea_src.exists() and idea_src.is_dir():
        for rel_idea_file in sorted(IDEA_BUILD_FILES):
            candidate = idea_src / rel_idea_file
            if candidate.exists() and candidate.is_file() and not is_ignored(candidate, allow_ide_config=True):
                dst = out_dir / ".idea" / rel_idea_file
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(candidate, dst)

    for rel_script in sorted(BUILD_SCRIPT_FILES):
        candidate = src_dir / rel_script
        if candidate.exists() and candidate.is_file() and not is_ignored(candidate):
            dst = out_dir / rel_script
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(candidate, dst)


def write_vscode_workspace(src_dir: Path, out_dir: Path, workspace_name: str) -> None:
    clean_name = workspace_name.strip()
    if clean_name.endswith(".code-workspace"):
        clean_name = clean_name[: -len(".code-workspace")]
    if not clean_name:
        clean_name = out_dir.name

    settings: dict = {}
    src_settings = src_dir / ".vscode" / "settings.json"
    if src_settings.exists() and src_settings.is_file():
        settings = json.loads(src_settings.read_text(encoding="utf-8"))

    workspace_data = {
        "folders": [{"path": "."}],
        "settings": settings,
    }

    workspace_file = out_dir / f"{clean_name}.code-workspace"
    workspace_file.write_text(
        json.dumps(workspace_data, indent="\t", ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def export_by_tag(
    src_dir: Path,
    out_dir: Path,
    raw_tag: str | None,
    include_root_build: bool,
    extra_includes: list[str],
    workspace_name: str | None = None,
) -> None:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    tag = normalize_tag(raw_tag)
    src_root = src_dir / "src" if (src_dir / "src").exists() and (src_dir / "src").is_dir() else src_dir

    if tag is None:
        # Voll-Export aller nicht ausgeschlossenen Dateien unter src/
        for item in sorted(src_root.rglob("*")):
            if is_ignored(item) or not item.is_file():
                continue
            rel = item.relative_to(src_dir)
            copy_file_with_transform(item, out_dir / rel)
    else:
        # Delta-Export: Dateien in passenden Ordnern unter src/ ODER mit @student-export:<tag>
        for item in sorted(src_root.rglob("*")):
            if is_ignored(item) or not item.is_file():
                continue
            rel_from_src = item.relative_to(src_root)
            if has_matching_ancestor_folder(rel_from_src, tag) or file_has_export_tag(item, tag):
                rel = item.relative_to(src_dir)
                copy_file_with_transform(item, out_dir / rel)

    # Optional zusätzliche Sonder-Pfade (--include)
    for rel_str in extra_includes:
        resolved_inc = resolve_optional_include(src_dir, rel_str)
        copy_subtree_preserving_rel(resolved_inc, src_dir, out_dir)

    # Bei --with-build-files Build-/IDE-Dateien, Skripte, update/.gitkeep und .code-workspace anlegen
    if include_root_build:
        copy_build_and_vscode_files(src_dir, out_dir)
        update_dir = out_dir / "update"
        update_dir.mkdir(parents=True, exist_ok=True)
        (update_dir / ".gitkeep").write_text("", encoding="utf-8")
        write_vscode_workspace(src_dir, out_dir, workspace_name or out_dir.name)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exportiert ein Schulprojekt anhand eines Tags (none = alles in src/, sonst Delta)."
    )
    parser.add_argument("--src", required=True, type=Path, help="Quellverzeichnis des Projekts")
    parser.add_argument("--out", required=True, type=Path, help="Zielverzeichnis für den Export")
    parser.add_argument(
        "--tag",
        default="none",
        help="Export-Tag (z. B. ab02) oder none für alle Dateien in src/",
    )
    parser.add_argument(
        "--with-build-files",
        action="store_true",
        help="Kopiert Build-Dateien, gradle/wrapper, .vscode/.idea-Konfigurationen, apply_lesson_update.py, update/ und .code-workspace mit",
    )
    parser.add_argument(
        "--workspace-name",
        "--zip-name",
        dest="workspace_name",
        default=None,
        help="Basisname für die erzeugte <name>.code-workspace bei --with-build-files",
    )
    parser.add_argument(
        "--include",
        nargs="*",
        default=[],
        help="Optionale Sonderpfade für manuellen CLI-Sonderexport",
    )
    args = parser.parse_args()

    export_by_tag(
        src_dir=args.src.resolve(),
        out_dir=args.out.resolve(),
        raw_tag=args.tag,
        include_root_build=args.with_build_files,
        extra_includes=args.include,
        workspace_name=args.workspace_name,
    )


if __name__ == "__main__":
    main()