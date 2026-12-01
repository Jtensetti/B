"""Limit this study driver and its direct child to a two-process Windows job."""
import ctypes as c
from ctypes import wintypes as w


class BasicLimits(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_longlong), ("PerJobUserTimeLimit", c.c_longlong),
        ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t), ("ActiveProcessLimit", w.DWORD),
        ("Affinity", c.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD),
    ]


def limit_driver_and_child():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateJobObjectW
    create.argtypes, create.restype = (c.c_void_p, w.LPCWSTR), w.HANDLE
    set_info = kernel.SetInformationJobObject
    set_info.argtypes, set_info.restype = (w.HANDLE, c.c_int, c.c_void_p, w.DWORD), w.BOOL
    assign = kernel.AssignProcessToJobObject
    assign.argtypes, assign.restype = (w.HANDLE, w.HANDLE), w.BOOL
    current = kernel.GetCurrentProcess
    current.argtypes, current.restype = (), w.HANDLE
    job = create(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    limits = BasicLimits(LimitFlags=0x8, ActiveProcessLimit=2)  # JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    if not set_info(job, 2, c.byref(limits), c.sizeof(limits)) or not assign(job, current()):
        raise c.WinError(c.get_last_error())
    # The driver owns the job for the rest of its process lifetime. Its one
    # allowed child can start, and that process cannot create a third member.
    return job
