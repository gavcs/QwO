#!/usr/bin/env python3
"""release-plugin.py: build, sign and list a plugin release in QwO's index, in one command.

    index/release-plugin.py PLUGIN_REPO TAG [KEY] [--app '>=0.2.3'] [--out DIR] [--index FILE]
                            [--change-key] [--offline]
    index/release-plugin.py check PLUGIN_ID [VERSION] [--file ARCHIVE] [--index FILE]

Release (the first form):
  1. reads plugin.json at TAG in the plugin's git repo, PLUGIN_REPO, and checks its version is
     the tag's (v0.3.0 or 0.3.0);
  2. builds <Repo>-<version>.tar.gz from the tag with `git archive` (Repo is the last part of the
     plugin's GitHub `source`), in DIR (default ~/Downloads/qwo-releases);
  3. signs it with KEY (default ~/.ssh/qwo-plugin-signing; ed25519 only). ssh-keygen asks for the
     key's passphrase itself; this script never reads the private key or the passphrase;
  4. checks the signature at once, the way QwO does (principal "author", namespace "qwo-plugin"),
     and that KEY is the one the index already lists for the plugin, if any;
  5. writes the index (default: plugins.json next to this script): the plugin's `signers` the
     first time, and this version's entry, newest first. Run again for the same tag and the entry
     is replaced, not doubled. Other plugins are left alone;
  6. prints what's left for you, as commands: the GitHub release, then committing the index.
     It runs none of them: it never pushes, uploads or makes a release.

  `app` (the QwO versions it works with) is, in order: --app, plugin.json's `app`, what the index
  already has for this version; else it asks (the previous version's `app` is the default), and
  without a terminal to ask on it takes that default, or ">=0.1.0" for a first version.

  --change-key: the index lists another key and you mean to change keys (the old one is lost or
  stolen). Puts KEY in its place. Everyone with the plugin then has to remove it and install it
  again, so only do this on purpose.
  --offline: don't ask GitHub (with `gh release view`) whether the release exists yet.

Check (the second form): checks a version already in the index the way QwO will: downloads its
`url` (or takes --file), then its size, SHA-256 and signature. VERSION defaults to the newest.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

NAMESPACE, PRINCIPAL = "qwo-plugin", "author"
KEY_TYPES = ("ssh-ed25519", "sk-ssh-ed25519@openssh.com")
SEMVER = re.compile(r"^\d+\.\d+\.\d+([-+][0-9A-Za-z.-]+)?$")
SIGNER = re.compile(r"^(ssh-ed25519|sk-ssh-ed25519@openssh\.com) [A-Za-z0-9+/]+={0,3}( [^\n\r]{0,100})?$")
GOOD = re.compile(r'^Good "qwo-plugin" signature for author with \S+ key (SHA256:\S+)', re.M)
MAX_BYTES = 200 << 20        # QwO's MAX_PLUGIN_BYTES
HERE = Path(__file__).resolve().parent


class Refused(Exception):
    pass


def tilde(p) -> str:
    """A path as you'd type it: ~ for your home folder."""
    p, home = str(p), str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + os.sep) else p


def sh_quote(s: str) -> str:
    """Quoted for the shell only where needed; a leading ~/ stays outside the quotes so it still works."""
    safe = re.compile(r"[A-Za-z0-9_./:=@%+,-]+")
    if safe.fullmatch(s):
        return s
    if s.startswith("~/"):
        rest = s[2:]
        return "~/" + (rest if safe.fullmatch(rest) else "'" + rest.replace("'", "'\\''") + "'")
    return "'" + s.replace("'", "'\\''") + "'"


def keygen() -> str:
    for p in ("/usr/bin/ssh-keygen", "/bin/ssh-keygen"):
        if os.access(p, os.X_OK):
            return p
    found = shutil.which("ssh-keygen")
    if not found:
        raise Refused("this Mac has no ssh-keygen")
    return found


def version_key(v: str):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?", v)
    if not m:
        return (0, 0, 0, 0, "")
    pre = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), 0 if pre else 1, pre or "")


def key_of(line: str) -> str:
    """A public key's type and base64, without its comment."""
    return " ".join(line.split()[:2])


