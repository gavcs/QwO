#!/usr/bin/env python3
"""Checks on index/release-plugin.py: building, signing and listing a plugin release.

    python3 sign_checks.py <project root> <temp dir>

Offline, and nothing real is used: the keys are throwaway ed25519 (and one RSA) keys with no
passphrase made in the temp folder, HOME is a folder in it too, the plugin is a temp git repo with
tags, and the index is a temp copy of index/plugins.json (the real one is only read, and checked to
be unchanged at the end). Prints one "ok"/"FAILED" line per check; exit code 1 if any failed.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT, TMP = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
SCRIPT = ROOT / "index" / "release-plugin.py"
REAL_INDEX = ROOT / "index" / "plugins.json"
PID = "gavcs.reverse-engineering"
SOURCE = "https://github.com/gavcs/QwO-Reverse-Engineering"
GOOD = re.compile(r'^Good "qwo-plugin" signature for author with \S+ key (SHA256:\S+)', re.M)

failures = 0


def check(name, cond, detail=""):
    global failures
    print(("  ok      " if cond else "  FAILED  ") + name + ("" if cond else f": {detail}"))
    if not cond:
        failures += 1


TMP.mkdir(parents=True, exist_ok=True)
HOME = TMP / "home"
(HOME / ".ssh").mkdir(parents=True, exist_ok=True)
ENV = {**os.environ, "HOME": str(HOME), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
ENV.pop("SSH_AUTH_SOCK", None)                    # never the user's agent


def run(*args, **kw):
    return subprocess.run(list(args), capture_output=True, text=True, env=ENV, stdin=subprocess.DEVNULL, **kw)


def keypair(path: Path, kind="ed25519"):
    for p in (path, Path(str(path) + ".pub")):
        p.unlink(missing_ok=True)
    extra = ["-b", "2048"] if kind == "rsa" else []
    r = run("ssh-keygen", "-q", "-t", kind, *extra, "-N", "", "-C", "test key", "-f", str(path))
    assert r.returncode == 0, r.stderr
    return " ".join(Path(str(path) + ".pub").read_text().split()[:2])


def qwo_verify(archive: Path, signature: str, signers: list) -> str:
    """What src/PluginIndex.cpp's checkSignature does: allowed signers 'author <key>', -I author,
    -n qwo-plugin, the archive on stdin, and the "Good ..." line. Returns the fingerprint or ''."""
    d = TMP / "verify"
    d.mkdir(exist_ok=True)
    (d / "allowed_signers").write_text("".join(f"author {k}\n" for k in signers))
    (d / "download.sig").write_text(signature if signature.endswith("\n") else signature + "\n")
    with open(archive, "rb") as f:
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(d / "allowed_signers"), "-I", "author",
                            "-n", "qwo-plugin", "-s", str(d / "download.sig")],
                           stdin=f, capture_output=True, text=True, env=ENV)
    m = GOOD.search(r.stdout + r.stderr)
    return m.group(1) if r.returncode == 0 and m else ""


# ---- the keys, the plugin repo, the index copy ----------------------------------------------------
KEY = HOME / ".ssh" / "qwo-plugin-signing"            # the default key, under the temp HOME
signer = keypair(KEY)
OTHER = TMP / "other-key"
other_signer = keypair(OTHER)
RSA = TMP / "rsa-key"
keypair(RSA, "rsa")

real_before = hashlib.sha256(REAL_INDEX.read_bytes()).hexdigest()
INDEX_DIR = TMP / "qwo" / "index"
INDEX_DIR.mkdir(parents=True, exist_ok=True)
INDEX = INDEX_DIR / "plugins.json"
base = json.loads(REAL_INDEX.read_text())
base["plugins"] = [p for p in base["plugins"] if p.get("id") == PID]
# The entry as it was before anything was signed (the real one changes with each release): no
# signers, only its unsigned versions.
base["plugins"][0].pop("signers", None)
base["plugins"][0]["versions"] = [v for v in base["plugins"][0]["versions"] if not v.get("signature")]
assert base["plugins"][0]["versions"], "the real index has no unsigned version of the plugin to start from"
base["plugins"].append({
    "id": "someone.other", "name": "Other", "description": "Another plugin, to be left alone.",
    "author": "someone", "license": "MIT", "source": "https://github.com/someone/other", "reviewed": "2026-01-01",
    "signers": [other_signer],
    "versions": [{"version": "1.0.0", "api": "0.2", "app": ">=0.1.0",
                  "url": "https://github.com/someone/other/releases/download/v1.0.0/other-1.0.0.tar.gz",
                  "sha256": "0" * 64, "size": 1, "signature": "-----BEGIN SSH SIGNATURE-----\nx\n"}]})
BASE_TEXT = json.dumps(base, indent=2, ensure_ascii=False) + "\n"
INDEX.write_text(BASE_TEXT)
other_before = json.dumps(base["plugins"][1], sort_keys=True)
re_before = {k: v for k, v in base["plugins"][0].items() if k not in ("versions", "signers")}
old_versions = [v for v in base["plugins"][0]["versions"]]

REPO = TMP / "plugin-repo"
REPO.mkdir(exist_ok=True)


def git(*args):
    r = run("git", "-C", str(REPO), "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args)
    assert r.returncode == 0, r.stderr
    return r.stdout


def commit_manifest(version, tag, pid=PID, source=SOURCE, name="Reverse engineering"):
    (REPO / "plugin.json").write_text(json.dumps({"manifest": 1, "id": pid, "name": name, "version": version,
                                                  "description": "A test plugin.", "author": "gavcs",
                                                  "license": "MIT", "source": source, "api": "0.2"}, indent=2))
    (REPO / "main.py").write_text(f"print('hello {version}')\n")
    git("add", "-A")
    git("commit", "-q", "-m", f"{version}")
    git("tag", tag)


if not (REPO / ".git").exists():
    git("init", "-q")
commit_manifest("0.3.0", "v0.3.0")
commit_manifest("0.3.9", "v0.4.0")                     # a tag whose plugin.json says another version
commit_manifest("0.1.0", "v0.1.0", pid="gavcs.notebook", source="https://github.com/gavcs/QwO-Notebook",
                name="Notebook")

OUT = TMP / "out"


def release(tag, *extra, key=None):
    args = [sys.executable, str(SCRIPT), str(REPO), tag] + ([str(key)] if key else []) + \
           ["--index", str(INDEX), "--out", str(OUT), "--offline", *extra]
    return run(*args)


def entry(data, pid=PID):
    return next(p for p in data["plugins"] if p["id"] == pid)


# ---- 1. A first signed release -----------------------------------------------------------------
r = release("v0.3.0", "--app", ">=0.2.3")              # no KEY: the default, ~/.ssh/qwo-plugin-signing
check("the release runs with the default key", r.returncode == 0, r.stderr + r.stdout)
data = json.loads(INDEX.read_text())
e = entry(data)
archive = OUT / "QwO-Reverse-Engineering-0.3.0.tar.gz"
blob = archive.read_bytes() if archive.exists() else b""
v = e["versions"][0] if e.get("versions") else {}
check("the plugin's signers is the key, listed once", e.get("signers") == [signer], e.get("signers"))
check("signers goes just before versions", list(e).index("signers") == list(e).index("versions") - 1, list(e))
check("the new version is first, the old one kept after it",
      [x["version"] for x in e["versions"]] == ["0.3.0"] + [x["version"] for x in old_versions] and
      e["versions"][1:] == old_versions, [x["version"] for x in e["versions"]])
check("version, api and app are filled", (v.get("version"), v.get("api"), v.get("app")) == ("0.3.0", "0.2", ">=0.2.3"), v)
check("url is the GitHub release asset",
      v.get("url") == f"{SOURCE}/releases/download/v0.3.0/QwO-Reverse-Engineering-0.3.0.tar.gz", v.get("url"))
check("sha256 and size are the archive's",
      blob and v.get("sha256") == hashlib.sha256(blob).hexdigest() and v.get("size") == len(blob))
check("the keys are in order: version, api, app, url, sha256, size, signature",
      list(v) == ["version", "api", "app", "url", "sha256", "size", "signature"], list(v))
fp = qwo_verify(archive, v.get("signature", ""), e.get("signers", []))
check("the signature verifies as QwO checks it (author, qwo-plugin)", bool(fp), v.get("signature", "")[:60])
check("it doesn't verify for another key", not qwo_verify(archive, v.get("signature", ""), [other_signer]))
check("it doesn't verify for another file", not qwo_verify(Path(str(REPO / "main.py")), v.get("signature", ""), [signer]))
with tarfile.open(archive) as t:
    names = t.getnames()
check("the archive's top folder is <Repo>-<version>/ with plugin.json",
      "QwO-Reverse-Engineering-0.3.0/plugin.json" in names and all(n.startswith("QwO-Reverse-Engineering-0.3.0") for n in names),
      names[:5])
check("the archive is outside the plugin's repo and no .sig is left", not (OUT / (archive.name + ".sig")).exists()
      and REPO not in archive.parents)
check("other plugins are left alone", json.dumps(entry(data, "someone.other"), sort_keys=True) == other_before)
check("the plugin's other keys are left alone",
      {k: x for k, x in e.items() if k not in ("versions", "signers")} == re_before)
text = INDEX.read_text()
check("the file keeps its formatting", text == json.dumps(data, indent=2, ensure_ascii=False) + "\n")
check("nothing private is printed", "PRIVATE KEY" not in r.stdout + r.stderr)
check("it prints the gh release command and the index commit, and runs neither",
      "gh release create v0.3.0" in r.stdout and "--repo gavcs/QwO-Reverse-Engineering" in r.stdout and
      "--verify-tag" in r.stdout and "commit -m" in r.stdout and "push" in r.stdout, r.stdout)
check("no temp file is left beside the index", sorted(p.name for p in INDEX_DIR.iterdir()) == ["plugins.json"],
      list(INDEX_DIR.iterdir()))

# Only what changed shows in a diff: the old text's lines all still there, in order.
old_lines, new_lines = BASE_TEXT.splitlines(), text.splitlines()
it = iter(new_lines)
check("a diff shows only additions", all(any(line == n for n in it) for line in old_lines))

# ---- 2. The same tag again --------------------------------------------------------------------
r = release("v0.3.0", key=KEY)
data2 = json.loads(INDEX.read_text())
e2 = entry(data2)
check("running it twice works", r.returncode == 0, r.stderr)
check("running it twice leaves one 0.3.0 entry", [x["version"] for x in e2["versions"]].count("0.3.0") == 1,
      [x["version"] for x in e2["versions"]])
check("the second run keeps app and signers", e2["versions"][0]["app"] == ">=0.2.3" and e2["signers"] == [signer])
check("the second run's signature verifies too",
      bool(qwo_verify(archive, e2["versions"][0]["signature"], e2["signers"])) and
      e2["versions"][0]["sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest())
check("the second run changes nothing else", {k: x for k, x in e2.items() if k != "versions"} ==
      {k: x for k, x in e.items() if k != "versions"} and e2["versions"][1:] == e["versions"][1:] and
      entry(data2, "someone.other") == entry(data, "someone.other"))

# ---- 3. Refusals: the index is left as it was -----------------------------------------------------
before = INDEX.read_bytes()
r = release("v0.3.0", key=OTHER)
check("a different key is refused when signers lists another",
      r.returncode == 1 and "remove the plugin and install it again" in r.stderr, r.stderr + r.stdout)
check("...and the index is unchanged", INDEX.read_bytes() == before)

r = release("v0.3.0", key=RSA)
check("a non-ed25519 key is refused", r.returncode == 1 and "ed25519" in r.stderr, r.stderr)
check("...and the index is unchanged", INDEX.read_bytes() == before)

r = release("v0.4.0", key=KEY)
check("a tag whose plugin.json says another version is refused",
      r.returncode == 1 and "0.3.9" in r.stderr and "v0.4.0" in r.stderr, r.stderr)
check("...and the index is unchanged", INDEX.read_bytes() == before)

r = release("v9.9.9", key=KEY)
check("a tag that isn't there is refused", r.returncode == 1 and "no tag" in r.stderr, r.stderr)

INDEX.write_text(BASE_TEXT.replace('"author": "gavcs",', '"author": "gavcs",\n      "signers"', 1))
broken = INDEX.read_bytes()
r = release("v0.3.0", key=KEY)
check("an index that isn't valid JSON is refused, and left as it was",
      r.returncode == 1 and "valid JSON" in r.stderr and INDEX.read_bytes() == broken, r.stderr)
INDEX.write_bytes(before)

# ---- 4. Checking a version as QwO will ----------------------------------------------------------
r = run(sys.executable, str(SCRIPT), "check", PID, "0.3.0", "--file", str(archive), "--index", str(INDEX))
check("check passes the signed archive", r.returncode == 0 and "good" in r.stdout, r.stdout + r.stderr)
tampered = TMP / "tampered.tar.gz"
tampered.write_bytes(archive.read_bytes() + b"\0")
r = run(sys.executable, str(SCRIPT), "check", PID, "--file", str(tampered), "--index", str(INDEX))
check("check refuses another file", r.returncode == 1 and "SHA-256" in r.stdout, r.stdout + r.stderr)

# ---- 5. Changing keys on purpose, and a plugin not yet listed ------------------------------------
r = release("v0.3.0", "--change-key", key=OTHER)
e3 = entry(json.loads(INDEX.read_text()))
check("--change-key puts the new key in signers", r.returncode == 0 and e3["signers"] == [other_signer] and
      bool(qwo_verify(archive, e3["versions"][0]["signature"], [other_signer])), r.stderr)
INDEX.write_bytes(before)

r = release("v0.1.0", "--app", "0.2.3", key=KEY)
d4 = json.loads(INDEX.read_text())
n = next((p for p in d4["plugins"] if p["id"] == "gavcs.notebook"), {})
check("a plugin not yet listed is added at the end, signed",
      r.returncode == 0 and d4["plugins"][-1].get("id") == "gavcs.notebook" and n.get("signers") == [signer] and
      n["versions"][0]["url"] == "https://github.com/gavcs/QwO-Notebook/releases/download/v0.1.0/QwO-Notebook-0.1.0.tar.gz"
      and n["versions"][0]["app"] == ">=0.2.3", r.stderr + json.dumps(n)[:300])
check("...and the others are left alone", d4["plugins"][:-1] == json.loads(before)["plugins"])

# ---- index/sign.sh, for an archive you already have ------------------------------------------------
r = run("sh", str(ROOT / "index" / "sign.sh"), str(archive))      # the default key, under the temp HOME
m = re.search(r'"signature": (".*")', r.stdout)
check("sign.sh still signs an archive, and its signature verifies",
      r.returncode == 0 and m and f'"signers": ["{signer}"]' in r.stdout and
      bool(qwo_verify(archive, json.loads(m.group(1)), [signer])), r.stdout + r.stderr)

# ---- the real index ----------------------------------------------------------------------------
check("the real index/plugins.json was never written",
      hashlib.sha256(REAL_INDEX.read_bytes()).hexdigest() == real_before)

sys.exit(1 if failures else 0)
