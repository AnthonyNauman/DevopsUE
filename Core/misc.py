import argparse
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

from .engine import find_engine, read_project


TEMP_DIRECTORIES = (
    "Intermediate",
    "DerivedDataCache",
    "Saved",
    "Binaries",
    ".vs",
    "Build",
    "Documentation",
)


def configured_project(project_root: Path) -> Path:
    config_file = project_root / "devopsue.json"
    try:
        config = json.loads(config_file.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise ValueError(f"{config_file} is missing. Run setup.py first.") from error
    except ValueError as error:
        raise ValueError(f"Cannot read {config_file}: {error}") from error

    filename = config.get("project_file") if isinstance(config, dict) else None
    if not isinstance(filename, str):
        raise ValueError(f"Set project_file to the .uproject filename in {config_file}.")
    name = Path(filename)
    if name.name != filename or name.suffix.lower() != ".uproject":
        raise ValueError(f"project_file in {config_file} must be a .uproject filename: {filename}")

    project = project_root / name
    if not project.is_file() or project.resolve().parent != project_root:
        raise ValueError(f"Expected a .uproject file inside {project_root}: {project}")
    return project


def generate_project_files(project_root: Path) -> int:
    parser = argparse.ArgumentParser(description="Generate IDE project files with UnrealBuildTool.")
    parser.add_argument(
        "--ue_path",
        metavar="DIR",
        help="Absolute path to the engine directory. Defaults to EngineAssociation, then UE_PATH.",
    )
    args = parser.parse_args()

    try:
        project = configured_project(project_root)
        engine, source = find_engine(read_project(project), args.ue_path)
        ubt = engine / "Engine/Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.exe"
        if not ubt.is_file():
            raise ValueError(f"UnrealBuildTool executable is missing: {ubt}")

        print(f"Unreal Engine ({source}): {engine}", flush=True)
        return subprocess.run(
            [str(ubt), "-ProjectFiles", f"-Project={project}", "-Game", "-Progress"],
            cwd=project_root,
        ).returncode
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def clean_target(path: Path, project_root: Path, is_directory: bool) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return

    if metadata.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("the path is a link or reparse point")
    if path.resolve(strict=True).parent != project_root:
        raise ValueError("the path is outside the project root")

    if is_directory:
        if not stat.S_ISDIR(metadata.st_mode):
            raise ValueError("expected a directory")
        shutil.rmtree(path)
    elif stat.S_ISREG(metadata.st_mode):
        path.unlink()
    else:
        return
    print(f"Removed: {path}")


def clean_intermediate_files(project_root: Path) -> int:
    parser = argparse.ArgumentParser(
        description="Clean generated files and build outputs from the Unreal Engine project root.",
        epilog=f"Removes these directories: {', '.join(TEMP_DIRECTORIES)}. Also removes root-level *.sln files.",
    )
    parser.parse_args()

    try:
        read_project(configured_project(project_root))
        targets = [(project_root / name, True) for name in TEMP_DIRECTORIES]
        targets.extend((path, False) for path in sorted(project_root.glob("*.sln")))
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1

    failed = False
    for path, is_directory in targets:
        try:
            clean_target(path, project_root, is_directory)
        except (OSError, ValueError) as error:
            print(f"Error removing {path}: {error}", file=sys.stderr)
            failed = True
    return int(failed)


def is_link(path: Path) -> bool:
    metadata = path.lstat()
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def format_all_files(project_root: Path) -> int:
    parser = argparse.ArgumentParser(description="Format .cpp, .h, .hpp, and .cs files under Source with clang-format.")
    parser.parse_args()

    def report_walk_error(error):
        raise error

    try:
        configured_project(project_root)
        source = project_root / "Source"
        files = []
        if source.is_dir() and not is_link(source):
            for directory, subdirs, names in os.walk(source, onerror=report_walk_error):
                folder = Path(directory)
                subdirs[:] = sorted(name for name in subdirs if not is_link(folder / name))
                for name in sorted(names):
                    path = folder / name
                    if path.suffix.lower() in {".cpp", ".h", ".hpp", ".cs"} and not is_link(path) and path.is_file():
                        files.append(path)
        if not files:
            print(f"No source files to format in {source}.")
            return 0

        formatter = shutil.which("clang-format")
        if formatter is None:
            raise ValueError("clang-format was not found on PATH.")
        exit_code = 0
        for path in files:
            print(f"Formatting {path.relative_to(project_root)}", flush=True)
            result = subprocess.run([formatter, "-i", str(path)], cwd=project_root)
            if result.returncode and not exit_code:
                exit_code = result.returncode
        return exit_code
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def update_submodules(project_root: Path) -> int:
    parser = argparse.ArgumentParser(description="Initialize and update Git submodules to their recorded commits.")
    parser.parse_args()
    try:
        configured_project(project_root)
        git = shutil.which("git")
        if git is None:
            raise ValueError("Git was not found on PATH.")
        index = subprocess.run(
            [git, "ls-files", "--stage", "-z", "--", "."],
            cwd=project_root,
            stdout=subprocess.PIPE,
        )
        if index.returncode:
            return index.returncode
        if not any(entry.startswith(b"160000 ") for entry in index.stdout.split(b"\0")):
            print(f"No Git submodules registered under {project_root}.")
            return 0
        return subprocess.run(
            [git, "submodule", "update", "--init", "--recursive", "--", "."],
            cwd=project_root,
        ).returncode
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
