from unittest.mock import patch

import pytest

from brewforecast.runtime_identity import validate_runtime


def test_optional_runtime_identity(tmp_path):
    validate_runtime(tmp_path / "db", {})


@pytest.mark.parametrize("identity", ["root:root", "1000", "0:100", "1000:0",
                                      "-1:100", "4294967295:100"])
def test_invalid_runtime_identity(tmp_path, identity):
    with pytest.raises(ValueError):
        validate_runtime(tmp_path / "db", {"BREWFORECAST_RUNTIME_IDENTITY": identity})


def test_runtime_identity_and_mount(tmp_path):
    env = {"BREWFORECAST_RUNTIME_IDENTITY": "12345:12346"}
    path = tmp_path / "db"
    with patch("os.geteuid", return_value=12345), patch("os.getegid", return_value=12346):
        validate_runtime(path, env)
        path.touch()
        validate_runtime(path, env)
        with patch("os.access", return_value=False), pytest.raises(PermissionError):
            validate_runtime(path, env)
        with pytest.raises(FileNotFoundError):
            validate_runtime(tmp_path / "missing" / "db", env)
    with patch("os.geteuid", return_value=1000), patch("os.getegid", return_value=1000):
        with pytest.raises(PermissionError):
            validate_runtime(path, env)
