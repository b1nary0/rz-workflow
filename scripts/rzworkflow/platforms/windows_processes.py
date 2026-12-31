"""What processes.py needs from Windows: a snapshot of the processes, and the command line of each.

Asking for them through PowerShell takes about a second, too long for a watch that looks every second. This takes a few
milliseconds.
"""
from __future__ import annotations

import ctypes
from ctypes import POINTER, c_int, c_long, c_size_t, c_uint32, c_ushort, c_void_p, c_wchar

SNAPSHOT_PROCESSES = 2
QUERY_LIMITED_INFORMATION = 0x1000
COMMAND_LINE = 60       # PROCESSINFOCLASS
SYNCHRONIZE = 0x100000
LONGEST = 2 * 32768 + 64        # bytes: Windows' longest command line, and the UNICODE_STRING before it


class Entry(ctypes.Structure):
    """PROCESSENTRY32W"""
    _fields_ = [("size", c_uint32), ("usage", c_uint32), ("pid", c_uint32), ("heap", c_size_t), ("module", c_uint32),
                ("threads", c_uint32), ("parent", c_uint32), ("priority", c_long), ("flags", c_uint32),
                ("name", c_wchar * 260)]


class Text(ctypes.Structure):
    """UNICODE_STRING"""
    _fields_ = [("length", c_ushort), ("maximum", c_ushort), ("buffer", c_void_p)]


def library(name: str, functions):
    found = ctypes.WinDLL(name)
    for function, result, *arguments in functions:
        getattr(found, function).restype, getattr(found, function).argtypes = result, arguments
    return found


KERNEL = library("kernel32", (
    ("CreateToolhelp32Snapshot", c_void_p, c_uint32, c_uint32),
    ("Process32FirstW", c_int, c_void_p, POINTER(Entry)),
    ("Process32NextW", c_int, c_void_p, POINTER(Entry)),
    ("OpenProcess", c_void_p, c_uint32, c_int, c_uint32),
    ("WaitForSingleObject", c_uint32, c_void_p, c_uint32),
    ("CloseHandle", c_int, c_void_p)))
NT = library("ntdll", (
    ("NtQueryInformationProcess", c_long, c_void_p, c_int, c_void_p, c_uint32, c_void_p),))


def command_line(pid: int) -> str:
    process = KERNEL.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
    if not process:     # another user's, or it has ended
        return ""
    try:
        buffer = ctypes.create_string_buffer(LONGEST)
        if NT.NtQueryInformationProcess(process, COMMAND_LINE, buffer, LONGEST, None) != 0:
            return ""
        text = Text.from_buffer(buffer)
        return ctypes.wstring_at(text.buffer, text.length // 2) if text.length else ""
    finally:
        KERNEL.CloseHandle(process)


class Watched:
    """A process, for telling when it ends. The open handle keeps Windows from giving its ID to another one."""

    def __init__(self, pid: int):
        self.handle = KERNEL.OpenProcess(SYNCHRONIZE, False, pid)
        if not self.handle:
            raise ProcessLookupError(pid)

    def has_ended(self) -> bool:
        return KERNEL.WaitForSingleObject(self.handle, 0) == 0


def listed():
    """(ID, its parent's, name, command line) of each process. The name has no .exe."""
    snapshot = KERNEL.CreateToolhelp32Snapshot(SNAPSHOT_PROCESSES, 0)
    if snapshot in (None, c_void_p(-1).value):
        return
    try:
        entry = Entry(size=ctypes.sizeof(Entry))
        more = KERNEL.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            name = entry.name[:-4] if entry.name.lower().endswith(".exe") else entry.name
            yield str(entry.pid), str(entry.parent), name, command_line(entry.pid)
            more = KERNEL.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        KERNEL.CloseHandle(snapshot)
