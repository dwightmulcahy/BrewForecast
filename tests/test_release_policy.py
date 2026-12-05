import subprocess
import sys
from pathlib import Path

import pytest

from scripts.release_policy import parse_tag, policy


@pytest.mark.parametrize("tag", [
    "1.2.3", "v01.2.3", "v1.02.3", "v1.2.03", "v1.2",
    "v1.2.3-", "v1.2.3-01", "v1.2.3-rc.01",
    "v1.2.3+build", "v1.2.3-rc..1", "v1.2.3-rc/1",
    "v1.2.3;echo", "v1.2.3-ñ", "v1.2.3-" + "a"*125,
])
def test_reject_invalid_tags(tag):
    with pytest.raises(ValueError):
        parse_tag(tag)


def test_valid_versions_and_prereleases():
    assert parse_tag("v0.0.0") == ((0, 0, 0), None)
    assert parse_tag("v1.2.3-rc.1") == ((1, 2, 3), "rc.1")
    assert parse_tag("v1.2.3-01alpha") == ((1, 2, 3), "01alpha")


def test_aliases_are_numeric_and_never_promote_prereleases():
    tags = ["v1.2.3", "v1.2.10", "v1.3.0", "v2.0.0", "v9.0.0-rc.1", "invalid"]
    assert policy("v1.2.3", tags) == dict(version="1.2.3", prerelease="false", is_latest="false", publish_major="false", publish_minor="false")
    assert policy("v1.2.10", tags)["publish_minor"] == "true"
    assert policy("v1.3.0", tags)["publish_major"] == "true"
    assert policy("v1.3.0", tags)["is_latest"] == "false"
    assert policy("v2.0.0", tags)["is_latest"] == "true"
    assert policy("v9.0.0-rc.1", tags) == dict(version="9.0.0-rc.1", prerelease="true", is_latest="false", publish_major="false", publish_minor="false")
    assert policy("v0.1.0", [])["is_latest"] == "true"


def test_cli(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/release_policy.py"
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    result = subprocess.run([sys.executable, str(script), "v1.0.0"], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert "is_latest=true" in result.stdout
    bad = subprocess.run([sys.executable, str(script), "v01.0.0"], cwd=tmp_path, capture_output=True, text=True)
    assert bad.returncode != 0
    assert not bad.stdout
