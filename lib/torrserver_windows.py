"""Launch the pinned TorrServer.exe on Windows (x64, x86)."""
import logging
import os
import socket
import subprocess

from lib.torrserver_linux import LOOPBACK, LinuxTorrServer

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_job_failure_logged = False


def _kill_on_close_job(process):
    """Put process in a new Job Object that kills it when the last job handle
    closes, which Windows also does when Kodi exits or crashes. Returns the
    job handle; raises OSError on failure."""
    if os.name != "nt":
        raise OSError("Job Objects need Windows")
    import ctypes
    from ctypes import wintypes

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BasicLimits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL

    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (
        kernel32.SetInformationJobObject(
            job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
            ctypes.byref(limits), ctypes.sizeof(limits))
        and kernel32.AssignProcessToJobObject(job, int(process._handle))
    ):
        error = ctypes.WinError(ctypes.get_last_error())
        _close_handle(job)
        raise error
    return job


def _close_handle(handle):
    import ctypes

    ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(handle))


class WindowsTorrServer(LinuxTorrServer):
    LABEL = "Windows"
    # A running TorrServer.exe locks its file: keep a verified copy instead of
    # replacing it from the bundle.
    REUSE_VERIFIED_CACHE = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._job = None

    def _port_occupied(self):
        # SO_REUSEADDR on Windows lets a bind succeed on a port in use.
        with socket.socket() as probe:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
            try:
                probe.bind((LOOPBACK, self.port))
            except OSError:
                return True
        return False

    def _make_executable(self, path):
        """Windows runs any .exe file; there is no mode bit to set."""

    def _argv(self, binary):
        return [binary, "--ip", self.listen_ip, "--port", str(self.port),
                "--path", self.data_dir, "--logpath", self.log_path]

    def _popen_options(self):
        return {"creationflags": CREATE_NO_WINDOW}

    def _spawned(self):
        global _job_failure_logged
        try:
            self._job = _kill_on_close_job(self._process)
        except Exception as exc:
            # Still our child and stop() ends it, but it may outlive Kodi.
            if not _job_failure_logged:
                _job_failure_logged = True
                logging.warning("Built-in Windows TorrServer: could not create the "
                                "Job Object (%s); TorrServer may outlive Kodi", exc)

    def stop(self):
        super().stop()
        job, self._job = self._job, None
        if job is not None:
            try:
                _close_handle(job)
            except Exception:
                logging.exception("Unable to close the Windows TorrServer Job Object")
