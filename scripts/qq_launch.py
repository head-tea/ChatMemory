#!/usr/bin/env python3
"""
QQ Chat Export Launcher — auto-start NapCatQQ (QCE) and wait for OneBot API.

Mirrors wechat_launch.py pattern:
  - Check OneBot HTTP API (:3001) health
  - If not running, launch QCE via launcher-user.bat
  - Poll up to 90 seconds until API ready
"""
import subprocess
import time
import urllib.request
import urllib.error
import os
import sys
import platform

from config_loader import QCE_DIR, QCE_LAUNCHER, ONEBOT_API

# ── v1.3: Force UTF-8 on Windows to prevent console encoding issues ──
if sys.platform == "win32":
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

ONEBOT_API = ONEBOT_API.rstrip("/")
HEALTH_ENDPOINT = f"{ONEBOT_API}/get_login_info"


def is_api_ready():
    """Check if OneBot HTTP API is responding."""
    try:
        req = urllib.request.Request(
            HEALTH_ENDPOINT,
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def _find_qq_processes() -> list[str]:
    """Detect running QQ/NapCat processes that may block QCE injection."""
    try:
        result = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True, text=True,
            timeout=5,
        )
        processes = []
        for line in result.stdout.splitlines():
            lower = line.lower()
            if 'qq.exe' in lower or 'napcat' in lower:
                processes.append(line.strip())
        return processes
    except Exception:
        return []  # can't check → proceed anyway


def launch():
    """Ensure QCE + OneBot API are running.

    On Windows, launches QCE in a visible terminal so the user can scan QR.
    Checks for stale QQ processes before launching.
    Returns True if API is ready (was already or started successfully).
    """
    if is_api_ready():
        print("[QQ] OneBot API already running on :3001")
        return True

    if not os.path.isfile(QCE_LAUNCHER):
        print(f"[QQ] ERROR: launcher not found: {QCE_LAUNCHER}")
        print(f"[QQ] Download QCE from: https://github.com/shuakami/qq-chat-exporter/releases")
        print(f"[QQ] Extract to: {QCE_DIR}")
        return False

    # v1.3.1: check for stale QQ processes (but short-poll first —
    # QCE/NapCat might be restarting and API not ready yet)
    stale = _find_qq_processes()
    if stale:
        # Quick poll: maybe QCE just started and API is initializing
        for _ in range(5):
            time.sleep(1)
            if is_api_ready():
                print("[QQ] OneBot API came online during poll — proceeding")
                return True
        print(f"[QQ] WARNING: {len(stale)} QQ/NapCat process(es) still running!")
        for p in stale[:5]:
            print(f"  {p}")
        print("[QQ] QCE requires a clean QQ environment. Please:")
        print("[QQ]   1. Close ALL QQ client windows (tray menu -> Exit)")
        print("[QQ]   2. Or run: taskkill /f /im QQ.exe")
        print("[QQ] Then re-run this command.")
        return False

    print(f"[QQ] Starting QCE: {QCE_LAUNCHER} ...")
    try:
        # v1.3: Launch in visible window so user can scan QR code
        if platform.system() == "Windows":
            subprocess.Popen(
                ["cmd", "/c", "start", f'"{os.path.basename(QCE_LAUNCHER)}"', QCE_LAUNCHER],
                cwd=QCE_DIR,
                shell=False,
            )
        else:
            subprocess.Popen(
                QCE_LAUNCHER,
                shell=True,
                cwd=QCE_DIR,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
    except Exception as e:
        print(f"[QQ] Cannot launch QCE: {e}")
        return False

    print("[QQ] Waiting for OneBot API...", end="", flush=True)
    for i in range(90):
        time.sleep(1)
        if is_api_ready():
            print(" ready!")
            return True
        print(".", end="", flush=True)
    print(" timeout!")
    return False


if __name__ == "__main__":
    ok = launch()
    sys.exit(0 if ok else 1)