def public_key(key: Path) -> str:
    pub = Path(str(key) + ".pub")
    if not pub.is_file():
        raise Refused(f"no public key next to {tilde(key)} (looked for {tilde(pub)})")
    line = pub.read_text().strip()
    kind = line.split()[0] if line.split() else ""
    if kind not in KEY_TYPES:
        raise Refused(f"{tilde(key)} is a {kind or 'unreadable'} key: QwO takes only ed25519 keys. Make one with\n"
                      f"  ssh-keygen -t ed25519 -f ~/.ssh/qwo-plugin-signing -C 'QwO plugin signing'")
    signer = key_of(line)
    if not SIGNER.match(signer):
        raise Refused(f"{tilde(pub)} doesn't look like an SSH public key")
    return signer


def verify(archive: Path, signature: str, signers: list) -> str:
    """Checks a signature exactly as QwO does (src/PluginIndex.cpp, checkSignature). Returns the
    signing key's fingerprint, or raises."""
    with tempfile.TemporaryDirectory() as d:
        allowed, sig = Path(d) / "allowed_signers", Path(d) / "download.sig"
        allowed.write_text("".join(f"{PRINCIPAL} {k}\n" for k in signers))
        sig.write_text(signature if signature.endswith("\n") else signature + "\n")
        with open(archive, "rb") as f:
            r = subprocess.run([keygen(), "-Y", "verify", "-f", str(allowed), "-I", PRINCIPAL, "-n", NAMESPACE,
                                "-s", str(sig)], stdin=f, capture_output=True, text=True, timeout=30)
    m = GOOD.search(r.stdout + r.stderr)
    if r.returncode != 0 or not m:
        raise Refused("the signature isn't good: it wasn't made by the keys the index lists. ssh-keygen said: " +
                      (r.stdout + r.stderr).strip())
    return m.group(1)


def read_index(path: Path):
    try:
        text = path.read_text()
        data = json.loads(text)
    except FileNotFoundError:
        raise Refused(f"no index at {tilde(path)}")
    except json.JSONDecodeError as e:
        raise Refused(f"{tilde(path)} isn't valid JSON ({e}); fix it first (git diff shows what changed)")
    if data.get("index") != 1 or not isinstance(data.get("plugins"), list):
        raise Refused(f"{tilde(path)} isn't a plugin index (format 1)")
    return data


def write_index(path: Path, data) -> None:
    """The whole file at once: a temp file beside it, then a rename, so a failed run leaves the old one."""
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=".plugins-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, os.stat(path).st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def git(repo: Path, *args, binary=False):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=not binary)
    if r.returncode != 0:
        err = r.stderr if not binary else r.stderr.decode(errors="replace")
        raise Refused(f"git {' '.join(args)}: {err.strip()}")
    return r.stdout


def github_repo(source: str):
    m = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?", source or "")
    if not m:
        raise Refused(f"the plugin's source ({source!r}) isn't a GitHub repository (https://github.com/owner/repo)")
    return m.group(1), m.group(2)


def ask_app(default: str) -> str:
    if not sys.stdin.isatty():
        return default
    while True:
        print(f"Which QwO versions does it work with? Press Return for {default}: ", end="", flush=True)
        said = sys.stdin.readline().strip()
        if not said:
            return default
        said = said if said.startswith(">=") else ">=" + said
        if SEMVER.match(said[2:].strip()):
            return ">=" + said[2:].strip()
        print("  Give a version such as >=0.2.3.")


