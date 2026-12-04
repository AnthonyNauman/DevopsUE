import argparse
import json
from pathlib import Path
import re
import sys
from string import Template

from .misc import configured_project
from .project_settings import copyright_header, read_copyright


def create_target(root, kind):
    parser = argparse.ArgumentParser(description=f"Create an Unreal {kind} target.")
    parser.add_argument("--module", help="Primary game module when the project declares multiple modules.")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        destination = root / "Source" / f"{project.stem}{kind}.Target.cs"
        if destination.is_file():
            print(f"Already exists: {destination}")
            return 0
        descriptor = json.loads(project.read_text(encoding="utf-8-sig"))
        entries = descriptor.get("Modules", []) if isinstance(descriptor, dict) else None
        if not isinstance(entries, list):
            raise ValueError(f"Expected a valid Modules array in {project}.")
        modules = [module["Name"] for module in entries if isinstance(module, dict)
                   and module.get("Type") == "Runtime" and isinstance(module.get("Name"), str)]
        module = args.module or (project.stem if project.stem in modules else modules[0] if len(modules) == 1 else "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", project.stem) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", module):
            raise ValueError("Use a valid C# project name and specify the primary game module with --module.")
        template = Path(__file__).resolve().parents[1] / "Templates/GameModule.Target.cs.template"
        content = Template(template.read_text(encoding="utf-8")).substitute(project=project.stem, kind=kind, module=module)
        content = copyright_header(read_copyright(root), "//") + content
        destination.parent.mkdir(exist_ok=True)
        try:
            with destination.open("x", encoding="utf-8", newline="\n") as file:
                file.write(content)
        except FileExistsError:
            if not destination.is_file():
                raise
            print(f"Already exists: {destination}")
            return 0
        print(f"Created: {destination}")
        return 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def create_client_target(root):
    return create_target(root, "Client")


def create_server_target(root):
    return create_target(root, "Server")
