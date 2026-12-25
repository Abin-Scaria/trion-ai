"""Restricted integration paths, protected files and atomic config replacement."""
import ctypes
import os
import stat
import struct
from ctypes import wintypes
from pathlib import Path
from uuid import uuid4

from backend.gateway_models import GatewayError
from backend.integration_config import MAX_CONFIG


def unsafe() -> GatewayError:
    return GatewayError("unsafe_path", "The integration path could not be verified safely.", 409)


def checked(path: Path, *, file: bool) -> os.stat_result | None:
    if not path.is_absolute() or ".." in path.parts or path.anchor.startswith("\\\\") or any(
            ":" in piece for piece in path.parts[1:]):
        raise unsafe()
    found = None
    for child in (*reversed(path.parents), path):
        try:
            found = child.lstat()
        except FileNotFoundError:
            return None
        if (stat.S_ISLNK(found.st_mode) or getattr(found, "st_file_attributes", 0) & 0x400
                or not (stat.S_ISREG(found.st_mode) if child == path and file else stat.S_ISDIR(found.st_mode))):
            raise unsafe()
        if child == path and file and found.st_nlink != 1:
            raise unsafe()
    return found


def read_file(path: Path, limit: int = MAX_CONFIG) -> bytes | None:
    original = checked(path, file=True)
    if original is None:
        return None
    with path.open("rb") as stream:
        if not os.path.samestat(original, os.fstat(stream.fileno())):
            raise unsafe()
        data = stream.read(limit + 1)
    current = checked(path, file=True)
    if current is None or not os.path.samestat(original, current):
        raise changed()
    if len(data) > limit:
        raise GatewayError("file_too_large", "The file exceeds the integration size limit.", 422)
    return data


def changed() -> GatewayError:
    return GatewayError("configuration_changed", "Configuration changed since review. Review it again.", 409)


def create_parents(directory: Path) -> None:
    if checked(directory, file=False) is not None:
        return
    create_parents(directory.parent)
    directory.mkdir(exist_ok=True)
    checked(directory, file=False)


def protect(path: Path, *, directory: bool = False) -> None:
    if os.name != "nt":
        os.chmod(path, 0o700 if directory else 0o600)
        return
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32")
    descriptor = ctypes.c_void_p()
    convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    convert.restype = wintypes.BOOL
    pointer = ctypes.POINTER(ctypes.c_void_p)
    extract = advapi.GetSecurityDescriptorDacl
    extract.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.BOOL), pointer, ctypes.POINTER(wintypes.BOOL)]
    extract.restype = wintypes.BOOL
    apply = advapi.SetNamedSecurityInfoW
    apply.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                      ctypes.c_void_p, ctypes.c_void_p]
    apply.restype = wintypes.DWORD
    fetch = advapi.GetNamedSecurityInfoW
    fetch.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD, pointer, pointer, pointer, pointer, pointer]
    fetch.restype = wintypes.DWORD
    control = advapi.GetSecurityDescriptorControl
    control.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    control.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    sddl = "D:P(A;OICI;FA;;;OW)" if directory else "D:P(A;;FA;;;OW)"
    if not convert(sddl, 1, ctypes.byref(descriptor), None):
        raise unsafe()
    actual = ctypes.c_void_p()
    try:
        expected_acl, actual_acl = ctypes.c_void_p(), ctypes.c_void_p()
        present, defaulted = wintypes.BOOL(), wintypes.BOOL()
        if not extract(descriptor, ctypes.byref(present), ctypes.byref(expected_acl), ctypes.byref(defaulted)) or not present:
            raise unsafe()
        # SE_FILE_OBJECT. Protect the DACL and then verify that Windows actually persisted it.
        if apply(str(path), 1, 0x80000004, None, None, expected_acl, None):
            raise unsafe()
        if fetch(str(path), 1, 4, None, None, ctypes.byref(actual_acl), None, ctypes.byref(actual)):
            raise unsafe()
        flags, revision = wintypes.WORD(), wintypes.DWORD()
        if (not control(actual, ctypes.byref(flags), ctypes.byref(revision)) or not flags.value & 0x1000
                or acl_entry(actual_acl) != acl_entry(expected_acl)):
            raise unsafe()
    finally:
        if actual:
            kernel.LocalFree(actual)
        kernel.LocalFree(descriptor)


def acl_entry(acl: ctypes.c_void_p) -> bytes:
    if not acl:
        raise unsafe()
    _, _, size, count, _ = struct.unpack("<BBHHH", ctypes.string_at(acl, 8))
    if count != 1 or size < 16 or size > 128:
        raise unsafe()
    return ctypes.string_at(acl.value + 8, size - 8)


def private_directory(directory: Path) -> None:
    create_parents(directory)
    protect(directory, directory=True)


def atomic_write(path: Path, data: bytes | None, expected: bytes | None) -> None:
    if read_file(path) != expected:
        raise changed()
    if data is None:
        if expected is not None:
            path.unlink()
        return
    create_parents(path.parent)
    temporary = path.parent / (".trion-" + uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            protect(temporary)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if read_file(path) != expected:
            raise changed()
        if expected is None and os.name == "nt":
            os.rename(temporary, path)
        elif os.name == "nt":
            replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
            replace.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                ctypes.c_void_p, ctypes.c_void_p]
            replace.restype = wintypes.BOOL
            if not replace(str(path), str(temporary), None, 0, None, None):
                raise GatewayError("configuration_unavailable", "Windows could not safely replace the file.", 409)
        else:
            os.replace(temporary, path)
    finally:
        if checked(temporary, file=True) is not None:
            temporary.unlink()
