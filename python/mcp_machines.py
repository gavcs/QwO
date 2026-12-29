#!/usr/bin/env python3
"""Machines: an MCP server that lets the chat's model work on this Mac and on other machines.

    python3 mcp_machines.py --machines FILE --approvals DIR [--allow-file FILE] [--log FILE]

Unlike the code runner, nothing here is sandboxed: a command runs on the machine itself, as you
(on this Mac) or as your user there (over SSH). So every action asks first, through the same
approval files as the code runner (`--approvals`, the chat's folder; the app shows the card), and
the app offers only Allow once, "Always on this machine" and Deny: never Allow all or danger mode.

Which machines (`--machines`, the chat's machines.json; you add them in the chat, the model can't):

    [{"name": "this-mac", "transport": "local"},
     {"name": "build-box", "transport": "ssh", "host": "build-box"},              (as in ~/.ssh/config)
     {"name": "win-vm", "transport": "ssh", "host": "me@10.0.0.5", "shell": "powershell"}]

SSH is your own ssh: your keys, agent and ~/.ssh/config sign in (this never reads a key). It runs
with BatchMode (no password prompt) and the host keys you already trust (connect once yourself to
add one); one connection per machine (ControlMaster), kept for 10 minutes. A machine that takes a
password: you sign in from Terminal (the machine's Sign in, in the chat), typing it into ssh itself,
and that connection, kept in the same folder (`--control-dir`, yours only), is what this uses; it's
never ended here. A Windows machine is
reached over its own OpenSSH server, its commands run in PowerShell. A shell keeps its folder and the
variables it exported from one command to the next, per machine, as run_shell does.

`--allow-file` (machines_allow.json): {"<machine>": true} for "Always on this machine". `--log`
(machines.jsonl): one line per action, with what it did and how it ended.
"""
from __future__ import annotations

import argparse
import atexit
import base64
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

APPROVAL_WAIT = 15 * 60
MAX_OUTPUT = 200_000                 # characters of a command's output given back
MAX_FILE = 2_000_000                 # bytes read_file gives back
MAX_COPY = 200 * 1024 * 1024         # bytes copy_file moves
MARK = "__QWO_STATE_" + uuid.uuid4().hex[:12] + "__"
BEFORE = MARK.replace("STATE", "BEFORE")

MACHINES_FILE: Path | None = None
APPROVALS: Path | None = None
ALLOW_FILE: Path | None = None
LOG_FILE: Path | None = None
WHO = ""
PARENT = os.getppid()
SSH = os.environ.get("AI_CONSOLE_SSH", "ssh")
CONTROL_DIR = ""
OWN_CONTROL_DIR = False              # made here (so removed at the end), not the one shared with Terminal
_theirs: set[str] = set()            # machines whose connection was open before this used it (yours)
_looked: set[str] = set()
STATE: dict[str, dict] = {}          # per machine: {"dir": ..., "env": {...}, "base": {...}}
_pending: set[Path] = set()

mcp = FastMCP("machines", log_level="WARNING", instructions=(
    "Work on real machines: this Mac and others the user added to this chat (list_machines). These are "
    "NOT sandboxed: a command runs on the machine itself, as the user's account there, and can change or "
    "delete anything that account can. Each action asks the user first. Prefer the code runner's sandbox "
    "for anything that doesn't need a real machine. Say what each action is for (purpose). A machine's "
    "shell keeps its folder and exported variables between run_command calls. A Windows machine runs "
    "PowerShell. You can't add machines: ask the user to add one in the chat (Machines, on the Chat tab). "
    "Reach another machine only by its name here, never by running ssh, scp or another remote login on "
    "this-mac: the user added it the way it should be reached (its user, its address). The user may add "
    "or remove machines during the chat: call list_machines again when they mention one."))


# --------------------------------------------------------------------------- machines

