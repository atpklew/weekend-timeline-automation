from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path


class SecretStoreError(RuntimeError):
    """Raised when a configured secret cannot be protected or retrieved."""


@dataclass(frozen=True)
class SecretLocation:
    provider: str
    path: Path | None = None


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


class WindowsDpapiSecretStore:
    """Protect a local secret with Windows DPAPI for the current user.

    The encrypted value can only be decrypted by the same Windows user profile
    on the same machine. The API key is never written to ``.env`` by this
    provider.
    """

    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    DESCRIPTION = "Weekend Timeline ServiceNow API key"
    _ENTROPY = b"ATPCO Weekend Timeline Automation v40"

    def __init__(
        self,
        path: Path,
        *,
        description: str | None = None,
        entropy: bytes | None = None,
    ):
        self.path = path
        self.description = description or self.DESCRIPTION
        self.entropy = entropy or self._ENTROPY

    @staticmethod
    def supported() -> bool:
        return os.name == "nt"

    @staticmethod
    def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
        buffer = ctypes.create_string_buffer(data)
        blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
        return blob, buffer

    def save(self, secret: str) -> SecretLocation:
        if not self.supported():
            raise SecretStoreError("Windows DPAPI is available only on Windows.")
        if not secret:
            raise SecretStoreError("The secret cannot be empty.")

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        input_blob, input_buffer = self._blob(secret.encode("utf-8"))
        entropy_blob, entropy_buffer = self._blob(self.entropy)
        output_blob = _DataBlob()
        # Keep buffers alive for the duration of the native call.
        _ = (input_buffer, entropy_buffer)
        result = crypt32.CryptProtectData(
            ctypes.byref(input_blob),
            self.description,
            ctypes.byref(entropy_blob),
            None,
            None,
            self.CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(output_blob),
        )
        if not result:
            raise SecretStoreError(f"Windows DPAPI could not protect the secret (error {ctypes.GetLastError()}).")
        try:
            encrypted = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32.LocalFree(output_blob.pbData)

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(self.path.suffix + ".tmp")
        temp_path.write_bytes(encrypted)
        temp_path.replace(self.path)
        return SecretLocation(provider="windows_dpapi", path=self.path)

    def load(self) -> str:
        if not self.supported():
            raise SecretStoreError("Windows DPAPI is available only on Windows.")
        if not self.path.exists():
            return ""

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        encrypted = self.path.read_bytes()
        input_blob, input_buffer = self._blob(encrypted)
        entropy_blob, entropy_buffer = self._blob(self.entropy)
        output_blob = _DataBlob()
        description = ctypes.c_wchar_p()
        _ = (input_buffer, entropy_buffer)
        result = crypt32.CryptUnprotectData(
            ctypes.byref(input_blob),
            ctypes.byref(description),
            ctypes.byref(entropy_blob),
            None,
            None,
            self.CRYPTPROTECT_UI_FORBIDDEN,
            ctypes.byref(output_blob),
        )
        if not result:
            raise SecretStoreError(f"Windows DPAPI could not decrypt the secret (error {ctypes.GetLastError()}).")
        try:
            plaintext = ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32.LocalFree(output_blob.pbData)
            if description:
                kernel32.LocalFree(description)
        try:
            return plaintext.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise SecretStoreError("The protected ServiceNow credential is unreadable.") from exc

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def resolve_secret(
    *,
    base_dir: Path,
    provider: str,
    file_path: str,
    environment_value: str,
) -> tuple[str, SecretLocation]:
    """Load the ServiceNow key from the approved local secret source.

    Environment variables remain supported for managed service deployments.
    On Windows desktop pilots the default is DPAPI so the key is not stored in
    plaintext in ``.env``.
    """

    if environment_value:
        return environment_value, SecretLocation(provider="environment")

    normalized = (provider or "dpapi").strip().lower()
    candidate = Path(file_path or "data/servicenow_key.dpapi")
    path = candidate if candidate.is_absolute() else base_dir / candidate
    if normalized in {"dpapi", "windows_dpapi"}:
        if not WindowsDpapiSecretStore.supported():
            return "", SecretLocation(provider="windows_dpapi", path=path)
        return WindowsDpapiSecretStore(path).load(), SecretLocation(provider="windows_dpapi", path=path)
    if normalized in {"environment", "env"}:
        return "", SecretLocation(provider="environment")
    raise SecretStoreError(f"Unsupported secret provider: {provider}")
