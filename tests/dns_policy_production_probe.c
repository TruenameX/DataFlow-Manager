/* Test-only macOS dynamic-library interposition; never used in production. */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netdb.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

static int tracefd(void) {
    const char *path = getenv("DFM_DNS_TRACE");
    return path ? open(path, O_WRONLY | O_APPEND | O_NOFOLLOW) : -1;
}
__attribute__((constructor)) static void loaded(void) {
    int saved = errno, trace = tracefd();
    if (trace >= 0) { dprintf(trace, "probe_loaded %d\n", getpid()); close(trace); }
    errno = saved;
}
static int checked_connect(int fd, const struct sockaddr *address, socklen_t len) {
    char ip[INET6_ADDRSTRLEN] = {0}; unsigned port = 0;
    if (address && address->sa_family == AF_INET) {
        const struct sockaddr_in *v4 = (const struct sockaddr_in *)address;
        inet_ntop(AF_INET, &v4->sin_addr, ip, sizeof(ip)); port = ntohs(v4->sin_port);
    } else if (address && address->sa_family == AF_INET6) {
        const struct sockaddr_in6 *v6 = (const struct sockaddr_in6 *)address;
        inet_ntop(AF_INET6, &v6->sin6_addr, ip, sizeof(ip)); port = ntohs(v6->sin6_port);
    }
    int result = connect(fd, address, len), saved = errno;
    int trace = tracefd();
    if (trace >= 0) {
        dprintf(trace, "connect %d %s %u %d %d\n", getpid(), ip[0] ? ip : "other", port,
                result, result < 0 ? saved : 0);
        close(trace);
    }
    errno = saved;
    return result;
}
static int checked_getaddrinfo(const char *host, const char *service, const struct addrinfo *hints, struct addrinfo **out) {
    int saved = errno, trace = tracefd();
    if (trace >= 0) { dprintf(trace, "libpq_resolve %d %s\n", getpid(), host ? host : "(null)"); close(trace); }
    errno = saved;
    return getaddrinfo(host, service, hints, out);
}
#define INTERPOSE(replacement, replacee) \
    __attribute__((used)) static struct { const void *replacement; const void *replacee; } \
    interpose_##replacee __attribute__((section("__DATA,__interpose"))) = \
        { (const void *)(unsigned long)&replacement, (const void *)(unsigned long)&replacee };
INTERPOSE(checked_connect, connect)
INTERPOSE(checked_getaddrinfo, getaddrinfo)
