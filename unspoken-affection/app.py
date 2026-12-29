"""Entry point for 无言（Wuyan）.

Run with:  run.bat (or .venv/Scripts/python.exe app.py after setup.bat)
"""

from __future__ import annotations

import sys

from wuyan_desktop.ui import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
