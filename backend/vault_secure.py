"""Windows current-user DPAPI storage. Files contain only authenticated ciphertext."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path
from uuid import UUID, uuid4


class SecureStorageError(Exception):
    pass


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi(data: bytes, slot: UUID, *, decrypt: bool) -> bytes:
    if os.name != "nt":
        raise SecureStorageError
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    function = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    blob_ptr = ctypes.POINTER(DataBlob)
    function.argtypes = [blob_ptr, ctypes.c_void_p, blob_ptr, ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, blob_ptr]
    function.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    input_buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    entropy = b"TRION Vault v1" + slot.bytes
    entropy_buffer = (ctypes.c_ubyte * len(entropy)).from_buffer_copy(entropy)
    source = DataBlob(len(data), input_buffer)
    context = DataBlob(len(entropy), entropy_buffer)
    result = DataBlob()
    try:
        # UI forbidden. Omitting LOCAL_MACHINE binds protection to the user.
        if not function(ctypes.byref(source), None, ctypes.byref(context), None, None, 1, ctypes.byref(result)):
            raise SecureStorageError
        return ctypes.string_at(result.data, result.size)
    finally:
        ctypes.memset(input_buffer, 0, len(data))
        if result.data:
            ctypes.memset(result.data, 0, result.size)
            kernel32.LocalFree(result.data)


class DpapiStore:
    def __init__(self, folder: Path, max_ciphertext: int = 16_384) -> None:
        self.folder = folder
        self.max_ciphertext = max_ciphertext

    def put(self, slot: UUID, secret: str) -> None:
        ciphertext = _dpapi(secret.encode("utf-8"), slot, decrypt=False)
        temporary = self.folder / (uuid4().hex + ".tmp")
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with temporary.open("xb") as stream:
                stream.write(ciphertext)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.folder / (slot.hex + ".dpapi"))
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise SecureStorageError from None

    def get(self, slot: UUID) -> str:
        try:
            with (self.folder / (slot.hex + ".dpapi")).open("rb") as stream:
                encrypted = stream.read(self.max_ciphertext + 1)
            if not 0 < len(encrypted) <= self.max_ciphertext:
                raise SecureStorageError
            return _dpapi(encrypted, slot, decrypt=True).decode("utf-8")
        except (OSError, UnicodeError):
            raise SecureStorageError from None

    def delete(self, slot: UUID) -> None:
        try:
            (self.folder / (slot.hex + ".dpapi")).unlink(missing_ok=True)
        except OSError:
            raise SecureStorageError from None

    def purge_orphans(self, active: set[UUID]) -> None:
        try:
            if not self.folder.is_dir():
                return
            for path in self.folder.iterdir():
                if path.suffix not in (".dpapi", ".tmp"):
                    continue
                try:
                    slot = UUID(hex=path.stem)
                except ValueError:
                    continue
                if slot.hex == path.stem and (path.suffix == ".tmp" or slot not in active):
                    path.unlink(missing_ok=True)
        except OSError:
            raise SecureStorageError from None