def machines() -> list[dict]:
    try:
        data = json.loads(MACHINES_FILE.read_text(encoding="utf-8")) if MACHINES_FILE else []
    except (OSError, ValueError):
        return []
    out = []
    for m in data if isinstance(data, list) else []:
        if isinstance(m, dict) and m.get("name") and m.get("transport") in ("local", "ssh"):
            host = str(m.get("host", "")).strip()
            if m["transport"] == "ssh" and (not host or host.startswith("-") or any(c.isspace() for c in host)):
                continue                      # (not a destination: an option for ssh, say)
            key = m.get("key")
            if key is not None and (not isinstance(key, str) or not key.strip() or "\n" in key or key.startswith("-")):
                continue                      # (a key file is a path, nothing else)
            out.append(m)
    return out


def find(name: str) -> dict | None:
    for m in machines():
        if m["name"] == name:
            return m
    return None


def where(m: dict) -> str:
    if m["transport"] == "local":
        return "this Mac, as you"
    return f"{m['host']} over SSH, as your user there" + (" (PowerShell)" if windows(m) else "")


def windows(m: dict) -> bool:
    return m.get("shell") == "powershell"


WITH_PORT = re.compile(r"^(?!ssh://)([^\s@/]+@)?(\[[^\]]+\]|[^:\s@/\[\]]+):(\d{1,5})$")


def destination(host: str) -> str:
    """What ssh takes for the machine's address: user@host:port (or [v6]:port) becomes
    ssh://user@host:port, which ssh reads as a port (plain ssh would take "host:port" for a name)."""
    host = str(host).strip()
    m = WITH_PORT.match(host)
    return f"ssh://{m[1] or ''}{m[2]}:{m[3]}" if m else host


def ssh_base(m: dict) -> list[str]:
    host = destination(m["host"])
    if host.startswith("-") or any(c.isspace() for c in host):
        raise ValueError(f"not an SSH destination: {host!r}")
    # A password you asked QwO to remember: ssh asks machine_askpass.sh for it (never on a command
    # line); else no password prompt at all (BatchMode). Host keys only as you already trust them.
    auth = (["-o", "BatchMode=no", "-o", "NumberOfPasswordPrompts=1", "-o", "StrictHostKeyChecking=yes"]
            if m.get("keychain") else ["-o", "BatchMode=yes"])
    key = (["-i", os.path.expanduser(m["key"]), "-o", "IdentitiesOnly=yes"] if m.get("key") else [])
    return [SSH, *auth, *key, "-o", "ConnectTimeout=15", "-o", "ControlMaster=auto",
            "-o", f"ControlPath={CONTROL_DIR}/%C", "-o", "ControlPersist=600", "-T", "--", host]


def ssh_env(m: dict) -> dict | None:
    """The environment ssh runs in: for a remembered password, where it asks for it."""
    if m["transport"] != "ssh" or not m.get("keychain"):
        return None
    env = dict(os.environ)
    env.update({"SSH_ASKPASS": str(Path(__file__).resolve().parent / "machine_askpass.sh"),
                "SSH_ASKPASS_REQUIRE": "force", "QWO_ASKPASS_ACCOUNT": destination(m["host"])})
    env.setdefault("DISPLAY", "none")
    return env


def _note_theirs(m: dict) -> None:
    """Before this first uses a machine: is a connection to it already open (you signed in)? Then it's
    left open at the end."""
    if m["transport"] != "ssh" or m["name"] in _looked:
        return
    _looked.add(m["name"])
    with contextlib.suppress(Exception):
        if subprocess.run(ssh_base(m)[:-2] + ["-O", "check", "--", destination(m["host"])], capture_output=True,
                          timeout=5).returncode == 0:
            _theirs.add(m["name"])


