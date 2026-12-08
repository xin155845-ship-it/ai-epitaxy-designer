"""Current-Windows-user DPAPI envelope. No plaintext fallback."""
import base64
import ctypes
import os
from ctypes import wintypes


class CredentialError(ValueError):
    pass


class WindowsVault:
    def _crypt(self, data: bytes, decrypt: bool) -> bytes:
        if os.name != 'nt':
            raise CredentialError('OS credential protection is unavailable')
        class Blob(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        source = Blob(len(data), buffer)
        target = Blob()
        crypt = ctypes.WinDLL('crypt32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        if decrypt:
            fn = crypt.CryptUnprotectData
            fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
            args = (ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
        else:
            fn = crypt.CryptProtectData
            fn.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
            args = (ctypes.byref(source), 'AI provider credentials', None, None, None, 1, ctypes.byref(target))
        fn.restype = wintypes.BOOL
        if not fn(*args):
            raise CredentialError('OS credential protection failed')
        try:
            return ctypes.string_at(target.pbData, target.cbData)
        finally:
            kernel.LocalFree(target.pbData)

    def protect(self, value: str) -> str:
        return 'dpapi:' + base64.b64encode(self._crypt(value.encode('utf-8'), False)).decode('ascii')

    def unprotect(self, value: str) -> str:
        if not value.startswith('dpapi:'):
            raise CredentialError('Invalid protected credential')
        try:
            return self._crypt(base64.b64decode(value[6:], validate=True), True).decode('utf-8')
        except (ValueError, UnicodeError) as exc:
            raise CredentialError('Cannot unlock credential') from None
