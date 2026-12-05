"""Strict Docker-compatible SemVer tag validation and release alias selection."""
import argparse
import re
import subprocess

TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?", re.ASCII)


def parse_tag(tag):
    match = TAG.fullmatch(tag)
    if not match or len(tag) > 129:
        raise ValueError("Expected a v-prefixed Docker-compatible SemVer tag")
    major, minor, patch, pre = match.groups()
    if pre and any(part.isdigit() and len(part) > 1 and part.startswith("0") for part in pre.split(".")):
        raise ValueError("Numeric prerelease identifiers cannot have leading zeros")
    return (int(major), int(minor), int(patch)), pre


def policy(tag, tags):
    version, pre = parse_tag(tag)
    stable = []
    for other in tags:
        try:
            candidate, prerelease = parse_tag(other)
        except ValueError:
            continue
        if prerelease is None:
            stable.append(candidate)
    stable.append(version) if pre is None else None
    return {
        "version": tag[1:],
        "prerelease": str(pre is not None).lower(),
        "is_latest": str(pre is None and version == max(stable, default=version)).lower(),
        "publish_major": str(pre is None and version == max((v for v in stable if v[0] == version[0]), default=version)).lower(),
        "publish_minor": str(pre is None and version == max((v for v in stable if v[:2] == version[:2]), default=version)).lower(),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    args = parser.parse_args()
    try:
        parse_tag(args.tag)
    except ValueError as error:
        parser.error(str(error))
    tags = subprocess.check_output(["git", "tag", "--list"], text=True).splitlines()
    for key, value in policy(args.tag, tags).items():
        print(f"{key}={value}")


if __name__ == "__main__":
    main()
