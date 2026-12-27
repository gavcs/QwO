#!/usr/bin/env python3
"""Checks on GUI programs in a sandbox box: python/display.py and start_app.

    python3 display_checks.py <project root> <temp dir>

Offline, with stand-ins: a screenshot of a stand-in VNC display (tests/fake_vnc.py) is a PNG of what
it shows; the display job's script starts Xvnc on the box's socket and then the program; a display
job in an Apple container (the stand-in helper, tests/fake_vm.py) gets the socket relayed out to a
folder of yours, and its status names it; a Docker job (tests/fake_docker.py) gets it through its helper
(python/docker_job.py) and docker exec; Seatbelt says it can't. Prints one "ok"/"FAILED"
line per check; exit code 1 if any failed.
"""
import json
import os
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

ROOT, TMP = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "python"))
import display  # noqa: E402
import sandbox  # noqa: E402

failures = 0


def check(ok, what):
    global failures
    print(f"  {'ok' if ok else 'FAILED'}: {what}")
    failures += 0 if ok else 1


TMP.mkdir(parents=True, exist_ok=True)

# ---- a screenshot of a stand-in display ------------------------------------------------------
sock = str(TMP / "vnc.sock")
events = TMP / "events.jsonl"
fake = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_vnc.py"), sock, str(events), "64", "40"])
for _ in range(100):
    if os.path.exists(sock):
        break
    time.sleep(0.05)
try:
    png, w, h = display.screenshot(sock)
    ok = png.startswith(b"\x89PNG\r\n\x1a\n") and (w, h) == (64, 40)
    # Decode the PNG (filter 0 rows, as display.png writes them) and look at two pixels.
    idat = b"".join(png[i + 8:i + 8 + struct.unpack(">I", png[i:i + 4])[0]]
                    for i in range(8, len(png) - 12) if png[i + 4:i + 8] == b"IDAT")
    raw = zlib.decompress(idat)
    row = 1 + w * 3

    def px(x, y):
        return tuple(raw[y * row + 1 + x * 3:y * row + 4 + x * 3])
    check(ok and px(10, 5) == (255, 0, 0) and px(10, 35) == (0, 0, 255),
          "a screenshot of the display is a PNG of what it shows")
finally:
    fake.kill()
    fake.wait()
# Xvnc can answer the first request with only a part (the cursor's corner): still the whole screen.
os.environ["FAKE_VNC_PARTIAL"] = "1"
sock2 = str(TMP / "vnc2.sock")
fake = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_vnc.py"), sock2, str(events), "64", "40"])
for _ in range(100):
    if os.path.exists(sock2):
        break
    time.sleep(0.05)
try:
    png, w, h = display.screenshot(sock2)
    idat = b"".join(png[i + 8:i + 8 + struct.unpack(">I", png[i:i + 4])[0]]
                    for i in range(8, len(png) - 12) if png[i + 4:i + 8] == b"IDAT")
    raw = zlib.decompress(idat)
    row = 1 + w * 3
    check(tuple(raw[35 * row + 1 + 40 * 3:35 * row + 4 + 40 * 3]) == (0, 0, 255),
          "a display that answers in parts first still gives the whole screen (not black)")
finally:
    fake.kill()
    fake.wait()
    del os.environ["FAKE_VNC_PARTIAL"]
try:
    display.screenshot(str(TMP / "nothing.sock"))
    check(False, "no display: says so")
except display.VNCError as e:
    check("can't reach the display" in str(e), "no display: says so")

# ---- the display job ------------------------------------------------------------------------
script = display.job_script("xclock")
check(f"-rfbunixpath {display.GUEST_SOCKET}" in script and "-SecurityTypes None" in script and
      "-rfbport -1" in script and "export DISPLAY=:1\n" in script and script.rstrip().endswith("\nxclock") and
      script.index("Xvnc :1") < script.index("export DISPLAY") < script.index("\nxclock"),
      "the job starts Xvnc on the box's socket (no TCP, no password), then the program on its display")
check("for wm in openbox fluxbox icewm xfwm4 twm" in script and script.index("for wm in") < script.index("\nxclock"),
      "a window manager starts before the program, when the box has one")
check(display.GUEST_SOCKET.startswith("/var/tmp/") and display.XVNC_PACKAGES["apt"] == ["tigervnc-standalone-server"],
      "the socket is on the box's own file system; where Xvnc comes from is known")

vm = TMP / "vm"
sandbox.VM_HELPER = str(ROOT / "tests" / "fake_vm.py")
sandbox.VM_DIR = str(vm)
os.environ["FAKE_VM_DIR"] = str(TMP / "fake_vm")
(vm).mkdir(exist_ok=True)
k = sandbox.vm_kernel()
(vm / k["file"]).write_bytes(b"kernel")
sandbox._apple_seen = (0.0, "")
ws = TMP / "ws"
jobs = TMP / "jobs"
owner = subprocess.Popen(["/bin/sleep", "60"])
job, why = sandbox.start_job("job-app", "sleep 3", str(ws), str(jobs), backend="apple", display=True, timeout=30,
                             owner_pid=owner.pid)
