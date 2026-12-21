"""Resolve explicitly allowed credentials without mutating the process environment."""
import os
import re
import stat


MAX_SECRET_BYTES = 4096


def read_secret(env, name, *, default="", min_file_length=1):
    """Prefer a supplied file, rejecting ambiguity and malformed file values."""
    path_key = name + "_FILE"
    if path_key not in env:
        return env.get(name, default)
    if env.get(name):
        raise ValueError(f"Configure only one of {name} and {path_key}")
    try:
        fd = os.open(env[path_key], os.O_RDONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"{path_key} must reference a regular file")
            raw = stream.read(MAX_SECRET_BYTES + 1)
        value = raw.decode("utf-8")
    except (OSError, UnicodeError):
        raise ValueError(f"Cannot read {path_key} as a UTF-8 secret") from None
    if len(raw) > MAX_SECRET_BYTES:
        raise ValueError(f"{path_key} exceeds the secret size limit")
    if value.endswith("\r\n"):
        value = value[:-2]
    elif value.endswith("\n"):
        value = value[:-1]
    if not value.strip() or len(value) < min_file_length or re.search(r"[\x00-\x1f\x7f]", value):
        raise ValueError(f"{path_key} contains an invalid secret")
    return value


def smtp_credentials(env):
    username = read_secret(env, "SMTP_USERNAME")
    password = read_secret(env, "SMTP_PASSWORD")
    if bool(username) != bool(password):
        raise ValueError("Incomplete SMTP credentials")
    return username, password