def release(a) -> int:
    repo = Path(a.plugin_repo).expanduser().resolve()
    key = Path(a.key).expanduser()
    if str(key).endswith(".pub"):
        key = Path(str(key)[:-4])
    index_path = Path(a.index).expanduser().resolve()
    out_dir = Path(a.out).expanduser()

    # 1. The plugin at the tag.
    if not repo.is_dir():
        raise Refused(f"no folder {tilde(repo)}")
    try:
        git(repo, "rev-parse", "--git-dir")
    except Refused:
        raise Refused(f"{tilde(repo)} isn't a git repository")
    try:
        git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{a.tag}")
    except Refused:
        raise Refused(f"{tilde(repo)} has no tag {a.tag}. Make it first: git -C {tilde(repo)} tag {a.tag}")
    try:
        manifest = json.loads(git(repo, "show", f"{a.tag}:plugin.json"))
    except json.JSONDecodeError as e:
        raise Refused(f"plugin.json at {a.tag} isn't valid JSON ({e})")
    pid, version, api = manifest.get("id", ""), manifest.get("version", ""), manifest.get("api", "")
    if not SEMVER.match(str(version)):
        raise Refused(f"plugin.json at {a.tag} has no version like 1.2.3 (it says {version!r})")
    if a.tag not in (version, "v" + version):
        raise Refused(f"the tag is {a.tag}, but plugin.json at that tag says version {version}. Tag the commit "
                      f"whose plugin.json says the version you're releasing (v{version}), or fix plugin.json")
    if not pid or not api:
        raise Refused(f"plugin.json at {a.tag} has no id or no api")

    # The index, and the plugin's entry in it.
    data = read_index(index_path)
    entry = next((p for p in data["plugins"] if isinstance(p, dict) and p.get("id") == pid), None)
    new_entry = entry is None
    source = (entry or {}).get("source") or manifest.get("source", "")
    owner, repo_name = github_repo(source)
    if not new_entry and manifest.get("source") and manifest["source"].rstrip("/") != source.rstrip("/"):
        print(f"Note: plugin.json says its source is {manifest['source']}, the index says {source}; "
              f"using the index's.", file=sys.stderr)

    # 3a. The key, checked before anything is built or signed.
    signer = public_key(key)
    if not key.is_file():
        raise Refused(f"no private key at {tilde(key)}")
    listed = [key_of(k) for k in (entry or {}).get("signers", []) if isinstance(k, str)]
    if listed and signer not in listed and not a.change_key:
        raise Refused(
            f"the index lists another key for {pid} than {tilde(key)}.\n"
            f"  Listed: {listed[0][:40]}...\n  Yours:  {signer[:40]}...\n"
            "QwO remembers the key each plugin was signed with and refuses updates signed with another, so\n"
            "everyone who has it would have to remove the plugin and install it again. Use the key you\n"
            "signed earlier releases with. Only if that key is lost or stolen, run again with --change-key.")

    # 2. The archive.
    file_name = f"{repo_name}-{version}.tar.gz"
    out_dir.mkdir(parents=True, exist_ok=True)
    archive = out_dir / file_name
    blob = git(repo, "archive", "--format=tar.gz", f"--prefix={repo_name}-{version}/", a.tag, binary=True)
    if len(blob) > MAX_BYTES:
        raise Refused(f"the archive is {len(blob) >> 20} MB; QwO takes at most {MAX_BYTES >> 20} MB")
    archive.write_bytes(blob)

    # 3b. Sign it (ssh-keygen asks for the passphrase itself).
    sig_file = Path(str(archive) + ".sig")
    sig_file.unlink(missing_ok=True)
    print(f"Signing {tilde(archive)} with {tilde(key)}...", file=sys.stderr)
    r = subprocess.run([keygen(), "-Y", "sign", "-q", "-f", str(key), "-n", NAMESPACE, str(archive)])
    if r.returncode != 0 or not sig_file.is_file():
        raise Refused("ssh-keygen didn't sign it (a wrong passphrase, or the key couldn't be read)")
    signature = sig_file.read_text()
    sig_file.unlink()

    # 4. Check it at once, as QwO will.
    signers = [signer] if a.change_key or not listed else listed
    fingerprint = verify(archive, signature, signers)

    # 5. The index entry.
    url = f"https://github.com/{owner}/{repo_name}/releases/download/{a.tag}/{file_name}"
    old = None
    if not new_entry:
        versions = entry.setdefault("versions", [])
        old = next((v for v in versions if isinstance(v, dict) and v.get("version") == version), None)
    previous = None
    if not new_entry:
        older = [v for v in entry["versions"] if isinstance(v, dict) and v is not old and v.get("app")]
        older.sort(key=lambda v: version_key(v.get("version", "")), reverse=True)
        previous = older[0]["app"] if older else None
    app = a.app or manifest.get("app") or (old or {}).get("app") or ask_app(previous or ">=0.1.0")
    if a.app and not a.app.startswith(">="):
        app = ">=" + a.app
    if not app.startswith(">=") or not SEMVER.match(app[2:].strip()):
        raise Refused(f"app should be like >=0.2.3 (it is {app!r})")

    fields = {"version": version, "api": api, "app": app, "url": url,
              "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob), "signature": signature}
    if new_entry:
        entry = {"id": pid, "name": manifest.get("name", pid), "description": manifest.get("description", ""),
                 "author": manifest.get("author", owner), "license": manifest.get("license", ""),
                 "source": source, "reviewed": datetime.date.today().isoformat(), "signers": [signer],
                 "versions": [fields]}
        data["plugins"].append(entry)
    else:
        if not listed or a.change_key:
            # `signers` goes just before `versions` the first time; kept where it is after that.
            rebuilt = {}
            for k, v in entry.items():
                if k == "versions" and "signers" not in entry:
                    rebuilt["signers"] = [signer]
                rebuilt[k] = v
            rebuilt["signers"] = [signer]
            entry.clear()
            entry.update(rebuilt)
        versions = entry["versions"]
        if old is not None:
            old.update(fields)                 # same key order as before; new keys at the end
            versions.remove(old)
            new = old
        else:
            new = fields
        at = next((i for i, v in enumerate(versions)
                   if version_key(str(v.get("version", ""))) < version_key(version)), len(versions))
        versions.insert(at, new)
    write_index(index_path, data)

    # 6. What's left.
    exists = None if a.offline else release_exists(f"{owner}/{repo_name}", a.tag)
    name = manifest.get("name", pid)
    gh_repo = f"{owner}/{repo_name}"
    qwo = index_path.parent.parent
    print()
    print(f"Done: {name} {version}, signed by {fingerprint}.")
    print(f"  archive  {tilde(archive)} ({len(blob)} bytes)")
    print(f"  index    {tilde(index_path)}: {'added the plugin' if new_entry else ('replaced' if old else 'added')} "
          f"{version}{', and listed your key in signers' if not listed or a.change_key else ''}")
    print(f"  app      {app}")
    if new_entry:
        print(f"  The plugin wasn't in the index, so its entry was made from plugin.json, reviewed today. "
              f"Read it over before you commit.")
    print()
    print("Left for you:")
    print(f"  1. Push the tag, if you haven't:  git -C {sh_quote(tilde(repo))} push origin {a.tag}")
    if exists is True:
        print(f"  2. Put the archive on the release (it exists already):")
        print(f"       gh release upload {a.tag} {sh_quote(tilde(archive))} --repo {gh_repo} --clobber")
    else:
        print(f"  2. Make the GitHub release with the archive"
              + (" (or, if the release exists already, `gh release upload " + a.tag + " "
                 + sh_quote(tilde(archive)) + " --repo " + gh_repo + " --clobber`)" if exists is None else "") + ":")
        print(f"       gh release create {a.tag} {sh_quote(tilde(archive))} --repo {gh_repo} --verify-tag \\")
        print(f"         --title {sh_quote(f'{name} {version}')} --notes {sh_quote('What changed in ' + version)}")
    print(f"  3. Check it as QwO will:  {sh_quote(tilde(Path(__file__).resolve()))} check {pid} {version}")
    print(f"  4. Publish the index:")
    print(f"       git -C {sh_quote(tilde(qwo))} commit -m {sh_quote(f'Index: {name} {version}, signed')} -- "
          f"{sh_quote(str(index_path.relative_to(qwo)) if index_path.is_relative_to(qwo) else tilde(index_path))}")
    print(f"       git -C {sh_quote(tilde(qwo))} push")
    return 0


def release_exists(gh_repo: str, tag: str):
    """True or False if GitHub says; None if it can't be asked (no gh, not signed in, offline)."""
    gh = shutil.which("gh")
    if not gh:
        return None
    try:
        r = subprocess.run([gh, "release", "view", tag, "--repo", gh_repo, "--json", "tagName"],
                           capture_output=True, text=True, timeout=20)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if r.returncode == 0:
        return True
    return False if "release not found" in (r.stderr or "").lower() else None


def check(a) -> int:
    data = read_index(Path(a.index).expanduser().resolve())
    entry = next((p for p in data["plugins"] if isinstance(p, dict) and p.get("id") == a.plugin_id), None)
    if entry is None:
        raise Refused(f"the index has no plugin {a.plugin_id}")
    versions = sorted((v for v in entry.get("versions", []) if isinstance(v, dict)),
                      key=lambda v: version_key(str(v.get("version", ""))), reverse=True)
    v = next((v for v in versions if a.version in (None, v.get("version"))), None)
    if v is None:
        raise Refused(f"{a.plugin_id} has no version {a.version} in the index")
    signers = [k.strip() for k in entry.get("signers", []) if isinstance(k, str)]
    bad = [k for k in signers if not SIGNER.match(k)]
    if bad or not isinstance(entry.get("signers", []), list):
        raise Refused("a key in signers isn't an ed25519 SSH key: QwO would leave the whole plugin out")
    with tempfile.TemporaryDirectory() as d:
        if a.file:
            path = Path(a.file).expanduser()
        else:
            path = Path(d) / "download"
            print(f"Downloading {v['url']}...", file=sys.stderr)
            curl = shutil.which("curl")       # the system's certificates, unlike some Pythons'
            try:
                if curl:
                    r = subprocess.run([curl, "-fsSL", "--proto", "=https,file", "--max-time", "120", "-o", str(path),
                                        v["url"]], capture_output=True, text=True)
                    if r.returncode != 0:
                        raise OSError(r.stderr.strip())
                else:
                    with urllib.request.urlopen(v["url"], timeout=60) as r, open(path, "wb") as f:
                        shutil.copyfileobj(r, f)
            except Exception as e:  # noqa: BLE001
                raise Refused(f"couldn't download it ({e}). Is the release made, with the archive on it?")
        blob = path.read_bytes()
        problems = []
        if len(blob) != v.get("size"):
            problems.append(f"its size is {len(blob)}, the index says {v.get('size')}")
        if hashlib.sha256(blob).hexdigest() != str(v.get("sha256", "")).lower():
            problems.append("its SHA-256 isn't the index's: it isn't the file you signed")
        fingerprint = None
        if signers:
            if not v.get("signature", "").strip():
                problems.append("the plugin lists signers, but this version has no signature")
            else:
                try:
                    fingerprint = verify(path, v["signature"], signers)
                except Refused as e:
                    problems.append(str(e))
    if problems:
        print(f"{a.plugin_id} {v['version']}: QwO would refuse it:")
        for p in problems:
            print("  - " + p)
        return 1
    print(f"{a.plugin_id} {v['version']}: good. Size and SHA-256 match"
          + (f", signed by {fingerprint}." if fingerprint else "; it isn't signed."))
    return 0


def main(argv) -> int:
    default_index = str(HERE / "plugins.json")
    if argv[:1] == ["check"]:
        p = argparse.ArgumentParser(prog="release-plugin.py check")
        p.add_argument("plugin_id")
        p.add_argument("version", nargs="?")
        p.add_argument("--file", help="an archive on this Mac, instead of downloading the url")
        p.add_argument("--index", default=default_index)
        a, run = p.parse_args(argv[1:]), check
    else:
        p = argparse.ArgumentParser(prog="release-plugin.py",
                                    description="Build, sign and list a plugin release in QwO's index.")
        p.add_argument("plugin_repo", help="the plugin's git repo on this Mac")
        p.add_argument("tag", help="its release tag, such as v0.3.0")
        p.add_argument("key", nargs="?", default="~/.ssh/qwo-plugin-signing", help="your signing key (ed25519)")
        p.add_argument("--app", help="the QwO versions it works with, such as '>=0.2.3'")
        p.add_argument("--out", default="~/Downloads/qwo-releases", help="where the archive goes")
        p.add_argument("--index", default=default_index)
        p.add_argument("--change-key", action="store_true", help="replace the key the index lists (see above)")
        p.add_argument("--offline", action="store_true", help="don't ask GitHub whether the release exists")
        a, run = p.parse_args(argv), release
    try:
        return run(a)
    except Refused as e:
        print(f"release-plugin: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
