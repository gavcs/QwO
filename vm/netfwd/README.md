# netfwd

The way out of a sandbox box whose network has a scope (see `python/netscope.py` and the README's
"Network scope"), and the way in to a Docker box's screen.

    netfwd PORT SOCKET -- PROGRAM [ARGS...]
    netfwd relay PORT HOST HOSTPORT
    netfwd stdio SOCKET

- In an Apple container the box has no network; QwO relays its proxy into the box as a Unix socket,
  and `netfwd PORT SOCKET -- ...` listens on 127.0.0.1:3128, passes each connection to that socket,
  and runs the program.
- Docker's shared folders can't carry a Unix socket. A scoped Docker box goes on an internal network
  with no way out, and `netfwd relay` runs in a small relay box on that network and on one that
  reaches the Mac: it listens on PORT and passes each connection to HOST:HOSTPORT, QwO's proxy (HOST
  is an IPv4 address or a name in `/etc/hosts`, from Docker's `--add-host qwo-mac:host-gateway`). It
  ends once the proxy has gone (checked every 5 s).
- `netfwd stdio SOCKET` passes its standard input and output to SOCKET: QwO reaches a Docker box's
  screen with `docker exec -i BOX netfwd stdio /var/tmp/qwo-display.sock`.

The built programs are in `python/netfwd/` (so they ship with the app's Python files): static,
stripped Linux binaries for arm64 (what QwO's VMs run, Intel boxes included) and x86-64 (for Docker
on Intel Macs, later).

## Building them

`build.py` builds both in Alpine Linux boxes with QwO's own Apple-container helper (macOS 26 on Apple
silicon, Apple containers set up in QwO). It installs `build-base` in a throwaway box, compiles
`netfwd.c` with `gcc -static -Os -s`, and writes the two programs next to `netfwd.c` in the build folder:

    python3 vm/netfwd/build.py <build folder>
    cp <build folder>/netfwd-linux-* python/netfwd/

Built on 2026-12-26 with Alpine 3 (gcc, musl):

    c24af6fb7304d6e5221dd1c7335e585e154e57e28f80ab74ba9c114c1621fb7e  netfwd-linux-arm64
    0dc67a7c4bbe3243277bce3cb1977679fa7ddd88181c4ce0ed8f7d94d8de5bcd  netfwd-linux-x86_64
