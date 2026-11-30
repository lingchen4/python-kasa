"""Update the TPAP fork and build its Home Assistant Marketplace release."""

import argparse
import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

FORK = "lingchen4/python-kasa"
UPSTREAM = "python-kasa/python-kasa"
BRANCH = "tpap-custom"
PR = "1592"
COMPONENT = Path("custom_components/tplink_tpap")
MANIFEST = COMPONENT / "manifest.json"
ASSET = "tplink_tpap.zip"
API = "https://api.github.com"
VERSION = re.compile(r"\d+\.\d+\.\d+")
VENDOR_NAMESPACE = "custom_components.tplink_tpap._vendor.kasa"


def run(*args, cwd=None, capture=False, **kwargs):
    """Run a release command without shell interpolation."""
    result = subprocess.run(  # noqa: S603
        args, cwd=cwd, check=True, text=True, capture_output=capture, **kwargs
    )
    return result.stdout.strip() if capture else None


def git(repo, *args, capture=False, **kwargs):
    """Run Git in the isolated release worktree."""
    return run(
        "git",
        "-c",
        "user.name=lingchen4",
        "-c",
        "user.email=52437459+lingchen4@users.noreply.github.com",
        *args,
        cwd=repo,
        capture=capture,
        **kwargs,
    )


def github(path, token=None, method="GET", payload=None, *, asset=None):
    """Call the GitHub API or its release asset upload endpoint."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "tpap-release"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if asset is not None:
        url = "https://uploads.github.com" + path
        body = asset.read_bytes()
        headers["Content-Type"] = "application/zip"
    else:
        url = API + path
        body = json.dumps(payload).encode() if payload is not None else None
        headers["Content-Type"] = "application/json"
    request = Request(url, data=body, headers=headers, method=method)  # noqa: S310
    try:
        with urlopen(request, timeout=60) as response:  # noqa: S310
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(
            f"GitHub {method} {path} returned HTTP {error.code}"
        ) from None


def get_token():
    """Read a token without printing it or putting it on the command line."""
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    credential = run(
        "git",
        "credential",
        "fill",
        capture=True,
        input=f"protocol=https\nhost=github.com\npath={FORK}.git\n\n",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    fields = dict(line.split("=", 1) for line in credential.splitlines())
    if not fields.get("password"):
        raise RuntimeError("Set GH_TOKEN or sign in to the GitHub credential helper.")
    return fields["password"]


def checkout(root, resume):
    """Pin upstream refs in a new worktree or open an existing release worktree."""
    repo = resume if resume else root / "python-kasa"
    print(f"Release worktree: {repo}", flush=True)
    if not resume:
        run(
            "git",
            "clone",
            "--branch",
            BRANCH,
            f"https://github.com/{FORK}.git",
            str(repo),
        )
        git(repo, "remote", "add", "upstream", f"https://github.com/{UPSTREAM}.git")
        tag = github(f"/repos/{UPSTREAM}/releases/latest")["tag_name"]
        if not VERSION.fullmatch(tag):
            raise RuntimeError(f"Unexpected upstream release tag: {tag}")
        git(
            repo,
            "fetch",
            "upstream",
            f"refs/tags/{tag}:refs/tags/{tag}",
            f"refs/pull/{PR}/head:refs/remotes/upstream/tpap-pr",
        )
        git(repo, "config", "tpap-release.upstream-tag", tag)
        git(
            repo,
            "config",
            "tpap-release.base",
            git(repo, "rev-parse", "HEAD", capture=True),
        )
    if (
        git(repo, "remote", "get-url", "origin", capture=True)
        != f"https://github.com/{FORK}.git"
    ):
        raise RuntimeError("The release worktree must point to the configured fork.")
    if git(repo, "branch", "--show-current", capture=True) != BRANCH:
        raise RuntimeError(f"The release worktree must be on {BRANCH}.")
    if git(repo, "status", "--porcelain", capture=True):
        raise RuntimeError(
            "Finish and commit the changes in the release worktree first."
        )
    return repo


def update_vendor(repo, upstream_tag, version):
    """Copy tracked library sources into the integration's private namespace."""
    vendor = repo / COMPONENT / "_vendor"
    target = vendor / "kasa"
    files = git(repo, "ls-files", "kasa", capture=True).splitlines()
    shutil.rmtree(target)
    for name in files:
        relative = Path(name)
        dest = vendor / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        source = repo / relative
        if source.suffix not in (".py", ".pyi"):
            shutil.copyfile(source, dest)
            continue
        code = source.read_text(encoding="utf-8")
        if re.search(r"^\s*import kasa\b", code, flags=re.MULTILINE):
            raise RuntimeError(f"Unsupported import style in {name}")
        code = re.sub(
            r"^(\s*from )kasa(?=[.\s])",
            rf"\g<1>{VENDOR_NAMESPACE}",
            code,
            flags=re.MULTILINE,
        )
        if name == "kasa/__init__.py":
            original = 'version("python-kasa")'
            if code.count(original) != 1:
                raise RuntimeError(
                    "Upstream changed how the package version is loaded."
                )
            code = code.replace("from importlib.metadata import version\n", "")
            code = code.replace(original, f'"{upstream_tag}+tpap.{version}"')
        compile(code, name, "exec")
        dest.write_text(code, encoding="utf-8")
    shutil.copyfile(repo / "LICENSE", vendor / "LICENSE.python-kasa")


