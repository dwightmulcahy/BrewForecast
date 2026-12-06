"""Validate explicit container identity without changing host ownership."""
import os
from pathlib import Path
import re
import tempfile


def validate_runtime(database, env=None):
    env = os.environ if env is None else env
    expected = env.get("BREWFORECAST_RUNTIME_IDENTITY")
    if expected is None:
        return
    if not re.fullmatch(r"[0-9]+:[0-9]+", expected):
        raise ValueError("Runtime identity must be numeric UID:GID")
    uid, gid = map(int, expected.split(":"))
    if not 0 < uid < 4294967295 or not 0 < gid < 4294967295:
        raise ValueError("Runtime UID and GID must be nonzero")
    if (os.geteuid(), os.getegid()) != (uid, gid):
        raise PermissionError("Runtime identity differs from configured UID:GID")
    path = Path(database)
    if path.exists() and not os.access(path, os.R_OK | os.W_OK):
        raise PermissionError("Database is not writable by configured user")
    # Actual creation catches mount permissions and ACLs, not just owner bits.
    with tempfile.TemporaryFile(dir=path.parent) as probe:
        probe.write(b"brewforecast")
        probe.flush()
