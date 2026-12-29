#!/usr/bin/env python3
"""Checks on the machines server (python/mcp_machines.py): this Mac and SSH machines, every action asked.

    python3 machines_checks.py <project root> <temp dir>

Offline: SSH is tests/fake_ssh.py (it runs the remote command here, in a folder standing in for the
remote home), and a thread stands in for the app, answering the approval requests. Prints one
"ok"/"FAILED" line per check; exit code 1 if any failed.
"""
import json
import os
import sys
import subprocess
import threading
import time
from pathlib import Path

ROOT, TMP = Path(sys.argv[1]), Path(sys.argv[2])
TMP.mkdir(parents=True, exist_ok=True)
os.environ["AI_CONSOLE_SSH"] = str(ROOT / "tests" / "fake_ssh.py")
os.environ["FAKE_SSH_LOG"] = str(TMP / "ssh.jsonl")
REMOTE = TMP / "remote-home"
REMOTE.mkdir(exist_ok=True)
os.environ["FAKE_SSH_HOME"] = str(REMOTE)
MASTERS = TMP / "masters"
MASTERS.mkdir(parents=True, exist_ok=True)
os.environ["FAKE_SSH_MASTERS"] = str(MASTERS)
sys.path.insert(0, str(ROOT / "python"))
import mcp_machines as mm  # noqa: E402

failures = 0


def check(ok, what):
    global failures
    print(f"  {'ok' if ok else 'FAILED'}: {what}")
    failures += 0 if ok else 1


APPROVALS = TMP / "approvals"
mm.MACHINES_FILE = TMP / "machines.json"
mm.APPROVALS = APPROVALS
mm.ALLOW_FILE = TMP / "machines_allow.json"
mm.LOG_FILE = TMP / "machines.jsonl"
mm.CONTROL_DIR = str(TMP / "ctl")
mm.MACHINES_FILE.write_text(json.dumps([
    {"name": "this-mac", "transport": "local"},
    {"name": "build-box", "transport": "ssh", "host": "build-box"},
    {"name": "gone", "transport": "ssh", "host": "down"},
    {"name": "new-box", "transport": "ssh", "host": "stranger"},
    {"name": "keyless", "transport": "ssh", "host": "me@locked"},
    {"name": "porty", "transport": "ssh", "host": "me@build-box:2222"},
    {"name": "keyed", "transport": "ssh", "host": "me@build-box", "key": "~/.ssh/lab_key"},
    {"name": "remembered", "transport": "ssh", "host": "me@pw-box:2200", "keychain": True},
    {"name": "bad", "transport": "ssh", "host": "-oProxyCommand=touch /tmp/x"}]))

# The app, standing in: answers each request as told, and keeps what it saw.
answers = []        # what to answer next: "allow" | "always" | "deny"
seen = []
stop = threading.Event()


def app():
    while not stop.is_set():
        for f in sorted(APPROVALS.glob("*.json")) if APPROVALS.exists() else []:
            if f.name.endswith((".answer.json", ".result.json", ".tmp")):
                continue
            ans = f.with_name(f.stem + ".answer.json")
            if ans.exists() or not answers:
                continue
            try:
                req = json.loads(f.read_text())
            except ValueError:
                continue
            seen.append(req)
            how = answers.pop(0)
            ans.write_text(json.dumps({"decision": "deny" if how == "deny" else "allow", "always": how == "always"}))
        time.sleep(0.05)


threading.Thread(target=app, daemon=True).start()

answers.append("allow")
out = mm.run_command("this-mac", "echo hello-$((40+2)); export QWO_X=1; cd /tmp", purpose="say hello")
req = seen[-1]
check("hello-42" in out and "exit code 0" in out and "allowed once" in out,
      "this Mac: a command runs once allowed, and its output comes back")
check(req["kind"] == "machine" and req["machine"] == "this-mac" and req["can_always"] and req["purpose"] == "say hello"
      and req["permissions"][0]["warn"] and "this Mac" in req["permissions"][0]["value"]
      and req["permissions"][1]["label"] == "Outside the sandbox",
      "...after a request that names the machine and says it's outside the sandbox (⚠)")
answers.append("allow")
out = mm.run_command("this-mac", 'pwd; echo "x=$QWO_X"')
check("/tmp" in out.replace("/private/tmp", "/tmp") and "x=1" in out,
      "...the shell keeps its folder and exported variables from one command to the next")
