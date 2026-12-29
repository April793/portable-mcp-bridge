# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 3.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Source correlation with optional private, persistent local HMAC material.

Tags alone do not establish authorization: the separate source gate requires
explicit approved registration. No raw session identifier is persisted.
"""

import hashlib
import hmac
import os
import secrets
import stat
from pathlib import Path


def _load_persistent_key(key_path):
    path = Path(key_path).absolute()
    # Refuse indirect paths instead of silently following a link to key data.
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError("source_key_symlink")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        directory_stat = os.fstat(directory)
        if stat.S_IMODE(directory_stat.st_mode) != 0o700 or directory_stat.st_uid != os.getuid():
            raise ValueError("source_key_directory_permissions")

        def read_key():
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.getuid()
                ):
                    raise ValueError("source_key_file_permissions")
                key = stream.read(33)
            if len(key) != 32:
                raise ValueError("source_key_length")
            return key

        try:
            return read_key()
        except FileNotFoundError:
            pass
        temporary = ".source-key-" + secrets.token_hex(16)
        fd = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory
        )
        try:
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(secrets.token_bytes(32))
                stream.flush()
                os.fsync(stream.fileno())
            try:
                # Atomic publish without replacement: concurrent initializers
                # must all use the winner's complete key, never overwrite it.
                os.link(
                    temporary,
                    path.name,
                    src_dir_fd=directory,
                    dst_dir_fd=directory,
                    follow_symlinks=False,
                )
            except FileExistsError:
                pass
            os.fsync(directory)
        finally:
            os.unlink(temporary, dir_fd=directory)
        return read_key()
    finally:
        os.close(directory)


class SourceProbe:
    def __init__(self, secret=None, key_path=None):
        if secret is not None and key_path is not None:
            raise ValueError("source_key_configuration_conflict")
        self._persistent = key_path is not None
        self._secret = (
            _load_persistent_key(key_path)
            if self._persistent
            else secret
            if secret is not None
            else secrets.token_bytes(32)
        )
        self._key_id = (
            hashlib.sha256(b"portable/source-key-id/v1\x00" + self._secret).hexdigest()[:32]
            if self._persistent
            else None
        )

    def derive(self, purpose):
        return hmac.new(self._secret, b"portable/v2/" + purpose, hashlib.sha256).digest()

    def observe(self, meta):
        extras = meta if isinstance(meta, dict) else getattr(meta, "model_extra", None)
        extras = extras if isinstance(extras, dict) else {}
        present = "openai/session" in extras
        value = extras.get("openai/session")
        is_string = isinstance(value, str)
        encoded = b""
        if is_string and 0 < len(value) <= 4096:
            try:
                encoded = value.encode("utf-8")
            except UnicodeEncodeError:
                pass
        valid = 0 < len(encoded) <= 4096
        tag = hmac.new(self._secret, encoded, hashlib.sha256).hexdigest()[:32] if valid else None
        return {
            "session_meta_present": present,
            "session_meta_is_string": is_string,
            "session_tag": tag,
            "authorization_enforced": False,
            "scope": "persistent_session" if self._persistent else "correlation_only_same_boot",
            "source_key_id": self._key_id,
            "project_membership": "unknown",
        }
