"""Ask the beets container a question and read the JSON it prints.

The scripts that live in `/config` (inside the beets container on the NAS) do
the actual reading — mutagen and the library object are there, not on the Mac.
This module is the one place that knows how to reach them, so `sw_fetch.py` and
`yandex_watch.py` do not each grow their own ssh incantation.
"""
from __future__ import annotations

import json
import os
import subprocess

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=15",
        os.environ.get("MUSIC_EXPORT_NAS_HOST", "nas-root")]
SCRIPT = ("export PATH=$PATH:/usr/local/bin; docker exec -u abc beets "
          "python3 /config/%s")


def container_json(script: str, timeout: float = 600, empty=None):
    """Run `/config/<script>` in the beets container and parse its stdout."""
    proc = subprocess.run(SSH + [SCRIPT % script], capture_output=True, text=True,
                          timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or "%s failed" % script).strip()[:300])
    text = (proc.stdout or "").strip()
    if not text:
        return {} if empty is None else empty
    return json.loads(text)