answers.append("deny")
out = mm.run_command("this-mac", "touch should-not-exist")
check(out.startswith("NOT RUN: the user said no") and not (Path.home() / "should-not-exist").exists(),
      "denied: nothing runs")

# SSH, through the stand-in: the connection's options, and your own ssh doing the signing in.
answers.append("allow")
out = mm.run_command("build-box", "echo remote; pwd", purpose="look around")
call = [json.loads(x) for x in open(TMP / "ssh.jsonl")][-1]
check("remote" in out and str(REMOTE.resolve()) in out.replace("/private/var", "/var") or str(REMOTE) in out,
      "SSH: a command runs on the machine (your ssh, in your home there)")
check("BatchMode=yes" in call and any(c.startswith("ControlPath=") for c in call) and "ControlMaster=auto" in call
      and call[call.index("--") + 1] == "build-box" and call[-2:] == ["bash", "-s"],
      "...with no password prompt (BatchMode), one connection kept (ControlMaster), the script on stdin")
answers.append("always")
mm.write_file("build-box", "notes.txt", "line one\nline two\n", purpose="write notes")
check((REMOTE / "notes.txt").read_text() == "line one\nline two\n" and json.loads(mm.ALLOW_FILE.read_text()) == {"build-box": True},
      "write_file writes it there; Always on this machine is remembered for that machine only")
n = len(seen)
out = mm.read_file("build-box", "notes.txt")
check(len(seen) == n and "line two" in out and "Always on build-box" in out,
      "...so later actions there go ahead without asking")
answers.append("deny")
out = mm.read_file("this-mac", "/etc/hosts")
check(len(seen) == n + 1 and out.startswith("NOT READ"), "...but another machine still asks")
answers.append("allow")
(REMOTE / "big.bin").write_bytes(os.urandom(5000))
mm.ALLOW_FILE.write_text("{}")
answers.append("allow")
out = mm.copy_file("build-box", "big.bin", "this-mac", str(TMP / "copied.bin"))
check((TMP / "copied.bin").read_bytes() == (REMOTE / "big.bin").read_bytes() and "copied 5000 bytes" in out,
      "copy_file copies between machines, byte for byte")
answers.clear()
out = mm.run_command("nowhere", "true")
check(out.startswith("NOT RUN: no machine 'nowhere'") and "Only the user can add one" in out,
      "a machine that isn't in the chat can't be used (the model can't add one)")
answers.append("allow")
out = mm.run_command("gone", "true")
check("couldn't connect over SSH" in out, "a machine that can't be reached says so")
answers.append("allow")
out = mm.run_command("new-box", "true")
check("doesn't trust that machine's host key" in out and "ssh stranger" in out,
      "...and an unknown host key says so, with what the user can do (connect once themselves)")
answers.append("allow")
out = mm.read_file("keyless", "notes.txt")
check("couldn't sign in over SSH" in out and "ssh-copy-id me@locked" in out and "Sign in on the machine's row" in out,
      "...and a refused sign-in (no key there) says so, with how to set one up")
answers.append("allow")
out = mm.run_command("porty", "echo on-a-port")
call = [json.loads(x) for x in open(TMP / "ssh.jsonl")][-1]
check("on-a-port" in out and call[call.index("--") + 1] == "ssh://me@build-box:2222" and
      mm.destination("me@box") == "me@box" and mm.destination("fe80::1") == "fe80::1" and
      mm.destination("[fe80::1]:2200") == "ssh://[fe80::1]:2200",
      "a machine on another port (user@host:port) is reached there, as ssh://user@host:port")
answers.append("allow")
mm.run_command("keyed", "true")
call = [json.loads(x) for x in open(TMP / "ssh.jsonl")][-1]
check(call[call.index("-i") + 1] == os.path.expanduser("~/.ssh/lab_key") and "IdentitiesOnly=yes" in call
      and "BatchMode=yes" in call,
      "a machine with a key file: ssh is given its path (only that key), still with no password prompt")