args = []
for _ in range(100):                          # the job's helper writes its call once it has started
    calls = [json.loads(x) for x in open(TMP / "fake_vm" / "calls.jsonl")] if (TMP / "fake_vm" / "calls.jsonl").exists() else []
    args = next((c for c in calls if c[:1] == ["run"]), [])
    if args:
        break
    time.sleep(0.05)
out = args[args.index("--socket-out") + 1] if "--socket-out" in args else ""
status = json.loads(Path(job.status).read_text()) if job else {}
check(job is not None and out == f"{display.GUEST_SOCKET}:{job.display}" and status.get("display") == job.display and
      len(job.display) < 104 and oct(os.stat(Path(job.display).parent).st_mode & 0o777) == "0o700",
      "a display job relays the box's display out to a socket in a folder only you can open, and its status names it")
check(args[args.index("--owner-pid") + 1] == str(owner.pid) if "--owner-pid" in args else False,
      "a job ends with QwO (its owner), not with the code runner that started it")
check("--stop-file" in args and args[args.index("--stop-file") + 1] == str(jobs / "job-app.stop"),
      "...and the Stop button reaches its helper even with no code runner there")
long, _ = sandbox.start_job("job-long", "sleep 4", str(ws), str(jobs), backend="apple", timeout=30, owner_pid=owner.pid)
adopted = sandbox.adopt_job(str(jobs), "job-long") if long else None
check(adopted is not None and adopted.proc.pid == long.proc.pid and adopted.proc.poll() is None,
      "a code runner that comes later (Codex starts one a message) takes over a job still running")
if long:
    sandbox.stop_job(adopted, "test")
    check(long.proc.wait(timeout=10) is not None, "...and can stop it")
    sandbox.finish_job(long)
owner.kill()
owner.wait()
if job:
    sandbox.finish_job(job)
    check(not Path(job.display).parent.exists() and "display" not in json.loads(Path(job.status).read_text()),
          "...which goes when the job ends")
check(sandbox.adopt_job(str(jobs), "job-app") is None, "...and no code runner takes over a job that has ended")
# A job with a network scope: its proxy is a process of its own (it outlives the code runner), which
# ends once the job does; a later code runner's finish says where it went.
owner = subprocess.Popen(["/bin/sleep", "60"])
scoped, why = sandbox.start_job("job-net", "sleep 2", str(ws), str(jobs), backend="apple", hosts=["pypi.org"],
                                owner_pid=owner.pid, display=True, timeout=30)
args = []
for _ in range(100):
    calls = [json.loads(x) for x in open(TMP / "fake_vm" / "calls.jsonl")] if (TMP / "fake_vm" / "calls.jsonl").exists() else []
    args = next((c for c in reversed(calls) if c[:1] == ["run"] and any("job-net" in x for x in c)), [])
    if args:
        break
    time.sleep(0.05)
own_proxy = scoped is not None and sandbox._proxy_running(jobs, "job-net")
check(own_proxy and "--socket" in args and "--socket-out" in args and "--network" not in args,
      "a job with a network scope gets a proxy of its own, and a GUI program keeps its screen with it")
if scoped:
    done = sandbox.finish_job(sandbox.adopt_job(str(jobs), "job-net") or scoped)
    gone = not sandbox._proxy_running(jobs, "job-net")
    check(gone and done.get("network") == "it reached nothing" and not (jobs / "job-net.net.jsonl").exists(),
          "...which ends with the job; its finish says where it went")
owner.kill()
owner.wait()
job, why = sandbox.start_job("job-app2", "sleep 1", str(ws), str(jobs), backend="seatbelt", display=True)
check(job is None and why, "Seatbelt can't run GUI programs, and says so")

# ---- Docker (a stand-in CLI): its shared folders can't carry a socket ----------------------------
docker_state = TMP / "fake_docker"
os.environ["AI_CONSOLE_DOCKER"] = str(ROOT / "tests" / "fake_docker.py")
os.environ["FAKE_DOCKER_DIR"] = str(docker_state)
sandbox._docker_seen = (0.0, "")


def docker_calls():
    f = docker_state / "calls.jsonl"
    return [json.loads(x) for x in open(f)] if f.exists() else []


def command_of(pid):
    return subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout


owner = subprocess.Popen(["/bin/sleep", "60"])
djob, why = sandbox.start_job("job-docker", "sleep 1", str(ws), str(jobs), backend="docker", display=True,
                              hosts=["pypi.org"], owner_pid=owner.pid, timeout=30)
