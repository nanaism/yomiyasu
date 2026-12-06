#!/usr/bin/env python3
"""Build portable plugin and standalone skill ZIPs from the existing distribution.

No network or third-party Python packages are needed. Rule files are copied as
bytes; plugin identity/version come from the existing Claude plugin manifest.
"""
import argparse
import json
from pathlib import Path
import stat
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"


def files_under(directory: Path) -> dict[Path, bytes]:
    files = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory)
        if any(part.startswith(".") or part == "__pycache__" for part in relative.parts):
            continue
        if path.suffix in (".pyc", ".pyo"):
            continue
        if path.is_symlink():
            raise ValueError("Symlinks cannot be packaged: " + str(path))
        if path.is_file():
            files[relative] = path.read_bytes()
    return files


def package_files(root: Path) -> dict[Path, bytes]:
    """Refuse a distribution that differs from the files exercised by tests."""
    skill = root / "skills" / "yomiyasu"
    files = files_under(skill)
    for required in ("SKILL.md", "LICENSE", "UNICODE-LICENSE.txt",
                     "scripts/yomiyasu_lint.py", "scripts/yomiyasu_diff.py",
                     "scripts/yomiyasu_check.py", "scripts/yomiyasu_hook.py",
                     "scripts/markdown_visibility.py", "references/review-points.md"):
        if Path(required) not in files:
            raise ValueError("Missing skill resource: " + required)
    references = {path.relative_to("references"): data for path, data in files.items()
                  if path.parts[0] == "references"}
    if references != files_under(root / "references"):
        raise ValueError("references/ differs from skills/yomiyasu/references/")
    for relative, data in files.items():
        if relative.parts[0] == "scripts" or relative.as_posix() in ("LICENSE", "UNICODE-LICENSE.txt"):
            if (root / relative).read_bytes() != data:
                raise ValueError("Distribution differs from root copy: " + str(relative))
    return files


def portable_manifest(root: Path) -> dict:
    source = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    manifest = {"$schema": SCHEMA}
    for key in ("name", "version", "description", "author", "homepage", "repository", "license"):
        manifest[key] = source[key]
    if manifest["name"] != "yomiyasu" or source["skills"] != "./skills/":
        raise ValueError("Expected the existing yomiyasu plugin and ./skills/ layout")
    manifest["extensions"] = {"com.openai": {"interface": {
        "displayName": "yomiyasu",
        "shortDescription": "意味と条件を保って日本語を推敲",
        "longDescription": source["description"],
        "developerName": source["author"]["name"],
        "category": "Productivity",
        "capabilities": [],
        "defaultPrompt": "yomiyasu で、この原稿を推敲してください。",
    }}}
    return manifest


def write_zip(destination: Path, files: dict[Path, bytes]) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for relative, data in sorted(files.items()):
            entry = zipfile.ZipInfo(relative.as_posix(), date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, data, compresslevel=9)


def build(root: Path, output: Path) -> tuple[Path, Path]:
    # Validate and collect all inputs before writing either archive.
    files = package_files(root)
    manifest = portable_manifest(root)
    if output.resolve().is_relative_to(root.resolve() / "skills"):
        raise ValueError("Write archives outside skills/ to avoid packaging build output")
    plugin_files = {Path("yomiyasu/skills/yomiyasu") / path: data for path, data in files.items()}
    plugin_files[Path("yomiyasu/plugin.json")] = (
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    for name in ("LICENSE", "UNICODE-LICENSE.txt"):
        plugin_files[Path("yomiyasu") / name] = files[Path(name)]
    skill_files = {Path("yomiyasu") / path: data for path, data in files.items()}
    output.mkdir(parents=True, exist_ok=True)
    plugin_zip = output / "yomiyasu-plugin.zip"
    skill_zip = output / "yomiyasu-skill.zip"
    write_zip(plugin_zip, plugin_files)
    write_zip(skill_zip, skill_files)
    return plugin_zip, skill_zip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Directory outside skills/ for both ZIPs")
    args = parser.parse_args()
    try:
        for path in build(ROOT, args.output):
            print(path)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
