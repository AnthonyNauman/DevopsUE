import json
import os
from pathlib import Path
import re


ENGINE_FILES = (
    Path("Engine/Build/Build.version"),
    Path("Engine/Binaries/Win64/UnrealEditor.exe"),
)


def read_project(project: Path) -> str:
    try:
        descriptor = json.loads(project.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"Cannot read .uproject JSON in {project}: {error}") from error
    if not isinstance(descriptor, dict):
        raise ValueError(f"Expected a JSON object in {project}.")
    association = descriptor.get("EngineAssociation")
    return association.strip() if isinstance(association, str) else ""


def registered_engine(association: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"SOFTWARE\Epic Games\Unreal Engine\Builds"
        ) as key:
            path, kind = winreg.QueryValueEx(key, association)
    except OSError:
        return None

    if kind == winreg.REG_EXPAND_SZ:
        return winreg.ExpandEnvironmentStrings(path)
    return path if kind == winreg.REG_SZ else None


def launcher_engine_locations(association: str) -> list[str]:
    program_data = os.environ.get("ProgramData")
    if not program_data or not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", association):
        return []

    manifest = Path(program_data) / "Epic/UnrealEngineLauncher/LauncherInstalled.dat"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []

    installations = data.get("InstallationList") if isinstance(data, dict) else None
    if not isinstance(installations, list):
        return []
    return [
        entry["InstallLocation"]
        for entry in installations
        if isinstance(entry, dict)
        and entry.get("AppName") == f"UE_{association}"
        and isinstance(entry.get("InstallLocation"), str)
        and entry["InstallLocation"].strip()
    ]


def find_engine(association: str, explicit_path: str | None = None) -> tuple[Path, str]:
    if explicit_path is not None:
        candidates = [(explicit_path, "--ue_path")]
    else:
        candidates = []
        if association:
            registry_path = registered_engine(association)
            if registry_path and registry_path.strip():
                candidates.append((registry_path, "Windows registry"))
            candidates.extend((path, "Epic Games Launcher") for path in launcher_engine_locations(association))

        environment_path = os.environ.get("UE_PATH", "").strip()
        if environment_path:
            candidates.append((environment_path, "UE_PATH"))

    failures = []
    for location, source in candidates:
        root = Path(location.strip())
        if not root.is_absolute():
            failures.append(f"{source} must supply an absolute path: {root}")
            continue
        try:
            missing = [file for file in ENGINE_FILES if not (root / file).is_file()]
        except OSError as error:
            failures.append(f"{source} points to an inaccessible directory ({root}): {error}")
            continue
        if not missing:
            return root, source
        names = ", ".join(file.as_posix() for file in missing)
        failures.append(f"{source} points to {root}, which is missing {names}.")

    if explicit_path is not None:
        raise ValueError(failures[0])

    hint = "Pass --ue_path or set UE_PATH to the absolute path of the directory that contains Engine."
    message = f"Cannot locate an Unreal Engine installation (EngineAssociation: {association or 'unset'})."
    raise ValueError("\n".join((message, *failures, hint)))
