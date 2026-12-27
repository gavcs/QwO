#!/usr/bin/env python3
"""A Docker job's helper on the Mac: what aiconsole-vm is for an Apple container's job.

    python3 docker_job.py --name NAME --status FILE [--owner-pid PID] [--stop-file FILE]
                          [--display HOST_SOCKET:GUEST_SOCKET --netfwd GUEST_PATH]
                          [--relay NAME] [--network NAME] -- docker run ...

It runs the `docker run` command and ends when it does, with its exit code. Meanwhile:
  - QwO gone (--owner-pid) or the Stop button pressed (--stop-file appears): the container is
    killed, and --status says why ({"error": "stopped: QwO closed"} or {"stopped": ...}), as
    aiconsole-vm's status does. A job outlives the code runner that started it (Codex ends its
    servers between messages), never QwO.
  - --display: Docker's shared folders can't carry a Unix socket, so the box's display socket is
    served on HOST_SOCKET here, each connection through `docker exec -i NAME netfwd stdio`.
  - --relay, --network: a network scope's relay box and internal network, removed at the end.
SIGTERM kills the container too. Needs only the standard library (and netscope.py beside it).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netscope import _alive  # noqa: E402


class Keeper:
    def __init__(self, a: argparse.Namespace, run: list[str]):
        self.a = a
        self.run = run
        self.docker = run[0]
        self.proc: subprocess.Popen | None = None
        self.done = threading.Event()
        self.why = ""

    def docker_cmd(self, *args: str, timeout: float = 30) -> None:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run([self.docker, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=timeout)

    def stop(self, why: str, status: dict) -> None:
        if self.why:
            return
        self.why = why
        with contextlib.suppress(OSError):
            Path(self.a.status).write_text(json.dumps(status), encoding="utf-8")
        self.docker_cmd("kill", self.a.name, timeout=20)

    def watch(self) -> None:
        while not self.done.wait(1.0):
            if self.a.owner_pid and not _alive(self.a.owner_pid):
                self.stop("QwO closed", {"error": "stopped: QwO closed"})
            elif self.a.stop_file and os.path.exists(self.a.stop_file):
                self.stop("stopped by the user", {"stopped": "stopped by the user"})

    # ---- the display, through docker exec

    def serve_display(self, host_sock: str, guest_sock: str) -> None:
        with contextlib.suppress(OSError):
            os.unlink(host_sock)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(host_sock)
        os.chmod(host_sock, 0o600)
        listener.listen(8)
        listener.settimeout(1.0)
        try:
            while not self.done.is_set():
                try:
                    conn, _ = listener.accept()
                except TimeoutError:
                    continue
                except OSError:
                    break
                threading.Thread(target=self.pass_on, args=(conn, guest_sock), daemon=True).start()
        finally:
            listener.close()
            with contextlib.suppress(OSError):
                os.unlink(host_sock)

    def pass_on(self, conn: socket.socket, guest_sock: str) -> None:
        conn.settimeout(None)
        try:
            p = subprocess.Popen([self.docker, "exec", "-i", self.a.name, self.a.netfwd, "stdio", guest_sock],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except OSError:
            conn.close()
            return

        def inward():
            try:
                while chunk := conn.recv(65536):
                    p.stdin.write(chunk)
            except OSError:
                pass
            with contextlib.suppress(OSError):
                p.stdin.close()

        t = threading.Thread(target=inward, daemon=True)
        t.start()
        try:
            while chunk := p.stdout.read(65536):          # (unbuffered: what has come so far)
                conn.sendall(chunk)
        except OSError:
            pass
        with contextlib.suppress(OSError):
            conn.shutdown(socket.SHUT_RDWR)
        conn.close()
        with contextlib.suppress(OSError):
            p.kill()
        p.wait()

    # ----

    def main(self) -> int:
        signal.signal(signal.SIGTERM, lambda *_: self.stop("stopped", {"stopped": "stopped by the user"}))
        signal.signal(signal.SIGINT, lambda *_: self.stop("stopped", {"stopped": "stopped by the user"}))
        threading.Thread(target=self.watch, daemon=True).start()
        if self.a.display:
            host_sock, _, guest_sock = self.a.display.rpartition(":")
            threading.Thread(target=self.serve_display, args=(host_sock, guest_sock), daemon=True).start()
        code = 1
        try:
            self.proc = subprocess.Popen(self.run, stdin=subprocess.DEVNULL)
            while True:
                try:
                    code = self.proc.wait()
                    break
                except InterruptedError:
                    continue
        except OSError as e:
            print(f"docker_job: could not start Docker: {e}", file=sys.stderr)
        finally:
            self.done.set()
            if self.a.display:
                with contextlib.suppress(OSError):
                    os.unlink(self.a.display.rpartition(":")[0])
            if self.a.relay:
                self.docker_cmd("rm", "-f", self.a.relay)
            if self.a.network:
                for _ in range(5):                  # (it may take Docker a moment to let go of it)
                    r = subprocess.run([self.docker, "network", "rm", self.a.network], capture_output=True)
                    if r.returncode == 0 or b"not found" in r.stderr:
                        break
                    time.sleep(0.5)
        return code


def main(argv: list[str]) -> int:
    if "--" not in argv:
        print(__doc__, file=sys.stderr)
        return 2
    i = argv.index("--")
    ap = argparse.ArgumentParser(prog="docker_job.py")
    ap.add_argument("--name", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--owner-pid", type=int, default=0)
    ap.add_argument("--stop-file", default="")
    ap.add_argument("--display", default="")
    ap.add_argument("--netfwd", default="")
    ap.add_argument("--relay", default="")
    ap.add_argument("--network", default="")
    a = ap.parse_args(argv[:i])
    run = argv[i + 1:]
    if not run or (a.display and not a.netfwd):
        print(__doc__, file=sys.stderr)
        return 2
    return Keeper(a, run).main()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
