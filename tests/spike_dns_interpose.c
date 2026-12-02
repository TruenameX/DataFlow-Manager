/* macOS-only research instrumentation; no production use. */
#include <arpa/inet.h>
#include <netdb.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>

static int probe_fd(void) {
    const char *s = getenv("DFM_SPIKE_TRACE_FD");
    return s ? atoi(s) : -1;
}

static int probe_connect(int fd, const struct sockaddr *address, socklen_t len) {
    char ip[INET6_ADDRSTRLEN] = {0};
    unsigned port = 0;
    if (address->sa_family == AF_INET) {
        const struct sockaddr_in *v4 = (const struct sockaddr_in *)address;
        inet_ntop(AF_INET, &v4->sin_addr, ip, sizeof(ip));
        port = ntohs(v4->sin_port);
    } else if (address->sa_family == AF_INET6) {
        const struct sockaddr_in6 *v6 = (const struct sockaddr_in6 *)address;
        inet_ntop(AF_INET6, &v6->sin6_addr, ip, sizeof(ip));
        port = ntohs(v6->sin6_port);
    }
    if (probe_fd() >= 0 && ip[0]) dprintf(probe_fd(), "connect %s %u\n", ip, port);
    return connect(fd, address, len);
}

static int probe_getaddrinfo(const char *host, const char *service,
                             const struct addrinfo *hints, struct addrinfo **out) {
    if (probe_fd() >= 0) dprintf(probe_fd(), "getaddrinfo %s\n", host ? host : "(null)");
    return getaddrinfo(host, service, hints, out);
}

#define INTERPOSE(replacement, replacee) \
    __attribute__((used)) static struct { const void *replacement; const void *replacee; } \
    interpose_##replacee __attribute__((section("__DATA,__interpose"))) = \
        { (const void *)(unsigned long)&replacement, (const void *)(unsigned long)&replacee };
INTERPOSE(probe_connect, connect)
INTERPOSE(probe_getaddrinfo, getaddrinfo)
