/*
 * I146 evidence probe (issue #146, review-2026-12-08): simulate a host
 * WITHOUT IPv6 at the libc boundary for a whole process tree.
 *
 * Why this exists (disclosed — the RED is a PROBE, not a kernel change):
 * this runner's kernel offers no honest way to disable IPv6 for the app
 * under test. Measured attempts (full output in docs/evidence/I146/red.log):
 *   - `unshare -n` and even `sudo unshare -n` -> EPERM (seccomp blocks
 *     CLONE_NEWNET; no CAP_SYS_ADMIN in this container)
 *   - `sudo sysctl -w net.ipv6.conf.all.disable_ipv6=1` -> "permission
 *     denied on key" (/proc/sys is mounted read-only here)
 *   - `sudo mount -o remount,rw /proc/sys` -> "permission denied" (same
 *     missing capability)
 *   - docker: client present but no daemon and no dockerd binary
 * Issue #146 sanctions exactly this fallback: "reproduce the failure mode
 * another way — e.g. assert the listen on a ::-only bind fails where IPv6
 * is absent by probing the helper's code path with a mocked/probed socket
 * family, DISCLOSED in the evidence".
 *
 * What it does — the two things a net.ipv6.conf.all.disable_ipv6=1 host
 * does differently, applied to EVERY process that inherits LD_PRELOAD
 * (the playwright runner, the vite preview webServer, chromium, webkit):
 *   1. socket(AF_INET6, ...) fails with errno EAFNOSUPPORT — the real
 *      errno a v6-less kernel returns for an IPv6 socket, which is what
 *      turns `server.listen(PORT, '::')` into the review's exact error
 *      "Error: listen EAFNOSUPPORT: address family not supported :::PORT".
 *   2. getaddrinfo behaves like that host's libc: an AF_UNSPEC lookup
 *      returns IPv4 addresses only (an AF_INET6-only lookup is refused
 *      with EAI_ADDRFAMILY), so `localhost` resolves to 127.0.0.1 —
 *      matching the AI_ADDRCONFIG behaviour of a v6-less stack.
 *
 * It is inert unless LD_PRELOAD names it. The compiled .so is a build
 * artifact and is not committed; this source is.
 *
 * Compile (from the postclip root, recorded in docs/evidence/I146/red.log):
 *   gcc -Wall -shared -fPIC -O2 -o /tmp/i146_no_ipv6_probe.so scripts/i146_no_ipv6_probe.c
 *
 * Use:
 *   LD_PRELOAD=/tmp/i146_no_ipv6_probe.so npx playwright test e2e/r2_2_embedded.spec.ts
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <netdb.h>
#include <string.h>
#include <sys/socket.h>

typedef int (*socket_fn)(int, int, int);
typedef int (*gai_fn)(const char *, const char *, const struct addrinfo *,
                      struct addrinfo **);

/* socket(): deny AF_INET6 exactly like a v6-less kernel. The lazy dlsym is
 * idempotent, so the benign race when several threads first-call at once is
 * safe. */
int socket(int domain, int type, int protocol) {
  static socket_fn real_socket;
  if (!real_socket)
    real_socket = (socket_fn)dlsym(RTLD_NEXT, "socket");
  if (domain == AF_INET6) {
    errno = EAFNOSUPPORT;
    return -1;
  }
  return real_socket(domain, type, protocol);
}

/* getaddrinfo(): a v6-less host's libc answers IPv4 only. Forcing the family
 * (instead of filtering the result chain) keeps allocation/free in glibc's
 * own hands — no leaks, no rewriting of its internal list. */
int getaddrinfo(const char *node, const char *service,
                const struct addrinfo *hints, struct addrinfo **res) {
  static gai_fn real_gai;
  if (!real_gai)
    real_gai = (gai_fn)dlsym(RTLD_NEXT, "getaddrinfo");
  if (hints && hints->ai_family == AF_INET6)
    return EAI_ADDRFAMILY; /* no IPv6 answers exist on this (probed) host */
  struct addrinfo v4hints;
  if (hints) {
    v4hints = *hints;
    if (v4hints.ai_family == AF_UNSPEC)
      v4hints.ai_family = AF_INET;
  } else {
    memset(&v4hints, 0, sizeof v4hints);
    v4hints.ai_family = AF_INET;
  }
  return real_gai(node, service, &v4hints, res);
}