def run_on(m: dict, script: str, *, timeout: float, stdin: bytes | None = None) -> tuple[int, bytes, bytes, bool]:
    """Run `script` on the machine: bash (or PowerShell) reading it from stdin. (code, out, err, timed out)."""
    _note_theirs(m)
    if windows(m):
        encoded = base64.b64encode(script.encode("utf-16-le")).decode()
        cmd = ssh_base(m) + ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]
        data = stdin or b""
    elif m["transport"] == "ssh":
        cmd = ssh_base(m) + ["bash", "-s"]
        data = script.encode() if stdin is None else None
    else:
        cmd = ["/bin/bash", "-s"]
        data = script.encode() if stdin is None else None
    if stdin is not None and not windows(m):
        # The script can't come on stdin then: give it as an argument instead.
        cmd = cmd[:-1] + ["-c", shlex.quote(script)] if m["transport"] == "ssh" else ["/bin/bash", "-c", script]
        data = stdin
    try:
        p = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout, env=ssh_env(m),
                           cwd=str(Path.home()) if m["transport"] == "local" else None)
        return p.returncode, p.stdout, p.stderr, False
    except subprocess.TimeoutExpired as e:
        return -1, e.stdout or b"", e.stderr or b"", True


# --------------------------------------------------------------------------- asking

def allowed_always(name: str) -> bool:
    try:
        return bool(json.loads(ALLOW_FILE.read_text(encoding="utf-8")).get(name)) if ALLOW_FILE else False
    except (OSError, ValueError, AttributeError):
        return False


def remember_always(name: str) -> None:
    if not ALLOW_FILE:
        return
    try:
        data = json.loads(ALLOW_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data[name] = True
    tmp = ALLOW_FILE.with_name(ALLOW_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, ALLOW_FILE)


def _write_json(path: Path, obj) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def ask(m: dict, action: str, shown: str, purpose: str, lines: list[dict]) -> tuple[bool, str, str]:
    """Ask the user (the app's card). Returns (allowed, how, the request's id or "")."""
    if allowed_always(m["name"]):
        return True, f"allowed: Always on {m['name']}", ""
    if APPROVALS is None:
        return False, "nobody can approve actions here", ""
    APPROVALS.mkdir(parents=True, exist_ok=True)
    rid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
    path, answer = APPROVALS / f"{rid}.json", APPROVALS / f"{rid}.answer.json"
    request = {"id": rid, "pid": os.getpid(), "created": time.time(), "who": WHO, "kind": "machine",
               "machine": m["name"], "action": action, "code": shown, "language": "machine", "purpose": purpose,
               "can_always": True, "sandbox": f"{m['name']} (not sandboxed)",
               "permissions": [{"label": "Machine", "value": f"{m['name']}: {where(m)}", "warn": True},
                               {"label": "Outside the sandbox",
                                "value": "it can change or delete anything that account can", "warn": True},
                               *lines]}
    _pending.add(path)
    _write_json(path, request)
    try:
        deadline = time.monotonic() + APPROVAL_WAIT
        while time.monotonic() < deadline:
            if answer.exists():
                try:
                    a = json.loads(answer.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    time.sleep(0.1)
                    continue
                if a.get("decision") == "allow":
                    if a.get("always") is True:
                        remember_always(m["name"])
                        return True, f"allowed: Always on {m['name']}", rid
                    return True, "allowed once", rid
                why = str(a.get("note") or "").strip()
                return False, "the user said no" + (f": {why}" if why else ""), rid
            if not path.exists():
                return False, "the request was withdrawn", rid
            if os.getppid() != PARENT:
                return False, "nobody waits for this any more", rid
            time.sleep(0.2)
        return False, f"nobody answered within {APPROVAL_WAIT // 60} minutes", rid
    finally:
        _pending.discard(path)
        for f in (path, answer):
            with contextlib.suppress(OSError):
                f.unlink()


def report(rid: str, text: str) -> str:
    """The result, also left for the app (the card shows it even if the model stopped waiting)."""
    if rid and APPROVALS is not None:
        with contextlib.suppress(OSError):
            _write_json(APPROVALS / f"{rid}.result.json", {"report": text})
    return text


def log(m: dict, action: str, what: str, how: str, result: str) -> None:
    if not LOG_FILE:
        return
    with contextlib.suppress(OSError):
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "machine": m["name"],
                                "where": where(m), "action": action, "what": what[:2000], "how": how,
                                "result": result[:300], "who": WHO}) + "\n")


