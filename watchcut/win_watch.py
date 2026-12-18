"""Execute a watch plan against the real Windows change-notification API.

The planner costs a plan in handles and exposed paths. This module runs the
plan for real: one ReadDirectoryChangesW handle per watch, all bound to a
single completion port, and counts the events Windows actually delivers.
That is what turns the planner output from a model into a measurement.

Windows only. Every other module in the package is portable.
"""

import ctypes
import ctypes.wintypes as wt
import os
import threading

FILE_LIST_DIRECTORY = 0x0001
FILE_SHARE_ALL = 0x0007
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE_VALUE = wt.HANDLE(-1).value

# The filter a source watcher cares about: names, directory names, sizes and
# write times. Attribute and security changes are left out, as chokidar and
# the notify crate also leave them out.
NOTIFY_FILTER = 0x001 | 0x002 | 0x008 | 0x010

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", wt.DWORD),
        ("OffsetHigh", wt.DWORD),
        ("hEvent", wt.HANDLE),
    ]


_k32.CreateFileW.restype = wt.HANDLE
_k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p,
                             wt.DWORD, wt.DWORD, wt.HANDLE]
_k32.CreateIoCompletionPort.restype = wt.HANDLE
_k32.CreateIoCompletionPort.argtypes = [wt.HANDLE, wt.HANDLE, ctypes.c_void_p, wt.DWORD]
_k32.GetQueuedCompletionStatus.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD),
                                           ctypes.POINTER(ctypes.c_void_p),
                                           ctypes.POINTER(ctypes.POINTER(OVERLAPPED)),
                                           wt.DWORD]
_k32.ReadDirectoryChangesW.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, wt.BOOL,
                                       wt.DWORD, ctypes.POINTER(wt.DWORD),
                                       ctypes.POINTER(OVERLAPPED), ctypes.c_void_p]
_k32.PostQueuedCompletionStatus.argtypes = [wt.HANDLE, wt.DWORD, ctypes.c_void_p,
                                            ctypes.POINTER(OVERLAPPED)]


class _Slot:
    __slots__ = ("handle", "rel", "recursive", "buf", "ovl", "index")

    def __init__(self, index, handle, rel, recursive, buffer_bytes):
        self.index = index
        self.handle = handle
        self.rel = rel
        self.recursive = recursive
        self.buf = ctypes.create_string_buffer(buffer_bytes)
        self.ovl = OVERLAPPED()


def _parse(buf, nbytes):
    """Walk a FILE_NOTIFY_INFORMATION chain into (action, name) pairs."""
    out, off = [], 0
    while off < nbytes:
        nxt = int.from_bytes(buf[off:off + 4], "little")
        action = int.from_bytes(buf[off + 4:off + 8], "little")
        nlen = int.from_bytes(buf[off + 8:off + 12], "little")
        name = buf[off + 12:off + 12 + nlen].decode("utf-16-le", "replace")
        out.append((action, name.replace("\\", "/")))
        if nxt == 0:
            break
        off += nxt
    return out


class PlanRunner:
    """Open one directory handle per watch and count delivered events.

    `buffer_bytes` is deliberately small by default. A plan with thousands of
    handles would otherwise reserve a 64 KB kernel buffer per handle, which is
    itself one of the costs a plan is chosen to avoid.
    """

    def __init__(self, root, plan, rules, buffer_bytes=4096):
        self.root = os.path.abspath(root)
        self.plan = plan
        self.rules = rules
        self.buffer_bytes = buffer_bytes
        self.slots = []
        self.port = None
        self.delivered = 0
        self.wanted = 0
        self.wasted = 0
        self.overflows = 0
        self.open_failures = 0
        self._thread = None
        self._stop = threading.Event()

    def __enter__(self):
        self.port = _k32.CreateIoCompletionPort(wt.HANDLE(INVALID_HANDLE_VALUE),
                                                wt.HANDLE(0), None, 0)
        for i, spec in enumerate(self.plan.watches):
            path = self.root if not spec.rel else os.path.join(self.root, *spec.rel.split("/"))
            h = _k32.CreateFileW(path, FILE_LIST_DIRECTORY, FILE_SHARE_ALL, None,
                                 OPEN_EXISTING,
                                 FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OVERLAPPED, None)
            if h == INVALID_HANDLE_VALUE or h is None:
                self.open_failures += 1
                continue
            slot = _Slot(len(self.slots), h, spec.rel, spec.recursive, self.buffer_bytes)
            _k32.CreateIoCompletionPort(wt.HANDLE(h), self.port,
                                        ctypes.c_void_p(slot.index), 0)
            self.slots.append(slot)
            self._arm(slot)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def _arm(self, slot):
        ctypes.memset(ctypes.byref(slot.ovl), 0, ctypes.sizeof(OVERLAPPED))
        _k32.ReadDirectoryChangesW(slot.handle, slot.buf, self.buffer_bytes,
                                   wt.BOOL(slot.recursive), NOTIFY_FILTER,
                                   None, ctypes.byref(slot.ovl), None)

    def _loop(self):
        nbytes = wt.DWORD(0)
        key = ctypes.c_void_p(0)
        povl = ctypes.POINTER(OVERLAPPED)()
        while not self._stop.is_set():
            ok = _k32.GetQueuedCompletionStatus(self.port, ctypes.byref(nbytes),
                                                ctypes.byref(key), ctypes.byref(povl), 250)
            if not ok and not povl:
                continue
            idx = key.value or 0
            if idx >= len(self.slots):
                continue
            slot = self.slots[idx]
            got = nbytes.value
            if got == 0:
                # Windows reports an overflowed buffer as a zero-length
                # completion: the events are gone and a rescan is the only fix.
                self.overflows += 1
            else:
                for _action, name in _parse(slot.buf.raw, got):
                    rel = name if not slot.rel else slot.rel + "/" + name
                    self.delivered += 1
                    if self.rules.interesting(rel):
                        self.wanted += 1
                    else:
                        self.wasted += 1
            self._arm(slot)

    def drain(self, seconds=1.0):
        self._stop.wait(seconds)

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3.0)
        for slot in self.slots:
            _k32.CancelIo(slot.handle)
            _k32.CloseHandle(slot.handle)
        if self.port:
            _k32.CloseHandle(self.port)
        return False
