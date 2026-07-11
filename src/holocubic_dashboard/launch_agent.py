from __future__ import annotations

import os
from pathlib import Path
import plistlib
import subprocess
from typing import Callable, Optional, Sequence

SERVICE_LABEL = "local.holocubic.ai-dashboard.service"
LaunchctlRunner = Callable[[Sequence[str]], int]


def default_launch_agents_dir() -> Path:
    return Path.home() / "Library" / "LaunchAgents"


def service_plist_content(python_executable: Path, config_path: Path, runtime_dir: Path) -> str:
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    payload = {
        "Label": SERVICE_LABEL,
        "ProgramArguments": [
            str(Path(python_executable).expanduser().resolve()),
            "-m",
            "holocubic_dashboard",
            "serve",
            "--config",
            str(Path(config_path).expanduser().resolve()),
            "--runtime-dir",
            str(runtime_dir),
        ],
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ThrottleInterval": 30,
        "LimitLoadToSessionType": "Aqua",
        "ProcessType": "Background",
        "StandardOutPath": str(runtime_dir / "service.log"),
        "StandardErrorPath": str(runtime_dir / "service.log"),
    }
    return plistlib.dumps(payload, sort_keys=False).decode("utf-8")


def install_launch_agent(
    python_executable: Path,
    config_path: Path,
    runtime_dir: Path,
    *,
    launch_agents_dir: Optional[Path] = None,
    use_launchctl: bool = True,
    uid: Optional[int] = None,
    runner: Optional[LaunchctlRunner] = None,
) -> Path:
    python_executable = Path(python_executable).expanduser().resolve()
    config_path = Path(config_path).expanduser().resolve()
    runtime_dir = Path(runtime_dir).expanduser().resolve()
    if not python_executable.is_file():
        raise ValueError(f"Python executable not found: {python_executable}")
    if not config_path.is_file():
        raise ValueError(f"config file not found: {config_path}")
    runtime_dir.mkdir(parents=True, exist_ok=True)
    agents_dir = Path(launch_agents_dir or default_launch_agents_dir())
    agents_dir.mkdir(parents=True, exist_ok=True)
    plist_path = agents_dir / f"{SERVICE_LABEL}.plist"
    plist_path.write_text(service_plist_content(python_executable, config_path, runtime_dir), encoding="utf-8")
    if use_launchctl:
        launchctl = runner or _run_launchctl
        domain = f"gui/{uid if uid is not None else os.getuid()}"
        launchctl(["launchctl", "bootout", f"{domain}/{SERVICE_LABEL}"])
        result = launchctl(["launchctl", "bootstrap", domain, str(plist_path)])
        if result != 0:
            raise RuntimeError(f"launchctl bootstrap failed with exit code {result}")
    return plist_path


def uninstall_launch_agent(
    *,
    launch_agents_dir: Optional[Path] = None,
    use_launchctl: bool = True,
    uid: Optional[int] = None,
    runner: Optional[LaunchctlRunner] = None,
) -> bool:
    agents_dir = Path(launch_agents_dir or default_launch_agents_dir())
    plist_path = agents_dir / f"{SERVICE_LABEL}.plist"
    if use_launchctl:
        domain = f"gui/{uid if uid is not None else os.getuid()}"
        (runner or _run_launchctl)(["launchctl", "bootout", f"{domain}/{SERVICE_LABEL}"])
    try:
        plist_path.unlink()
    except FileNotFoundError:
        return False
    return True


def _run_launchctl(command: Sequence[str]) -> int:
    try:
        completed = subprocess.run(list(command), capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return 127
    except subprocess.TimeoutExpired:
        return 124
    return completed.returncode
