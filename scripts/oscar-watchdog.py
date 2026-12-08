#!/usr/bin/env python3
"""Five-minute local health check; restart only on a failed health probe."""
import json
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

URL = "http://127.0.0.1:8787/health"
UNIT = "oscar-dock.service"


def healthy():
    try:
        with urlopen(URL, timeout=4) as response:
            data = json.loads(response.read())
            return response.status == 200 and data.get("ok") is True
    except (OSError, ValueError, URLError):
        return False


if healthy():
    print("Oscar Dock healthy; no action")
    raise SystemExit(0)

print("Oscar Dock health probe failed; requesting service restart", file=sys.stderr)
result = subprocess.run(
    ["/usr/bin/systemctl", "restart", UNIT],
    check=False, timeout=30, capture_output=True, text=True,
)
time.sleep(2)
if result.returncode == 0 and healthy():
    print("Oscar Dock recovered")
    raise SystemExit(0)
print("Oscar Dock did not recover; inspect system journal", file=sys.stderr)
if result.stderr:
    print(result.stderr[-1000:], file=sys.stderr)
raise SystemExit(1)