helper = command_of(djob.proc.pid) if djob else ""
box = []
for _ in range(100):                          # (the helper starts docker run)
    box = next((c for c in docker_calls() if c[:1] == ["run"] and "-d" not in c and "job-docker" in " ".join(c)), [])
    if box:
        break
    time.sleep(0.05)
net = box[box.index("--network") + 1] if "--network" in box else ""
check(djob is not None and "docker_job.py" in helper and f"--owner-pid {owner.pid}" in helper
      and f"--stop-file {jobs / 'job-docker.stop'}" in helper
      and f"--display {djob.display}:{display.GUEST_SOCKET}" in helper,
      "a Docker job runs under a helper of its own, which ends it with QwO and on Stop, and serves its screen")
check(net.startswith("qwo-scope-") and "/var/tmp:rw,size=64m" in box
      and any(a.endswith(":/run/qwo-netfwd:ro") for a in box) and sandbox._proxy_running(jobs, "job-docker"),
      "...in a box held to its scope (an internal network, its own proxy), with a socket folder and netfwd")
if djob:
    djob.proc.wait(timeout=20)
    done = sandbox.finish_job(djob)
    calls = docker_calls()
    check(["network", "rm", net] in calls and any(c[:2] == ["rm", "-f"] and c[2].startswith("qwo-relay-") for c in calls)
          and not Path(djob.display).parent.exists() and done.get("network") == "it reached nothing",
          "...whose relay and network go when it ends, with its screen's folder")
owner.kill()
owner.wait()

# The helper itself: the screen through docker exec; Stop; QwO gone.
vnc_sock = str(TMP / "vnc3.sock")
fake = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fake_vnc.py"), vnc_sock, str(events), "64", "40"])
for _ in range(100):
    if os.path.exists(vnc_sock):
        break
    time.sleep(0.05)
host_dir = TMP / "dsock"
host_dir.mkdir(mode=0o700, exist_ok=True)
host_sock = str(host_dir / "display.sock")
status = TMP / "dj.vm.json"
stop = TMP / "dj.stop"
owner = subprocess.Popen(["/bin/sleep", "60"])
env = dict(os.environ, FAKE_DOCKER_EXEC_SOCKET=vnc_sock)
keeper = subprocess.Popen([sys.executable, str(ROOT / "python" / "docker_job.py"), "--name", "dj1",
                           "--status", str(status), "--stop-file", str(stop), "--owner-pid", str(owner.pid),
                           "--display", f"{host_sock}:{display.GUEST_SOCKET}", "--netfwd", "/run/qwo-netfwd/netfwd",
                           "--", str(ROOT / "tests" / "fake_docker.py"), "run", "--name", "dj1", "--rm",
                           "debian:stable-slim", "/bin/sleep", "30"], env=env)
try:
    shot = None
    for _ in range(100):
        try:
            shot = display.screenshot(host_sock, timeout=5)
            break
        except display.VNCError:
            time.sleep(0.1)
    check(shot is not None and shot[1:] == (64, 40) and oct(os.stat(host_sock).st_mode & 0o777) == "0o600",
          "the Docker helper serves the box's screen on a socket only you can open, through docker exec")
    check(["exec", "-i", "dj1", "/run/qwo-netfwd/netfwd", "stdio", display.GUEST_SOCKET] in docker_calls(),
          "...netfwd's stdio, in the box")
    stop.touch()
    t0 = time.monotonic()
    code = keeper.wait(timeout=15)
    check(code == 137 and json.loads(status.read_text()) == {"stopped": "stopped by the user"}
          and time.monotonic() - t0 < 5 and not os.path.exists(host_sock),
          "Stop ends the Docker box at once (its status says so), and its screen's socket goes")
    status.unlink()
    keeper = subprocess.Popen([sys.executable, str(ROOT / "python" / "docker_job.py"), "--name", "dj2",
                               "--status", str(status), "--owner-pid", str(owner.pid), "--",
                               str(ROOT / "tests" / "fake_docker.py"), "run", "--name", "dj2", "--rm",
                               "debian:stable-slim", "/bin/sleep", "30"], env=env)
    time.sleep(1)
    owner.kill()
    owner.wait()
    code = keeper.wait(timeout=15)
    check(code == 137 and json.loads(status.read_text()) == {"error": "stopped: QwO closed"},
          "a Docker job ends when QwO does, and says so")
finally:
    for proc in (fake, keeper, owner):
        if proc.poll() is None:
            proc.kill()
            proc.wait()
for k in ("AI_CONSOLE_DOCKER", "FAKE_DOCKER_DIR"):
    os.environ.pop(k, None)
sandbox._docker_seen = (0.0, "")

print(f"display checks: {failures} failure(s)")
sys.exit(1 if failures else 0)
