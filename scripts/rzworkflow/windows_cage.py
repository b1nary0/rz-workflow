"""What limits.py needs from Windows: a job object, which ends a process tree and caps its memory.

A job over its limit isn't ended: Windows refuses the memory, and the process may carry on with an error. So the job
reports to a completion port, and limits.py ends it.
"""
from __future__ import annotations

import ctypes
import subprocess
from ctypes import c_int64, c_size_t, c_uint32, c_uint64, c_void_p

from .limits import Cage

LIMIT_JOB_MEMORY, LIMIT_KILL_ON_JOB_CLOSE = 0x200, 0x2000
EXTENDED_LIMITS, COMPLETION_PORT = 9, 7     # JOBOBJECTINFOCLASS
MSG_JOB_MEMORY_LIMIT = 10


class ExtendedLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION, with its two inner structures written out."""
    _fields_ = [
        ("process_time", c_int64), ("job_time", c_int64), ("flags", c_uint32), ("minimum_working_set", c_size_t),
        ("maximum_working_set", c_size_t), ("active_processes", c_uint32), ("affinity", c_size_t),
        ("priority_class", c_uint32), ("scheduling_class", c_uint32),
        ("io_counters", c_uint64 * 6),
        ("process_memory", c_size_t), ("job_memory", c_size_t), ("peak_process_memory", c_size_t),
        ("peak_job_memory", c_size_t),
    ]


class CompletionPort(ctypes.Structure):
    """JOBOBJECT_ASSOCIATE_COMPLETION_PORT"""
    _fields_ = [("key", c_void_p), ("port", c_void_p)]


def kernel32():
    library = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, result, *arguments in (
            ("CreateJobObjectW", c_void_p, c_void_p, c_void_p),
            ("CreateIoCompletionPort", c_void_p, c_void_p, c_void_p, c_size_t, c_uint32),
            ("SetInformationJobObject", c_uint32, c_void_p, c_uint32, c_void_p, c_uint32),
            ("AssignProcessToJobObject", c_uint32, c_void_p, c_void_p),
            ("TerminateJobObject", c_uint32, c_void_p, c_uint32),
            ("GetQueuedCompletionStatus", c_uint32, c_void_p, c_void_p, c_void_p, c_void_p, c_uint32),
            ("CloseHandle", c_uint32, c_void_p)):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return library


class Job(Cage):
    """The process runs for a moment before it's in its job, and what it starts in that moment stays outside. A Python
    runner takes far longer to start anything."""

    def __init__(self, limit: int):
        self.windows, self.over = kernel32(), False
        self.job = self.check(self.windows.CreateJobObjectW(None, None))
        self.port = self.check(self.windows.CreateIoCompletionPort(c_void_p(-1), None, 0, 1))
        # Closing the job ends what's left in it, so nothing outlives rz-workflow, even if it's killed
        flags = LIMIT_KILL_ON_JOB_CLOSE | (LIMIT_JOB_MEMORY if limit else 0)
        limits = ExtendedLimits(flags=flags, job_memory=limit)
        for kind, value in ((EXTENDED_LIMITS, limits), (COMPLETION_PORT, CompletionPort(None, self.port))):
            self.check(self.windows.SetInformationJobObject(self.job, kind, ctypes.byref(value), ctypes.sizeof(value)))

    @staticmethod
    def check(result):
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())
        return result

    def start(self, arguments: list, **options) -> subprocess.Popen:
        super().start(arguments, **options)
        if not self.windows.AssignProcessToJobObject(self.job, int(self.process._handle)):
            error = ctypes.WinError(ctypes.get_last_error())
            if self.process.poll() is None:     # not because it has ended already
                self.process.kill()
                raise error
        return self.process

    def end(self) -> None:
        self.windows.TerminateJobObject(self.job, 1)
        self.process.wait()

    def full(self) -> bool:
        message, key, about = c_uint32(), c_void_p(), c_void_p()
        while self.windows.GetQueuedCompletionStatus(self.port, ctypes.byref(message), ctypes.byref(key),
                                                     ctypes.byref(about), 0):
            self.over = self.over or message.value == MSG_JOB_MEMORY_LIMIT
        return self.over

    def crash(self, code: int) -> str:
        """An unhandled exception's code, such as 0xc0000005, or 3 from abort()."""
        return "abort" if code == 3 else f"{code:#x}" if code >= 0x80000000 else ""

    def close(self) -> None:
        for handle in (self.job, self.port):
            self.windows.CloseHandle(handle)


def cage(limit: int) -> Cage:
    return Job(limit)
