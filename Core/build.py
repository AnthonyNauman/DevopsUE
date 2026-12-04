import argparse
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys

from .engine import find_engine, read_project
from .misc import configured_project


PLATFORMS = ("Win64", "Linux")
CONFIGURATIONS = ("Development", "DebugGame", "Shipping")
TYPES = {"game": "Game", "client": "Client", "server": "Server", "client-with-server": "ClientWithServer"}


def settings(root):
    return json.loads((root / "devopsue.json").read_text(encoding="utf-8-sig"))


def archive_path(root, config, kind, platform, configuration):
    version = (root / "Version.txt").read_text(encoding="utf-8-sig").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", version) or version.endswith(".") or PureWindowsPath(version).is_reserved():
        raise ValueError("Version.txt must contain one version usable as a Windows directory name.")
    base = config.get("archive_dir", "Artifacts")
    if not isinstance(base, str) or not base.strip():
        raise ValueError("archive_dir must be a non-empty path in devopsue.json.")
    return root / base / version / f"{TYPES[kind]}-{platform}-{configuration}"


def build_arguments(project, kind, platform, configuration, archive):
    args = ["BuildCookRun", f"-project={project}", "-build", "-cook", "-skippackage", "-unattended", "-nop4"]
    if kind != "server":
        args += [f"-platform={platform}", f"-clientconfig={configuration}"]
    if kind in ("client", "client-with-server"):
        args.append("-client")
    if kind in ("server", "client-with-server"):
        args += ["-server", f"-serverplatform={platform}", f"-serverconfig={configuration}"]
    if kind == "server":
        args.append("-noclient")
    if archive is not None:
        args += ["-stage", "-pak", "-allmaps", "-archive", f"-archivedirectory={archive}"]
    return args


def run_uat(engine, root, arguments):
    script = engine / "Engine/Build/BatchFiles/RunUAT.bat"
    if not script.is_file():
        raise ValueError(f"RunUAT is missing: {script}")
    values = [str(script), *arguments]
    if any(any(char in value for char in '%"\r\n') for value in values):
        raise ValueError("RunUAT paths and arguments cannot contain percent signs, quotes, or newlines.")
    command = " ".join(f'"{value}"' for value in values)
    shell = os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe")
    return subprocess.run(f'"{shell}" /d /s /v:off /c "{command}"', executable=shell, cwd=root).returncode


def build(root, package_build):
    parser = argparse.ArgumentParser(description="Build, cook, and archive the project." if package_build else "Build and cook the project.")
    parser.add_argument("--type", choices=tuple(TYPES) if package_build else ("game", "client", "server"), default="game")
    parser.add_argument("--platform", choices=PLATFORMS)
    parser.add_argument("--configuration", choices=CONFIGURATIONS)
    parser.add_argument("--ue_path")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        config = settings(root)
        platform = args.platform or config.get("platform", "Win64")
        configuration = args.configuration or config.get("configuration", "Development")
        if platform not in PLATFORMS or configuration not in CONFIGURATIONS:
            raise ValueError("Unsupported platform or configuration in devopsue.json.")
        archive = archive_path(root, config, args.type, platform, configuration) if package_build else None
        engine, _ = find_engine(read_project(project), args.ue_path)
        if archive is not None:
            print(f"Archive: {archive}", flush=True)
        return run_uat(engine, root, build_arguments(project, args.type, platform, configuration, archive))
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def cook(root):
    return build(root, False)


def package(root):
    return build(root, True)


def repackage(root):
    parser = argparse.ArgumentParser(description="Resave Unreal packages in the project.")
    parser.add_argument("--ue_path")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        engine, _ = find_engine(read_project(project), args.ue_path)
        editor = engine / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
        if not editor.is_file():
            raise ValueError(f"Editor command-line executable is missing: {editor}")
        return subprocess.run([str(editor), str(project), "-run=ResavePackages", "-projectonly", "-unattended", "-nop4"], cwd=root).returncode
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