def ssh_trouble(err: str) -> str:
    """What went wrong when ssh itself failed (exit code 255), said so the model can tell the user."""
    e = err.lower()
    if "host key verification failed" in e or "no " in e and "host key is known" in e:
        return ("couldn't connect over SSH: this Mac doesn't trust that machine's host key yet. Ask the user "
                "to connect once themselves in Terminal (ssh HOST) and check the key it shows; don't work "
                "around it")
    if "remote host identification has changed" in e:
        return ("couldn't connect over SSH: the machine's host key CHANGED since this Mac last saw it (a "
                "reinstall, or someone in between). Tell the user; don't work around it")
    if "permission denied" in e:
        return ("couldn't sign in over SSH: the machine refused this Mac's keys, and no password is asked "
                "here. Ask the user to click Sign in on the machine's row (Machines, on the Chat tab): they "
                "type the password into ssh in Terminal, and then try again. Or they can set up a key "
                "(ssh-copy-id HOST in Terminal, once), or check the user name in the machine's address")
    if "could not resolve hostname" in e:
        return "couldn't connect over SSH: that host name isn't known (check the machine's address)"
    if "timed out" in e:
        return "couldn't connect over SSH: the machine didn't answer in time (off, or the network is down)"
    return "couldn't connect over SSH (exit code 255)"


def _err(m: dict, code: int, err: bytes) -> str:
    e = err.decode("utf-8", errors="replace").strip()
    if code == 255 and m["transport"] == "ssh":
        return ssh_trouble(e).replace("HOST", m["host"])
    return e or f"exit code {code}"


def _cut(text: str) -> str:
    return text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + f"\n...[{len(text) - MAX_OUTPUT} more characters]"


def _machine(name: str) -> tuple[dict | None, str]:
    m = find(name)
    if m is None:
        names = ", ".join(x["name"] for x in machines()) or "none yet"
        return None, (f"NOT RUN: no machine {name!r} in this chat (it has: {names}). Only the user can add "
                      f"one, in the chat's Machines (Chat tab).")
    return m, ""


# --------------------------------------------------------------------------- the shell's state

ENV_LINE = re.compile(r"^declare -x ([A-Za-z_][A-Za-z0-9_]*)(?:=\"(.*)\")?$")
SKIP_ENV = {"PWD", "OLDPWD", "SHLVL", "_", "SSH_CLIENT", "SSH_CONNECTION", "SSH_TTY"}


def _bash_script(m: dict, command: str) -> str:
    st = STATE.get(m["name"], {})
    lines = []
    if st.get("dir"):
        lines.append(f"cd {shlex.quote(st['dir'])} 2>/dev/null || true")
    for k, v in st.get("env", {}).items():
        lines.append(f"export {k}={shlex.quote(v)}")
    lines += ["export -p", f"printf '%s\\n' '{BEFORE}'", command, "__qwo_status=$?",
              f"printf '\\n%s\\n' '{MARK}'", "pwd", "export -p", "exit $__qwo_status"]
    return "\n".join(lines) + "\n"


def _ps_script(m: dict, command: str) -> str:
    st = STATE.get(m["name"], {})
    lines = ["$ErrorActionPreference = 'Continue'"]
    if st.get("dir"):
        lines.append("Set-Location -LiteralPath '" + st["dir"].replace("'", "''") + "' -ErrorAction SilentlyContinue")
    for k, v in st.get("env", {}).items():
        lines.append(f"$env:{k} = '" + v.replace("'", "''") + "'")
    lines += ["$global:LASTEXITCODE = 0", command, "$__qwo = if ($?) { $LASTEXITCODE } else { 1 }",
              f"Write-Output ''; Write-Output '{MARK}'; Write-Output (Get-Location).Path", "exit $__qwo"]
    return "\n".join(lines) + "\n"


def _exports(text: str) -> dict[str, str]:
    env = {}
    for line in text.splitlines():
        g = ENV_LINE.match(line)
        if g and g.group(1) not in SKIP_ENV and g.group(2) is not None:
            env[g.group(1)] = re.sub(r'\\([\\"$`])', r"\1", g.group(2))     # (bash's quoting, undone)
    return env