VENDOR_SMOKE = """
import asyncio
from importlib import import_module
from pathlib import Path
from types import ModuleType
import sys

root = Path("custom_components").resolve()
for name, directory in (
    ("custom_components", root),
    ("custom_components.tplink_tpap", root / "tplink_tpap"),
):
    module = ModuleType(name)
    module.__path__ = [str(directory)]
    sys.modules[name] = module
    if "." in name:
        parent, child = name.rsplit(".", 1)
        setattr(sys.modules[parent], child, module)

prefix = "custom_components.tplink_tpap._vendor.kasa"
library = import_module(prefix)
assert library.Device is not import_module("kasa").Device
factory = import_module(prefix + ".device_factory")
config = import_module(prefix + ".deviceconfig")
transport = import_module(prefix + ".transports.tpaptransport")

async def check():
    params = config.DeviceConnectionParameters.from_values(
        "SMART.KASASWITCH", "TPAP", tpap=config.TpapParameters(port=80, pake=[2])
    )
    params = config.DeviceConnectionParameters.from_dict(params.to_dict())
    device = config.DeviceConfig("192.0.2.1", connection_type=params)
    protocol = factory.get_protocol(device)
    assert isinstance(protocol._transport, transport.TpapTransport)
    await protocol.close()

asyncio.run(check())
"""

ZIP_SMOKE = """
import sys
from zipfile import ZipFile

with ZipFile(sys.argv[1]) as archive:
    for name in archive.namelist():
        if name.endswith(".py"):
            compile(archive.read(name), name, "exec")
"""


def verify_and_pack(repo, root, version, python):
    """Run tests and generate a reproducible Marketplace ZIP."""
    uv = ["uv", "run", "--locked"]
    if python:
        uv.extend(["--python", python])
    run("uv", "lock", "--check", cwd=repo)
    log = root / "pytest.log"
    print(f"Running tests. Full output: {log}", flush=True)
    with log.open("w", encoding="utf-8") as output:
        result = subprocess.run(  # noqa: S603
            [*uv, "pytest", "-q", "-n", "4", "--disable-warnings"],
            cwd=repo,
            stdout=output,
            stderr=subprocess.STDOUT,
            check=False,
        )
    summary = log.read_text(encoding="utf-8").splitlines()
    if summary:
        print(summary[-1], flush=True)
    result.check_returncode()
    run(*uv, "python", "-c", VENDOR_SMOKE, cwd=repo)
    asset = root / ASSET
    with ZipFile(asset, "w") as archive:
        paths = git(repo, "ls-files", str(COMPONENT), capture=True).splitlines()
        for name in paths:
            file = Path(name)
            entry = ZipInfo(file.relative_to(COMPONENT).as_posix())
            entry.external_attr = 0o100644 << 16
            archive.writestr(
                entry, (repo / file).read_bytes(), compress_type=ZIP_DEFLATED
            )
    with ZipFile(asset) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if (
            archive.testzip() is not None
            or manifest["version"] != version
            or manifest["domain"] != "tplink_tpap"
        ):
            raise RuntimeError("The Marketplace ZIP failed validation.")
    run(*uv, "python", "-c", ZIP_SMOKE, str(asset), cwd=repo)
    return asset


