import argparse
import json
from pathlib import Path, PureWindowsPath
import re
from string import Template
import subprocess
import sys
import tempfile

from .build import settings
from .engine import find_engine, read_project
from .misc import configured_project
from .project_settings import copyright_header, read_copyright


TEMPLATES = Path(__file__).resolve().parents[1] / "Templates"
COUNTERS = ("succeeded", "succeededWithWarnings", "failed", "notRun", "inProcess")


def report_status(report: Path) -> int:
    if not report.is_file():
        raise ValueError(f"Unreal did not write {report}. See Tests.log for details.")
    data = json.loads(report.read_text(encoding="utf-8-sig"))
    counts = [data.get(key) if isinstance(data, dict) else None for key in COUNTERS]
    if any(type(value) is not int or value < 0 for value in counts):
        raise ValueError(f"Unexpected Unreal Automation report: {report}")
    passed, warnings, failed, not_run, running = counts
    print(f"Passed: {passed}; passed with warnings: {warnings}; failed: {failed}; not run: {not_run}; in progress: {running}")
    if not (passed or warnings or failed):
        print("No matching tests ran.", file=sys.stderr)
        return 1
    return int(bool(failed or not_run or running))


def run_tests(root: Path) -> int:
    parser = argparse.ArgumentParser(description="Run Unreal Automation Tests with an existing Editor build.")
    parser.add_argument("--filter", help="Unreal Automation filter. Defaults to test_names in devopsue.json.")
    parser.add_argument("--ue_path", help="Absolute path to the Unreal Engine installation.")
    parser.add_argument("--null-rhi", action="store_true", help="Run tests without rendering.")
    parser.add_argument("--timeout", type=int, default=1800, help="Timeout in seconds (default: 1800).")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive.")

    try:
        project = configured_project(root)
        selector = args.filter if args.filter is not None else settings(root).get("test_names")
        if not isinstance(selector, str) or not selector.strip() or any(char in selector for char in ';"\r\n\x00'):
            raise ValueError("Provide a valid Unreal Automation filter with --filter or test_names.")
        engine, _ = find_engine(read_project(project), args.ue_path)
        editor = engine / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
        if not editor.is_file():
            raise ValueError(f"Editor command-line executable is missing: {editor}")

        reports = root / "Saved/Automation"
        reports.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix="Run-", dir=reports))
        report = output / "index.json"
        print(f"Automation results: {output}", flush=True)
        command = [
            str(editor), str(project), "-unattended", "-nop4", "-nosplash", "-stdout", "-FullStdOutLogOutput",
            f"-ExecCmds=Automation RunTests {selector.strip()}",
            "-TestExit=Automation Test Queue Empty",
            f"-abslog={output / 'Tests.log'}", f"-ReportExportPath={output}",
        ]
        if args.null_rhi:
            command.append("-NullRHI")
        result = subprocess.run(command, cwd=root, timeout=args.timeout)
        if result.returncode:
            print(f"Unreal exited with code {result.returncode}.", file=sys.stderr)
        status = report_status(report) if report.is_file() or not result.returncode else 1
        return result.returncode or status
    except subprocess.TimeoutExpired:
        print(f"Error: Unreal Automation timed out after {args.timeout} seconds.", file=sys.stderr)
        return 1
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def module_directory(root: Path, project: Path, requested: str | None) -> Path:
    descriptor = json.loads(project.read_text(encoding="utf-8-sig"))
    entries = descriptor.get("Modules") if isinstance(descriptor, dict) else None
    modules = [entry["Name"] for entry in entries if isinstance(entry, dict)
               and isinstance(entry.get("Name"), str)] if isinstance(entries, list) else []
    module = requested
    if module is None:
        module = project.stem if project.stem in modules else modules[0] if len(modules) == 1 else None
    if module not in modules or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", module):
        raise ValueError("Select a project C++ module declared in .uproject using --module.")
    directory = root / "Source" / module
    if not directory.is_dir() or directory.resolve() != directory:
        raise ValueError(f"Expected a local C++ module directory: {directory}")
    return directory


def create_test(root: Path, spec: bool) -> int:
    parser = argparse.ArgumentParser(description=f"Generate an Unreal Automation {'Spec' if spec else 'Test'}.")
    parser.add_argument("name", help="C++ test name without a file extension.")
    parser.add_argument("--module")
    parser.add_argument("--path", type=Path, default=Path("Private/Tests"), help="Path relative to the module directory.")
    parser.add_argument("--category", help="Unreal test category. Defaults to test_names in devopsue.json.")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        module = module_directory(root, project, args.module)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", args.name) or PureWindowsPath(args.name).is_reserved():
            raise ValueError("The test name must be a C++ identifier and a valid Windows filename.")
        category = args.category if args.category is not None else settings(root).get("test_names")
        if not isinstance(category, str) or not re.fullmatch(r"[A-Za-z_0-9-]+(?:\.[A-Za-z_0-9-]+)*", category):
            raise ValueError("Specify a single dot-separated test category with --category.")
        directory = (module / args.path).resolve()
        if args.path.anchor or not directory.is_relative_to(module):
            raise ValueError("--path must be relative to the module and stay within it.")

        extensions = (".spec.cpp",) if spec else (".h", ".cpp")
        header = copyright_header(read_copyright(root), "//")
        files = {directory / f"{args.name}{ext}": header + Template(
            (TEMPLATES / f"Test{ext}.template").read_text(encoding="utf-8")
        ).substitute(name=args.name, category=category) for ext in extensions}
        for path in files:
            if path.exists() or path.is_symlink():
                raise ValueError(f"File already exists: {path}")
        directory.mkdir(parents=True, exist_ok=True)
        created = []
        try:
            for path, content in files.items():
                with path.open("x", encoding="utf-8", newline="\n") as file:
                    created.append(path)
                    file.write(content)
        except OSError:
            for path in created:
                path.unlink(missing_ok=True)
            raise
        for path in created:
            print(f"Created: {path}")
        return 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def create_test_file(root: Path) -> int:
    return create_test(root, spec=False)


def create_spec_file(root: Path) -> int:
    return create_test(root, spec=True)