def _keep_state(m: dict, out: str) -> str:
    """Take the shell's state (its folder; on bash the variables the command exported, from the
    exports before and after it); give back the command's own output."""
    head, mark, tail = out.rpartition("\n" + MARK + "\n")
    if not mark:
        return out
    st = STATE.setdefault(m["name"], {})
    rest = tail.splitlines()
    if rest:
        st["dir"] = rest[0].strip()
    if windows(m):
        return head
    before, sep, text = head.partition(BEFORE + "\n")
    if not sep:
        return head
    pre, post = _exports(before), _exports("\n".join(rest[1:]))
    env = dict(st.get("env", {}))
    for k, v in post.items():
        if pre.get(k) != v:
            env[k] = v
    for k in pre:
        if k not in post:
            env.pop(k, None)
    st["env"] = env
    return text


# --------------------------------------------------------------------------- tools

@mcp.tool()
def list_machines() -> str:
    """The machines you may work on in this chat, and how each is reached."""
    ms = machines()
    if not ms:
        return "No machines in this chat yet: the user adds them in the chat (Machines, on the Chat tab)."
    return "\n".join(f"- {m['name']}: {where(m)}" for m in ms)


@mcp.tool()
def run_command(machine: str, command: str, purpose: str = "", timeout_seconds: int = 120) -> str:
    """Run a shell command on one of the chat's machines (bash; PowerShell on Windows), after the user
    approves it. It starts in the folder the last command on that machine ended in, with the variables
    it exported. Not sandboxed: it runs as the user's account there. For another machine, give its name
    as `machine`: don't run ssh from this-mac to reach it."""
    m, why = _machine(machine)
    if m is None:
        return why
    timeout = max(1, min(int(timeout_seconds or 120), 3600))
    ok, how, rid = ask(m, "run", command, purpose, [{"label": "Time limit", "value": f"{timeout} s", "warn": False}])
    if not ok:
        log(m, "run", command, how, "not run")
        return report(rid, f"NOT RUN: {how}")
    script = _ps_script(m, command) if windows(m) else _bash_script(m, command)
    t0 = time.monotonic()
    code, out, err, timed_out = run_on(m, script, timeout=timeout)
    text = _keep_state(m, out.decode("utf-8", errors="replace"))
    status = f"stopped at the time limit ({timeout} s)" if timed_out else f"exit code {code}"
    if code == 255 and m["transport"] == "ssh" and not text.strip():
        status = ssh_trouble(err.decode("utf-8", errors="replace")).replace("HOST", m["host"])
    res = f"on {m['name']} ({where(m)}) · {how}\n{status} · {time.monotonic() - t0:.2f} s"
    if text.strip():
        res += "\n--- stdout ---\n" + _cut(text.rstrip("\n"))
    e = err.decode("utf-8", errors="replace").strip()
    if e:
        res += "\n--- stderr ---\n" + _cut(e)
    log(m, "run", command, how, status)
    return report(rid, res)


@mcp.tool()
def read_file(machine: str, path: str, purpose: str = "") -> str:
    """Read a text file on one of the chat's machines (up to 2 MB), after the user approves it."""
    m, why = _machine(machine)
    if m is None:
        return why
    ok, how, rid = ask(m, "read", f"read {path}", purpose, [])
    if not ok:
        log(m, "read", path, how, "not read")
        return report(rid, f"NOT READ: {how}")
    if windows(m):
        script = ("$b = [IO.File]::ReadAllBytes('" + path.replace("'", "''") + "'); "
                  f"[Console]::Out.Write([Convert]::ToBase64String($b[0..([Math]::Min($b.Length, {MAX_FILE}) - 1)]))")
        code, out, err, _ = run_on(m, script, timeout=120)
        data = base64.b64decode(out.strip() or b"") if code == 0 else b""
    else:
        code, data, err, _ = run_on(m, f"head -c {MAX_FILE} -- {shlex.quote(path)}", timeout=120)
    if code != 0:
        msg = _err(m, code, err)
        log(m, "read", path, how, msg)
        return report(rid, f"COULD NOT READ {path} on {m['name']}: {msg}")
    log(m, "read", path, how, f"{len(data)} bytes")
    return report(rid, f"{path} on {m['name']} · {how}\n" + data.decode("utf-8", errors="replace"))


