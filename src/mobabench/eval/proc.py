"""Process helpers for long offline runs."""
from __future__ import annotations

import sys


def full_speed() -> bool:
    """Ask Windows not to treat this process as throttled background work.

    A screening or batch run started from a window that is not in front is put
    into the power-saving quality-of-service class and gets roughly a tenth of a
    core per worker (measured: 1500 candidates in 17 min in front, over 50 min
    behind). This opts the current process, and nothing else, out of that class.
    No effect and no error on other systems.
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class State(ctypes.Structure):
            _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG),
                        ("StateMask", wintypes.ULONG)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                              wintypes.DWORD]
        state = State(1, 1, 0)      # version 1; control execution speed; do not throttle
        return bool(k32.SetProcessInformation(k32.GetCurrentProcess(), 4, ctypes.byref(state),
                                              ctypes.sizeof(state)))
    except Exception:               # an optimisation only: never fail a run over it
        return False