# A password you asked QwO to remember: ssh asks machine_askpass.sh, which reads it from the store.
import hashlib
SECRETS = TMP / "secrets"
SECRETS.mkdir(exist_ok=True)
os.environ["AI_CONSOLE_SECRETS_DIR"] = str(SECRETS)
(SECRETS / hashlib.sha256(b"ssh://me@pw-box:2200").hexdigest()).write_text("s3cret-pw")
os.environ["FAKE_SSH_PASSWORD"] = "s3cret-pw"
answers.append("allow")
out = mm.run_command("remembered", "echo signed-in-by-password")
call = [json.loads(x) for x in open(TMP / "ssh.jsonl")][-1]
check("signed-in-by-password" in out and "BatchMode=no" in call and "StrictHostKeyChecking=yes" in call
      and "NumberOfPasswordPrompts=1" in call and not any("s3cret" in c for c in call),
      "a remembered password: ssh asks for it (machine_askpass.sh, from the store), never on a command line, "
      "host keys only as already trusted")
os.environ["FAKE_SSH_PASSWORD"] = "another"
answers.append("allow")
out = mm.run_command("remembered", "true")
check("couldn't sign in over SSH" in out, "...a wrong one is a refused sign-in, said so")
askpass = Path(mm.__file__).resolve().parent / "machine_askpass.sh"
env = dict(os.environ, QWO_ASKPASS_ACCOUNT="ssh://me@pw-box:2200")
q1 = subprocess.run([str(askpass), "Are you sure you want to continue connecting (yes/no/[fingerprint])?"],
                    capture_output=True, text=True, env=env)
q2 = subprocess.run([str(askpass), "me@pw-box's password: "], capture_output=True, text=True, env=env)
check(q1.returncode != 0 and q1.stdout == "" and q2.stdout == "s3cret-pw",
      "...and the askpass answers only a password prompt, never a host key's question")
check("never by running ssh" in mm.mcp.instructions and "don't run ssh from this-mac" in (mm.run_command.__doc__ or ""),
      "the model is told to reach a machine by its name, not by ssh on this Mac")
n2 = len(seen)
out = mm.run_command("bad", "true")
check(out.startswith("NOT RUN: no machine 'bad'") and len(seen) == n2 and not Path("/tmp/x").exists(),
      "an SSH destination that looks like an option isn't a machine at all (nothing asked, nothing run)")
lines = [json.loads(x) for x in open(mm.LOG_FILE)]
check(len(lines) >= 8 and {"time", "machine", "where", "action", "what", "how", "result"} <= set(lines[0])
      and any(x["action"] == "write" and x["machine"] == "build-box" for x in lines),
      "every action is logged: where, what, how it was decided, how it ended")
check("build-box: build-box over SSH" in mm.list_machines() and "bad" not in mm.list_machines() and len(seen) == n2,
      "list_machines says what the chat has, without asking")

# A connection you opened (Sign in, in Terminal) is left open at the end; one this opened is ended.
mm.MACHINES_FILE.write_text(json.dumps([{"name": "mine", "transport": "ssh", "host": "signed-in"},
                                        {"name": "its", "transport": "ssh", "host": "build-box"}]))
(MASTERS / "signed-in").write_text("")
mm.ALLOW_FILE.write_text(json.dumps({"mine": True, "its": True}))
mm._looked.clear()
mm._theirs.clear()
mm.run_command("mine", "true")
mm.run_command("its", "true")
before = len(open(TMP / "ssh.jsonl").readlines())
Path(mm.CONTROL_DIR).mkdir(exist_ok=True)       # (shared with Terminal: not this one's to remove)
mm._cleanup()
ended = [json.loads(x) for x in open(TMP / "ssh.jsonl").readlines()[before:]]
ended = [c[c.index("--") + 1] for c in ended if "-O" in c and c[c.index("-O") + 1] == "exit"]
check(ended == ["build-box"] and Path(mm.CONTROL_DIR).is_dir(),
      "at the end, a connection you opened from Terminal is left open, the ones this opened are ended, "
      "and the shared folder stays")
d = TMP / "shared"
check(mm.private_dir(str(d)) == str(d) and (d.stat().st_mode & 0o777) == 0o700,
      "the folder shared with Terminal is made yours alone (0700)")
os.chmod(d, 0o755)
(TMP / "link").symlink_to(d)
check(mm.private_dir(str(d)) == "" and mm.private_dir(str(TMP / "link")) == "",
      "...and isn't used if others can open it, or it's a link")

stop.set()
print(f"machines checks: {failures} failure(s)")
sys.exit(1 if failures else 0)
