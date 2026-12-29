"""Changing a lane's tab in Windows Terminal.

Konsole lets any program change a tab. In Windows Terminal only a program inside the tab can, by writing to it. So
`lane run`, which stays open there as the parent of the lane's Claude, listens on a named pipe and draws what the lane
watch asks for. The pipe's name is the tab's name, and it ends with the process ID of `lane run`. Windows removes the
pipe when that process ends, however it ends, so a pipe that's gone means a tab that has closed.

A request is JSON with any of: "colour", as #rrggbb; "percent", 0-100 or null for none; "title", or null for the tab's
own. The tab turns only those into escape sequences, so nothing else can be written to it.
"""
from __future__ import annotations

import contextlib
import ctypes
import json
import msvcrt
import os
import re
import threading
import time
from ctypes import c_uint32, c_void_p
from multiprocessing.connection import Client, Listener

PIPES = "\\\\.\\pipe\\"
PREFIX = "rz-lane-tab-"
TAB_COLOUR = 264        # the entry of Windows Terminal's colour table that a tab takes its colour from
VIRTUAL_TERMINAL = 4


# For the lane watch. These never raise: a tab can close at any moment.

def change(tab: str, **look) -> None:
    with contextlib.suppress(OSError, EOFError), Client(PIPES + tab, "AF_PIPE") as connection:
        connection.send_bytes(json.dumps(look).encode())


def open_tabs() -> set[str] | None:
    try:
        return {name for name in os.listdir(PIPES) if name.startswith(PREFIX)}
    except OSError:
        return None


# For `lane run`

def sequences(look: dict, own_title: str) -> str:
    text = ""
    if "colour" in look:
        red, green, blue = re.fullmatch(r"#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})", look["colour"]).groups()
        text += f"\x1b]4;{TAB_COLOUR};rgb:{red}/{green}/{blue}\x1b\\"
    if "percent" in look:
        percent = look["percent"]
        text += "\x1b]9;4;0\x07" if percent is None else f"\x1b]9;4;1;{max(0, min(100, int(percent)))}\x07"
    if "title" in look:
        text += "\x1b]0;" + "".join(c for c in look["title"] or own_title if c.isprintable()) + "\x07"
    return text


def draw(console, text: str) -> None:
    """Write to the tab, in one piece. Without the mode, the sequences would show as text."""
    handle, mode = c_void_p(msvcrt.get_osfhandle(console.fileno())), c_uint32()
    if not ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
        return
    if not mode.value & VIRTUAL_TERMINAL:
        ctypes.windll.kernel32.SetConsoleMode(handle, c_uint32(mode.value | VIRTUAL_TERMINAL))
    console.write(text)
    console.flush()


def serve(listener, console, own_title: str) -> None:
    while True:
        try:
            with listener.accept() as connection:
                if connection.poll(5):
                    draw(console, sequences(json.loads(connection.recv_bytes(10_000)), own_title))
        except (OSError, EOFError, ValueError, TypeError, AttributeError):
            time.sleep(0.1)     # a request that broke off or makes no sense: wait for the next


@contextlib.contextmanager
def drawn(title: str):
    """While this lasts, the lane watch can change the tab this runs in. Gives the tab's name, or None if this isn't
    Windows Terminal."""
    if not os.environ.get("WT_SESSION"):
        yield None
        return
    tab = f"{PREFIX}{os.getpid()}"
    console = open("CONOUT$", "w", encoding="utf-8", newline="")
    listener = Listener(PIPES + tab, "AF_PIPE")
    draw(console, sequences({"title": None}, title))
    # The thread, the pipe and the console last until the process ends, right after this
    threading.Thread(target=serve, args=(listener, console, title), daemon=True).start()
    try:
        yield tab
    finally:
        with contextlib.suppress(OSError):
            draw(console, sequences({"percent": None}, title))      # the tab stays open if Claude failed
