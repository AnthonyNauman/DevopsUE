import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from Core.engine import find_engine, read_project
from Core.project_settings import copyright_header, read_copyright, update_copyright


ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "Templates"


def find_project(explicit_path: Path | None) -> Path:
    if explicit_path is not None:
        project = explicit_path.absolute()
        if project.suffix.lower() != ".uproject" or not project.is_file():
            raise ValueError(f"--project must point to an existing .uproject file: {project}")
        return project

    project_dir = ROOT.parent
    projects = sorted(project for project in project_dir.glob("*.uproject") if project.is_file())
    if not projects:
        raise ValueError(f"No .uproject file found in {project_dir}. Pass --project <file>.")
    if len(projects) > 1:
        names = ", ".join(project.name for project in projects)
        raise ValueError(f"Multiple .uproject files in {project_dir}: {names}. Pass --project <file>.")
    return projects[0]


def project_config(project: Path, test_prefix: str | None = None) -> bytes:
    if test_prefix is None:
        test_prefix = os.environ.get("TEST_NAMES", "").strip()
        if not test_prefix:
            test_prefix = "".join(letter for letter in project.stem if letter.isupper())
    test_names = test_prefix.strip()
    if not test_names:
        raise ValueError(f"No test prefix for {project.stem}. Pass a non-empty --test_prefix or set TEST_NAMES.")

    config = {
        "project_file": project.name,
        "test_names": test_names,
        "platform": "Win64",
        "configuration": "Development",
        "archive_dir": "Artifacts",
    }
    return (json.dumps(config, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_project_file(destination: Path, content: bytes, *, replace: bool = False) -> bool:
    # Publish a completed file. On Windows, rename preserves an existing destination.
    temporary = tempfile.NamedTemporaryFile(dir=destination.parent, delete=False)
    temporary_path = Path(temporary.name)
    try:
        with temporary:
            temporary.write(content)
        if replace:
            temporary_path.replace(destination)
        else:
            temporary_path.rename(destination)
    except FileExistsError:
        return False
    finally:
        temporary_path.unlink(missing_ok=True)
    return True


def update_gitignore(content: bytes, template: bytes) -> bytes:
    heading = b"# DevopsUE generated scripts and Python files"
    rules = template.split(heading, 1)[1].splitlines()
    existing = set(content.removeprefix(b"\xef\xbb\xbf").splitlines())
    missing = [rule for rule in rules if rule and rule not in existing]
    if not missing:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    prefix = content
    if prefix:
        prefix += newline if prefix.endswith(b"\n") else newline * 2
    return prefix + newline.join([heading, *missing, b""])


def install_project_files(project: Path, test_prefix: str | None = None, copyright: str | None = None) -> None:
    project_root = project.parent.resolve(strict=True)
    pending = {}
    updates = {}
    existing = []
    if copyright is None:
        notice = read_copyright(project_root)
    else:
        if any(character in copyright for character in "\r\n\x00") or len(copyright.splitlines()) > 1:
            raise ValueError("--copyright must be a single line of text.")
        notice = copyright.strip().removeprefix("//").lstrip()
        config = project_root / "Config/DefaultGame.ini"
        if config.resolve() != config:
            raise ValueError(f"Expected a local Unreal project settings file: {config}")
        if config.exists():
            content = config.read_bytes()
            updated = update_copyright(content, notice)
            if updated != content:
                updates[config] = updated
        else:
            pending[config] = update_copyright(b"", notice)

    script_header = copyright_header(notice, "#").encode("utf-8")
    paths = (
        Path("devopsue.json"),
        Path(".gitignore"),
        Path(".clang-format"),
        Path("Version.txt"),
        Path("Scripts/Misc/generate_project_files.py"),
        Path("Scripts/Misc/clean_intermediate_files.py"),
        Path("Scripts/Misc/format_all_files.py"),
        Path("Scripts/Misc/update_submodules.py"),
        Path("Scripts/Tests/run_tests.py"),
        Path("Scripts/Tests/create_test_file.py"),
        Path("Scripts/Tests/create_spec_file.py"),
        Path("Scripts/Cook/cook.py"),
        Path("Scripts/Package/package.py"),
        Path("Scripts/Package/repackage.py"),
        Path("Scripts/Targets/create_client_target.py"),
        Path("Scripts/Targets/create_server_target.py"),
        Path("Scripts/Run/run_client.py"),
        Path("Scripts/Run/run_2_clients.py"),
        Path("Scripts/Run/run_server.py"),
        Path("Scripts/Run/run_listen_server.py"),
        Path("Scripts/Run/run_server_2_clients.py"),
        Path("Scripts/Run/stop_multiplayer.py"),
    )
    for path in paths:
        destination = project_root / path
        if destination.parent.resolve() != destination.parent:
            raise ValueError(f"Expected a directory inside the project: {destination.parent}")
        if path.suffix == ".py":
            for directory in (destination.parent.parent, destination.parent):
                if directory.exists() and not directory.is_dir():
                    raise ValueError(f"Expected a directory: {directory}")
        if destination.is_file() or destination.is_symlink():
            if path.name == ".gitignore" and not destination.is_symlink():
                content = destination.read_bytes()
                updated = update_gitignore(content, (TEMPLATES / ".gitignore.template").read_bytes())
                if updated != content:
                    updates[destination] = updated
                    continue
            if path.parent == Path("Scripts/Misc") and destination.is_file() and not destination.is_symlink():
                content = destination.read_bytes()
                command = path.stem.encode("ascii")
                updated = re.sub(
                    rb"(?m)^([ \t]*)from (?:DevopsUE|devopsue)\.misc import (" + command + rb")(?=[ \t]*\r?$)",
                    rb"\1from Core.misc import \2",
                    content,
                )
                if updated != content:
                    updates[destination] = updated
                    continue
            existing.append(path)
            continue
        if destination.exists():
            raise ValueError(f"Cannot create {destination}: the path is already occupied.")
        if path.name == "devopsue.json":
            content = project_config(project, test_prefix)
        elif path.name == "Version.txt":
            content = b"0.1.0.0\n"
        else:
            content = (TEMPLATES / f"{path.name}.template").read_bytes()
            if path.suffix == ".py":
                try:
                    submodule_path = os.path.relpath(ROOT, destination.parent)
                except ValueError:
                    submodule_path = str(ROOT)
                content = script_header + content.replace(b"__DEVOPSUE_ROOT__", repr(submodule_path).encode("utf-8"))
        pending[destination] = content

    for directory in dict.fromkeys(path.parent for path in pending):
        directory.mkdir(parents=True, exist_ok=True)
    for path in existing:
        print(f"Already exists: {path.as_posix()}")
    for destination, content in pending.items():
        status = "Created" if write_project_file(destination, content) else "Already exists"
        print(f"{status}: {destination.relative_to(project_root).as_posix()}")
    for destination, content in updates.items():
        write_project_file(destination, content, replace=True)
        action = {
            ".gitignore": "Updated ignore rules",
            "DefaultGame.ini": "Updated copyright",
        }.get(destination.name, "Updated import")
        print(f"{action}: {destination.relative_to(project_root).as_posix()}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run this first after adding DevopsUE to an Unreal Engine project on Windows.\n"
            "Setup validates the project and engine, then creates any missing\n"
            "configuration files, Version.txt, and the commands in Scripts."
        ),
        epilog=(
            "Engine selection\n"
            "  Use --ue_path to select a specific engine. Otherwise, setup tries the\n"
            "  project's EngineAssociation, then the UE_PATH environment variable.\n"
            "\n"
            "Test prefix\n"
            "  For a new devopsue.json, setup uses --test_prefix, then TEST_NAMES,\n"
            "  then the uppercase letters in the project name (CardGameSystem -> CGS).\n"
            "  Edit test_names in devopsue.json to change an existing prefix."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--project",
        type=Path,
        metavar="FILE",
        help="Path to a .uproject file. By default, setup looks for a single .uproject next to the submodule.",
    )
    parser.add_argument(
        "--ue_path",
        metavar="DIR",
        help="Absolute path to the Unreal Engine installation directory that contains Engine.",
    )
    parser.add_argument(
        "--test_prefix",
        metavar="PREFIX",
        help="Test prefix to write when creating devopsue.json.",
    )
    parser.add_argument("--copyright", metavar="TEXT", help="Copyright notice for new source files and Unreal Project Settings.")
    args = parser.parse_args()

    try:
        if sys.platform != "win32":
            raise ValueError("DevopsUE setup requires Windows.")
        project = find_project(args.project)
        engine, source = find_engine(read_project(project), args.ue_path)
        print(f"Project: {project}")
        print(f"Unreal Engine ({source}): {engine}")
        install_project_files(project, args.test_prefix, args.copyright)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