@mcp.tool()
def write_file(machine: str, path: str, content: str, purpose: str = "") -> str:
    """Write (replace) a text file on one of the chat's machines, after the user approves it."""
    m, why = _machine(machine)
    if m is None:
        return why
    preview = content if len(content) <= 2000 else content[:2000] + f"\n…[{len(content) - 2000} more characters]"
    ok, how, rid = ask(m, "write", f"write {path}:\n{preview}", purpose,
                       [{"label": "Writes", "value": f"{path} ({len(content.encode())} bytes), replacing it",
                         "warn": True}])
    if not ok:
        log(m, "write", path, how, "not written")
        return report(rid, f"NOT WRITTEN: {how}")
    data = content.encode("utf-8")
    if windows(m):
        script = ("[IO.File]::WriteAllBytes('" + path.replace("'", "''") + "', [Convert]::FromBase64String('"
                  + base64.b64encode(data).decode() + "'))")
        code, _, err, _ = run_on(m, script, timeout=120)
    else:
        code, _, err, _ = run_on(m, f"cat > {shlex.quote(path)}", timeout=120, stdin=data)
    result = "written" if code == 0 else _err(m, code, err)
    log(m, "write", path, how, result)
    return report(rid, f"{path} on {m['name']} · {how}\n{result}")


@mcp.tool()
def list_processes(machine: str, purpose: str = "") -> str:
    """The processes running on one of the chat's machines (after the user approves it)."""
    m, why = _machine(machine)
    if m is None:
        return why
    ok, how, rid = ask(m, "processes", "list the running processes", purpose, [])
    if not ok:
        return report(rid, f"NOT RUN: {how}")
    script = ("Get-Process | Sort-Object CPU -Descending | Select-Object -First 200 Id,ProcessName,CPU,WS | "
              "Format-Table -AutoSize | Out-String -Width 200") if windows(m) else \
        "ps -A -o pid=,ppid=,user=,%cpu=,%mem=,etime=,comm= | head -400"
    code, out, err, _ = run_on(m, script, timeout=60)
    log(m, "processes", "", how, f"exit code {code}")
    return report(rid, f"processes on {m['name']} · {how}\n" + _cut(out.decode("utf-8", errors="replace")) +
                  (("\n--- stderr ---\n" + err.decode("utf-8", errors="replace")) if code else ""))


@mcp.tool()
def stop_process(machine: str, pid: int, purpose: str = "") -> str:
    """Stop a process on one of the chat's machines, after the user approves it."""
    m, why = _machine(machine)
    if m is None:
        return why
    pid = int(pid)
    ok, how, rid = ask(m, "stop", f"stop process {pid}", purpose,
                       [{"label": "Stops", "value": f"process {pid}", "warn": True}])
    if not ok:
        log(m, "stop", str(pid), how, "not stopped")
        return report(rid, f"NOT STOPPED: {how}")
    code, _, err, _ = run_on(m, f"Stop-Process -Id {pid}" if windows(m) else f"kill {pid}", timeout=30)
    result = "stopped" if code == 0 else _err(m, code, err)
    log(m, "stop", str(pid), how, result)
    return report(rid, f"process {pid} on {m['name']} · {how}\n{result}")