def publish(repo, asset, version, tag, pr):
    """Push the exact tested commit, verify the draft asset, and publish."""
    token = get_token()
    route = f"/repos/{FORK}/releases"
    if not github(f"/repos/{FORK}", token).get("permissions", {}).get("push"):
        raise RuntimeError(
            "The GitHub credential cannot publish releases to this fork."
        )
    release_tag = f"v{version}"
    commit = git(repo, "rev-parse", "HEAD", capture=True)
    if not git(repo, "tag", "--list", release_tag, capture=True):
        git(repo, "tag", release_tag, commit)
    if git(repo, "rev-parse", release_tag, capture=True) != commit:
        raise RuntimeError(f"Existing tag {release_tag} points to a different commit.")
    authorization = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    git(
        repo,
        "push",
        "--atomic",
        "origin",
        f"HEAD:refs/heads/{BRANCH}",
        f"refs/tags/{release_tag}:refs/tags/{release_tag}",
        env={
            **os.environ,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {authorization}",
            "GIT_TERMINAL_PROMPT": "0",
        },
    )
    release = next(
        (
            item
            for item in github(route + "?per_page=100", token)
            if item["tag_name"] == release_tag
        ),
        None,
    )
    if release is None:
        release = github(
            route,
            token,
            "POST",
            {
                "tag_name": release_tag,
                "target_commitish": commit,
                "name": f"TP-Link Smart Home (TPAP) {release_tag}",
                "body": (
                    f"Includes python-kasa {tag} and TPAP PR #{PR} at {pr[:12]}.\n\n"
                    f"Marketplace asset: {ASSET}"
                ),
                "draft": True,
            },
        )
    upload_route = f"{route}/{release['id']}/assets"
    stored = next(
        (item for item in github(upload_route, token) if item["name"] == ASSET), None
    )
    if stored is None:
        if not release["draft"]:
            raise RuntimeError(
                "The published release is missing its Marketplace asset."
            )
        stored = github(
            upload_route + "?" + urlencode({"name": ASSET}), token, "POST", asset=asset
        )
    digest = "sha256:" + hashlib.sha256(asset.read_bytes()).hexdigest()
    if stored.get("state") != "uploaded" or stored.get("digest") != digest:
        raise RuntimeError(
            "GitHub did not return the expected ZIP checksum. Review the draft."
        )
    if release["draft"]:
        release = github(
            f"{route}/{release['id']}",
            token,
            "PATCH",
            {"draft": False, "make_latest": "true"},
        )
    if release["draft"]:
        raise RuntimeError("The release is still a draft.")
    print(release["html_url"], flush=True)


def main():
    """Update and package the integration, publishing only with explicit opt-in."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--publish", action="store_true", help="Push and publish after verification"
    )
    parser.add_argument(
        "--resume", type=Path, help="Continue an existing release worktree"
    )
    parser.add_argument(
        "--python", default="3.14", help="Interpreter passed to uv (default: 3.14)"
    )
    args = parser.parse_args()
    resume = args.resume.resolve() if args.resume else None
    root = resume.parent if resume else Path(tempfile.mkdtemp(prefix="tpap-release-"))
    repo = checkout(root, resume)
    base = git(repo, "config", "--get", "tpap-release.base", capture=True)
    tag = git(repo, "config", "--get", "tpap-release.upstream-tag", capture=True)
    pr = git(repo, "rev-parse", "upstream/tpap-pr", capture=True)
    git(repo, "merge", "--no-edit", pr)
    git(repo, "merge", "--no-edit", tag)
    head = git(repo, "rev-parse", "HEAD", capture=True)
    if head == base:
        print("The fork already includes the latest upstream release and TPAP PR.")
        return
    previous = json.loads(git(repo, "show", f"{base}:{MANIFEST}", capture=True))[
        "version"
    ]
    if not VERSION.fullmatch(previous):
        raise RuntimeError(f"Unsupported Marketplace version: {previous}")
    major, minor, patch = previous.split(".")
    version = f"{major}.{minor}.{int(patch) + 1}"
    update_vendor(repo, tag, version)
    manifest = json.loads((repo / MANIFEST).read_text(encoding="utf-8"))
    manifest["version"] = version
    (repo / MANIFEST).write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    guide = repo / "HOME_ASSISTANT.md"
    guide_text = guide.read_text(encoding="utf-8")
    guide_text, changed = re.subn(
        r"<!-- tpap-release-source -->.*?<!-- /tpap-release-source -->",
        f"<!-- tpap-release-source -->\n"
        f"依赖基于 python-kasa `{tag}` 和 TPAP PR #{PR} 的提交 `{pr}`。\n"
        f"<!-- /tpap-release-source -->",
        guide_text,
        count=1,
        flags=re.DOTALL,
    )
    if changed != 1:
        raise RuntimeError("Missing release source markers in HOME_ASSISTANT.md.")
    guide.write_text(guide_text, encoding="utf-8")
    script = repo / "devtools/release_tpap.py"
    if Path(__file__).resolve() != script.resolve():
        shutil.copyfile(__file__, script)
    git(repo, "add", "--", str(COMPONENT), str(script.relative_to(repo)), guide.name)
    if git(repo, "diff", "--cached", "--name-only", capture=True):
        git(repo, "commit", "-m", f"Package TP-Link TPAP integration v{version}")
    output = repo / ".git" / "tpap-release"
    output.mkdir(exist_ok=True)
    asset = verify_and_pack(repo, output, version, args.python)
    print(f"Verified Marketplace ZIP: {asset}", flush=True)
    if args.publish:
        publish(repo, asset, version, tag, pr)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"{error}\nResume with --resume PATH after resolving the issue.")
