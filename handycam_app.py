#!/usr/bin/env python3
"""
Launcher for the Handycam Studio desktop app.

    python handycam_app.py

This is a thin wrapper so users can double-click / run one file. The GUI lives
in ``handycam/gui.py``; the command-line tool is ``python -m handycam``.
"""

from handycam.gui import main

if __name__ == "__main__":
    main()