@mcp.tool()
def copy_file(from_machine: str, from_path: str, to_machine: str, to_path: str, purpose: str = "") -> str:
    """Copy a file from one of the chat's machines to another (or the same), up to 200 MB, after the
    user approves it. It replaces what is at to_path."""
    src, why = _machine(from_machine)
    if src is None:
        return why
    dst, why = _machine(to_machine)
    if dst is None:
        return why
    if windows(src) or windows(dst):
        return "NOT COPIED: copying to or from a Windows machine isn't there yet; use read_file and write_file"
    ok, how, rid = ask(dst, "copy", f"copy {from_machine}:{from_path} → {to_machine}:{to_path}", purpose,
                       [{"label": "Reads", "value": f"{from_path} on {src['name']}: {where(src)}", "warn": True},
                        {"label": "Writes", "value": f"{to_path}, replacing it", "warn": True}])
    if not ok:
        log(dst, "copy", f"{from_machine}:{from_path} -> {to_path}", how, "not copied")
        return report(rid, f"NOT COPIED: {how}")
    code, data, err, _ = run_on(src, f"head -c {MAX_COPY + 1} -- {shlex.quote(from_path)}", timeout=600)
    if code != 0 or len(data) > MAX_COPY:
        msg = "larger than 200 MB" if code == 0 else _err(src, code, err)
        return report(rid, f"NOT COPIED: couldn't read {from_path} on {src['name']}: {msg}")
    code, _, err, _ = run_on(dst, f"cat > {shlex.quote(to_path)}", timeout=600, stdin=data)
    result = f"copied {len(data)} bytes" if code == 0 else _err(dst, code, err)
    log(dst, "copy", f"{from_machine}:{from_path} -> {to_path}", how, result)
    return report(rid, f"{from_machine}:{from_path} → {to_machine}:{to_path} · {how}\n{result}")


# --------------------------------------------------------------------------- start and end

def private_dir(path: str) -> str:
    """The folder, made if need be, only if it's yours alone: a real folder (not a link), owned by you,
    nobody else's to open (it may be in /tmp). "" if not."""
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)
    try:
        st = os.lstat(path)
    except OSError:
        return ""
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        return ""
    return path


def _cleanup() -> None:
    for p in list(_pending):
        for f in (p, p.with_name(p.stem + ".answer.json")):
            with contextlib.suppress(OSError):
                f.unlink()
    if CONTROL_DIR:
        for m in machines():
            if m["transport"] == "ssh" and m["name"] in _looked and m["name"] not in _theirs:
                with contextlib.suppress(Exception):
                    subprocess.run(ssh_base(m)[:-2] + ["-O", "exit", "--", destination(m["host"])], capture_output=True, timeout=5)
        if OWN_CONTROL_DIR:
            shutil.rmtree(CONTROL_DIR, ignore_errors=True)


def main(argv=None) -> None:
    global MACHINES_FILE, APPROVALS, ALLOW_FILE, LOG_FILE, WHO, CONTROL_DIR, OWN_CONTROL_DIR
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--machines", required=True, help="the chat's machines (machines.json)")
    ap.add_argument("--approvals", help="folder where requests wait for the app's answer")
    ap.add_argument("--allow-file", help="machines_allow.json: Always on a machine")
    ap.add_argument("--log", help="machines.jsonl: what was done where")
    ap.add_argument("--who", default="", help="who asks, shown with each request")
    ap.add_argument("--control-dir", help="where SSH connections are kept (shared with Terminal's Sign in)")
    a = ap.parse_args(argv)
    MACHINES_FILE = Path(a.machines).expanduser()
    APPROVALS = Path(a.approvals).expanduser() if a.approvals else None
    ALLOW_FILE = Path(a.allow_file).expanduser() if a.allow_file else None
    LOG_FILE = Path(a.log).expanduser() if a.log else None
    WHO = a.who or os.environ.get("AI_CONSOLE_WORKER", "")
    CONTROL_DIR = private_dir(a.control_dir) if a.control_dir else ""
    if not CONTROL_DIR:                                  # (short: a socket's path is at most 104 bytes)
        CONTROL_DIR, OWN_CONTROL_DIR = tempfile.mkdtemp(prefix="qwo-ssh-"), True
        os.chmod(CONTROL_DIR, 0o700)
    atexit.register(_cleanup)
    signal.signal(signal.SIGTERM, lambda *_: (_cleanup(), os._exit(0)))
    mcp.run()


if __name__ == "__main__":
    main()
