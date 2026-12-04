import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import json
import msvcrt
from pathlib import Path
import subprocess
import sys

from .build import CONFIGURATIONS, archive_path, settings
from .engine import find_engine, read_project
from .misc import configured_project


def port_number(text):
    port = int(text)
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("Port must be between 1 and 65535.")
    return port


def client_args(address, index, size):
    width, height = size
    return [address, "-windowed", f"-ResX={width}", f"-ResY={height}",
            f"-WinX={10 + index * (width + 10)}", "-WinY=50"]


def run_packaged(root, kind, clients=0):
    parser = argparse.ArgumentParser(description=f"Launch the packaged Windows {kind} build.")
    parser.add_argument("--configuration", choices=CONFIGURATIONS)
    parser.add_argument("--exe", type=Path)
    parser.add_argument("--port", type=port_number, default=7777)
    if clients:
        parser.add_argument("--host", default="127.0.0.1")
    elif kind == "game":
        parser.add_argument("--map", default="")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        if args.exe is None:
            config = settings(root)
            configuration = args.configuration or config.get("configuration", "Development")
            if configuration not in CONFIGURATIONS:
                raise ValueError("Unsupported configuration in devopsue.json.")
            suffix = {"game": "", "client": "Client", "server": "Server"}[kind]
            directory = archive_path(root, config, kind, "Win64", configuration)
            executable = directory / f"Windows{suffix}" / f"{project.stem}{suffix}.exe"
        else:
            executable = args.exe.absolute()
        if not executable.is_file():
            raise ValueError(f"Packaged executable is missing: {executable}. Build it first or pass --exe.")

        if clients:
            for index in range(clients):
                subprocess.Popen([str(executable), *client_args(f"{args.host}:{args.port}", index, (600, 600))], cwd=executable.parent)
        else:
            launch = [f"-port={args.port}", "-log"]
            if kind == "game":
                launch = [f"{args.map}?listen", *launch, "-windowed"]
            subprocess.Popen([str(executable), *launch], cwd=executable.parent)
        return 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


def run_client(root):
    return run_packaged(root, "client", 1)


def run_2_clients(root):
    return run_packaged(root, "client", 2)


def run_server(root):
    return run_packaged(root, "server")


def run_listen_server(root):
    return run_packaged(root, "game")


@contextmanager
def session_lock(root):
    directory = root / "Saved/DevopsUE"
    if directory.resolve() != directory:
        raise ValueError(f"Expected a local session directory: {directory}")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "Multiplayer.lock").open("a+b") as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        yield directory / "Multiplayer.json"


def process_stamp(pid, expected=None, stop=False):
    """Compare creation time on the same Windows handle used to stop the process."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    filetime = ctypes.POINTER(wintypes.FILETIME)
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, filetime, filetime, filetime, filetime]
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000 | 0x100000 | (1 if stop else 0), False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            raise ctypes.WinError(ctypes.get_last_error())
        stamp = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        if times[1].dwHighDateTime or times[1].dwLowDateTime or (expected is not None and stamp != expected):
            return None
        if stop:
            if not kernel.TerminateProcess(handle, 0):
                raise ctypes.WinError(ctypes.get_last_error())
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            if kernel.WaitForSingleObject(handle, 5000) != 0:
                raise OSError(f"Process {pid} did not exit after termination.")
        return stamp
    finally:
        kernel.CloseHandle(handle)


def session_records(state):
    try:
        records = json.loads(state.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(records, list) or not all(
        isinstance(entry, dict)
        and type(entry.get("pid")) is int and 0 < entry["pid"] <= 0xFFFFFFFF
        and type(entry.get("created")) is int and entry["created"] > 0
        for entry in records
    ):
        raise ValueError(f"Invalid multiplayer session file: {state}")
    return records


def save_session(state, records):
    pending = state.with_suffix(".tmp")
    pending.write_text(json.dumps(records), encoding="utf-8")
    pending.replace(state)


def run_server_2_clients(root):
    parser = argparse.ArgumentParser(description="Start a local Unreal Editor server and two clients.")
    parser.add_argument("--ue_path")
    parser.add_argument("--port", type=port_number, default=7777)
    parser.add_argument("--map")
    args = parser.parse_args()
    try:
        project = configured_project(root)
        engine, _ = find_engine(read_project(project), args.ue_path)
        editor = engine / "Engine/Binaries/Win64/UnrealEditor.exe"
        base = [str(editor), str(project)]
        server = [*base, *([args.map] if args.map else []), "-server", f"-port={args.port}", "-log", "LOG=Server.log"]
        clients = [[*base, *client_args(f"127.0.0.1:{args.port}", index, (950, 740)), "-game", "-log", f"LOG=Client{index + 1}.log"]
                   for index in range(2)]
        with session_lock(root) as state:
            if any(process_stamp(entry["pid"], entry["created"]) is not None for entry in session_records(state)):
                raise ValueError("A local session is already running. Run stop_multiplayer.py first.")
            processes = []
            records = []
            try:
                for index, command in enumerate([server, *clients]):
                    process = subprocess.Popen(command, cwd=root)
                    processes.append(process)
                    created = process_stamp(process.pid)
                    if created is None:
                        raise OSError(f"Unreal process {process.pid} exited during startup.")
                    records.append({"pid": process.pid, "created": created})
                    save_session(state, records)
                    if index == 0:
                        try:
                            code = process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            continue
                        raise OSError(f"Unreal server exited during startup (code {code}).")
            except BaseException:
                for process in reversed(processes):
                    if process.poll() is None:
                        try:
                            process.terminate()
                            process.wait(timeout=5)
                        except (OSError, subprocess.TimeoutExpired) as error:
                            print(f"Could not stop PID {process.pid}: {error}", file=sys.stderr)
                if all(process.poll() is not None for process in processes):
                    state.unlink(missing_ok=True)
                raise
        print("Started multiplayer session.")
        return 0
    except (OSError, ValueError, KeyboardInterrupt) as error:
        print(f"Error: {error or 'startup cancelled'}", file=sys.stderr)
        return 1


def stop_multiplayer(root):
    parser = argparse.ArgumentParser(description="Stop the project's local Unreal Editor multiplayer session.")
    parser.parse_args()
    try:
        configured_project(root)
        with session_lock(root) as state:
            remaining = []
            for entry in reversed(session_records(state)):
                try:
                    if process_stamp(entry["pid"], entry["created"], stop=True) is not None:
                        print(f"Stopped PID {entry['pid']}")
                except OSError as error:
                    print(f"Could not stop PID {entry['pid']}: {error}", file=sys.stderr)
                    remaining.append(entry)
            if remaining:
                save_session(state, list(reversed(remaining)))
                return 1
            state.unlink(missing_ok=True)
        return 0
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
