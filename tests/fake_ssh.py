#!/usr/bin/env python3
"""A stand-in for `ssh`, for tests of python/mcp_machines.py: runs the remote command on this machine.

    fake_ssh.py [-o OPTION]... [-T] [-O exit] -- HOST COMMAND...

Appends each call (its arguments) to $FAKE_SSH_LOG. The command is run the way sshd would: its words
joined with spaces, by /bin/sh -c, in $FAKE_SSH_HOME (a folder standing in for the remote home). A
host named "down" fails to connect (exit 255), "stranger" has a host key this Mac doesn't know, and
"locked" refuses the sign-in (both exit 255, as ssh does). `-O check` says a connection is open if
$FAKE_SSH_MASTERS has a file named for the host (you signed in from Terminal). With a remembered
password (SSH_ASKPASS, BatchMode=no) it asks the askpass, as ssh does, and wants $FAKE_SSH_PASSWORD.
"""
import json
import os
import subprocess
import sys

args = sys.argv[1:]
with open(os.environ.get("FAKE_SSH_LOG", "/dev/null"), "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\n")
i = 0
while i < len(args) and args[i] != "--":
    if args[i] == "-O":                      # a control command: is a connection open (check), end it (exit)
        host = args[args.index("--") + 1]
        masters = os.environ.get("FAKE_SSH_MASTERS", "")
        if args[i + 1] == "check":
            sys.exit(0 if masters and os.path.exists(os.path.join(masters, host)) else 255)
        sys.exit(0)
    i += 2 if args[i] in ("-o", "-O") else 1
host, command = args[i + 1], args[i + 2:]
if host == "down":
    sys.stderr.write("ssh: connect to host down port 22: Connection refused\n")
    sys.exit(255)
if host == "stranger":
    sys.stderr.write("No ED25519 host key is known for stranger and you have requested strict checking.\r\n"
                     "Host key verification failed.\r\n")
    sys.exit(255)
if os.environ.get("SSH_ASKPASS") and "BatchMode=no" in args:
    # A password to ask for (a remembered one): ssh asks its askpass, as the real one does.
    asked = subprocess.run([os.environ["SSH_ASKPASS"], f"{host}'s password: "], capture_output=True, text=True)
    if asked.stdout.strip() != os.environ.get("FAKE_SSH_PASSWORD", ""):
        sys.stderr.write(f"{host}: Permission denied (password).\r\n")
        sys.exit(255)
if host.split("@")[-1] == "locked":
    sys.stderr.write("me@locked: Permission denied (publickey,password).\r\n")
    sys.exit(255)
sys.exit(subprocess.run(["/bin/sh", "-c", " ".join(command)], cwd=os.environ.get("FAKE_SSH_HOME") or None).returncode)
