/*
 * netfwd: the way out of a QwO sandbox box whose network has a scope (python/netscope.py).
 *
 *     netfwd PORT SOCKET -- PROGRAM [ARGS...]
 *     netfwd relay PORT HOST HOSTPORT
 *     netfwd stdio SOCKET
 *
 * The first form is for Apple containers. The box has no network of its own. QwO relays its proxy
 * into the box as a Unix socket (SOCKET); netfwd listens on 127.0.0.1:PORT, passes every connection
 * to that socket, and runs PROGRAM. The proxy, on the Mac, decides what each connection may reach.
 * netfwd stops when PROGRAM's process ends (it is the box's main process), so it never outlives the run.
 *
 * The other two are for Docker, whose shared folders can't carry a Unix socket:
 *   relay  runs in a small box of its own, on the job's internal network (no way out) and on one that
 *          reaches the Mac. It listens on PORT and passes every connection to HOST:HOSTPORT (the
 *          proxy, on the Mac). HOST is an IPv4 address or a name in /etc/hosts (Docker's
 *          --add-host). It ends once the proxy has gone (checked every 5 s), so it can't outlive it.
 *   stdio  passes its standard input and output to SOCKET: the way to a box's display, through
 *          `docker exec -i`.
 *
 * Built static, for Linux (arm64 and x86-64), by vm/netfwd/build.sh. Plain C and POSIX only.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

static void die(const char *what) {
    fprintf(stderr, "netfwd: %s: %s\n", what, strerror(errno));
    exit(111);
}

static int write_all(int fd, const char *buf, ssize_t n) {
    while (n > 0) {
        ssize_t w = write(fd, buf, (size_t)n);
        if (w < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        buf += w;
        n -= w;
    }
    return 0;
}

/* Copies what in_a reads to out_b, and what in_b reads to out_a, until either side ends. */
static void splice_four(int in_a, int out_a, int in_b, int out_b) {
    char buf[65536];
    struct pollfd p[2] = {{in_a, POLLIN, 0}, {in_b, POLLIN, 0}};
    int out[2] = {out_b, out_a};
    for (;;) {
        if (poll(p, 2, -1) < 0) {
            if (errno == EINTR)
                continue;
            return;
        }
        for (int i = 0; i < 2; i++) {
            if (!(p[i].revents & (POLLIN | POLLHUP | POLLERR)))
                continue;
            ssize_t n = read(p[i].fd, buf, sizeof buf);
            if (n <= 0)
                return;
            if (write_all(out[i], buf, n) < 0)
                return;
        }
    }
}

static void splice_both(int a, int b) { splice_four(a, a, b, b); }

static int connect_unix(const char *path) {
    int u = socket(AF_UNIX, SOCK_STREAM, 0);
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof addr);
    addr.sun_family = AF_UNIX;
    strncpy(addr.sun_path, path, sizeof addr.sun_path - 1);
    if (u < 0 || connect(u, (struct sockaddr *)&addr, sizeof addr) < 0) {
        if (u >= 0)
            close(u);
        return -1;
    }
    return u;
}

static void serve(int listener, const char *path) {
    signal(SIGCHLD, SIG_IGN);                     /* no zombies from the connections */
    for (;;) {
        int c = accept(listener, NULL, NULL);
        if (c < 0) {
            if (errno == EINTR)
                continue;
            die("accept");
        }
        pid_t pid = fork();
        if (pid == 0) {
            close(listener);
            int u = connect_unix(path);
            if (u < 0) {
                static const char refused[] =
                    "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 34\r\nConnection: close\r\n\r\n"
                    "QwO: the network proxy is gone.\r\n";
                write_all(c, refused, sizeof refused - 1);
                _exit(1);
            }
            splice_both(c, u);
            _exit(0);
        }
        close(c);
    }
}

/* HOST as an IPv4 address: numeric, or its line in /etc/hosts. 0 when it is neither. */
static int lookup(const char *host, struct in_addr *out) {
    if (inet_pton(AF_INET, host, out) == 1)
        return 1;
    FILE *f = fopen("/etc/hosts", "r");
    if (!f)
        return 0;
    char line[512];
    int found = 0;
    while (!found && fgets(line, sizeof line, f)) {
        char *hash = strchr(line, '#');
        if (hash)
            *hash = 0;
        char *save = NULL;
        char *addr = strtok_r(line, " \t\r\n", &save);
        struct in_addr a;
        if (!addr || inet_pton(AF_INET, addr, &a) != 1)
            continue;
        for (char *name = strtok_r(NULL, " \t\r\n", &save); name; name = strtok_r(NULL, " \t\r\n", &save))
            if (strcmp(name, host) == 0) {
                *out = a;
                found = 1;
                break;
            }
    }
    fclose(f);
    return found;
}

