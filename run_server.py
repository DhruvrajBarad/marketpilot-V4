"""Persistent local MarketPilot launcher for Windows.
Keeps Windows awake while the local server is running and restarts Streamlit
if its process exits unexpectedly. It does not bypass hosting/network outages.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def prevent_system_sleep():
    if os.name != "nt":
        return None
    # ES_CONTINUOUS | ES_SYSTEM_REQUIRED: prevent system sleep, not display-off.
    return ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def main():
    if os.name == "nt":
        prevent_system_sleep()
    python = sys.executable
    command = [python, "-m", "streamlit", "run", "app.py", "--server.headless=true", "--server.address=0.0.0.0", "--server.port=8501", "--browser.gatherUsageStats=false"]
    print("MarketPilot persistent runner started. Keep this window open.", flush=True)
    print("Local URL: http://localhost:8501", flush=True)
    print("Network URL: http://<this-PC-LAN-IP>:8501", flush=True)
    print("Press Ctrl+C to stop MarketPilot.", flush=True)
    while True:
        try:
            result = subprocess.run(command, cwd=APP_DIR)
            if result.returncode == 0:
                print("Streamlit stopped normally. Restarting in 5 seconds...", flush=True)
            else:
                print(f"Streamlit exited with code {result.returncode}. Restarting in 5 seconds...", flush=True)
        except KeyboardInterrupt:
            print("MarketPilot stopped by user.", flush=True)
            break
        except Exception as exc:
            print(f"Runner error: {exc}. Retrying in 10 seconds...", flush=True)
            time.sleep(10)
            continue
        time.sleep(5)


if __name__ == "__main__":
    main()