/* A TCP connection to the target, given up after `ms` milliseconds. -1 if it can't be made. */
static int connect_tcp(const struct sockaddr_in *to, int ms) {
    int s = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);
    if (s < 0)
        return -1;
    if (connect(s, (const struct sockaddr *)to, sizeof *to) < 0) {
        if (errno != EINPROGRESS) {
            close(s);
            return -1;
        }
        struct pollfd p = {s, POLLOUT, 0};
        int err = 0;
        socklen_t len = sizeof err;
        if (poll(&p, 1, ms) != 1 || getsockopt(s, SOL_SOCKET, SO_ERROR, &err, &len) < 0 || err != 0) {
            close(s);
            return -1;
        }
    }
    int flags = fcntl(s, F_GETFL);
    fcntl(s, F_SETFL, flags & ~O_NONBLOCK);
    return s;
}

static int relay_main(int port, const char *host, int host_port) {
    struct sockaddr_in to;
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    to.sin_port = htons((unsigned short)host_port);
    if (!lookup(host, &to.sin_addr)) {
        fprintf(stderr, "netfwd: can't find %s (an IPv4 address, or a name in /etc/hosts)\n", host);
        return 2;
    }
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener < 0)
        die("socket");
    int one = 1;
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in in;
    memset(&in, 0, sizeof in);
    in.sin_family = AF_INET;
    in.sin_port = htons((unsigned short)port);
    in.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(listener, (struct sockaddr *)&in, sizeof in) < 0)
        die("bind");
    if (listen(listener, 64) < 0)
        die("listen");
    signal(SIGCHLD, SIG_IGN);
    int missed = 0;
    for (;;) {
        struct pollfd p = {listener, POLLIN, 0};
        int r = poll(&p, 1, 5000);
        if (r < 0 && errno != EINTR)
            die("poll");
        if (r == 0) {
            /* Quiet for 5 s: is the proxy still there? Three misses in a row and the relay ends. */
            int s = connect_tcp(&to, 2000);
            if (s >= 0) {
                close(s);
                missed = 0;
            } else if (++missed >= 3) {
                fprintf(stderr, "netfwd: the proxy has gone; the relay ends\n");
                return 0;
            }
            continue;
        }
        if (r < 0)
            continue;
        int c = accept(listener, NULL, NULL);
        if (c < 0)
            continue;
        pid_t pid = fork();
        if (pid == 0) {
            close(listener);
            int u = connect_tcp(&to, 10000);
            if (u < 0) {
                static const char refused[] =
                    "HTTP/1.1 502 Bad Gateway\r\nContent-Length: 34\r\nConnection: close\r\n\r\n"
                    "QwO: the network proxy is gone.\r\n";
                write_all(c, refused, sizeof refused - 1);
                _exit(1);
            }
            splice_both(c, u);
            _exit(0);
        }
        close(c);
    }
}

static int stdio_main(const char *path) {
    int u = connect_unix(path);
    if (u < 0) {
        fprintf(stderr, "netfwd: can't reach %s: %s\n", path, strerror(errno));
        return 1;
    }
    signal(SIGPIPE, SIG_IGN);
    splice_four(0, 1, u, u);
    return 0;
}

int main(int argc, char **argv) {
    if (argc == 5 && strcmp(argv[1], "relay") == 0) {
        int port = atoi(argv[2]), host_port = atoi(argv[4]);
        if (port <= 0 || port > 65535 || host_port <= 0 || host_port > 65535) {
            fprintf(stderr, "netfwd: bad port\n");
            return 2;
        }
        return relay_main(port, argv[3], host_port);
    }
    if (argc == 3 && strcmp(argv[1], "stdio") == 0) {
        if (strlen(argv[2]) >= sizeof(((struct sockaddr_un *)0)->sun_path)) {
            fprintf(stderr, "netfwd: bad socket path\n");
            return 2;
        }
        return stdio_main(argv[2]);
    }
    if (argc < 5 || strcmp(argv[3], "--") != 0) {
        fprintf(stderr, "usage: netfwd PORT SOCKET -- PROGRAM [ARGS...]\n"
                        "       netfwd relay PORT HOST HOSTPORT\n"
                        "       netfwd stdio SOCKET\n");
        return 2;
    }
    int port = atoi(argv[1]);
    const char *path = argv[2];
    if (port <= 0 || port > 65535 || strlen(path) >= sizeof(((struct sockaddr_un *)0)->sun_path)) {
        fprintf(stderr, "netfwd: bad port or socket path\n");
        return 2;
    }
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    if (listener < 0)
        die("socket");
    int one = 1;
    setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in in;
    memset(&in, 0, sizeof in);
    in.sin_family = AF_INET;
    in.sin_port = htons((unsigned short)port);
    in.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(listener, (struct sockaddr *)&in, sizeof in) < 0)
        die("bind 127.0.0.1");
    if (listen(listener, 64) < 0)
        die("listen");

    pid_t main_pid = getpid();
    pid_t server = fork();
    if (server < 0)
        die("fork");
    if (server == 0) {
        /* The forwarder: it goes when the program does. */
        prctl(PR_SET_PDEATHSIG, SIGKILL);
        if (getppid() != main_pid)
            _exit(0);
        serve(listener, path);
        _exit(0);
    }
    close(listener);
    execvp(argv[4], argv + 4);
    fprintf(stderr, "netfwd: can't run %s: %s\n", argv[4], strerror(errno));
    return 127;
}
