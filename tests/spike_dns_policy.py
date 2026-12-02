"""Controlled DNS/pinning research, not a production network policy.

Run: .venv/bin/python -B tests/spike_dns_policy.py
Only local UDP/TCP fixture sockets are used. It deliberately does not prove
that the production connector enforces these rules or inspect kernel packets.
"""
import ipaddress
import socket
import struct
import threading

from dataflow_manager.api.schemas import _host
from spike_dns_interpose import trace_connect


def canon(value):
    ip = ipaddress.ip_address(value)
    return ip.ipv4_mapped if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped else ip


def allow_all_answer(addresses, allowed):
    parsed = [canon(value) for value in addresses]
    if not parsed or any(not any(ip in network for network in allowed) for ip in parsed):
        return None
    return str(parsed[0])


def query(port, kind):
    request = struct.pack('!HHHHHH', 0x4242, 0x100, 1, 0, 0, 0) + b'\x05check\x04test\x00' + struct.pack('!HH', kind, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(2)
        client.sendto(request, ('127.0.0.1', port))
        packet, _ = client.recvfrom(2048)
    assert packet[:2] == b'\x42\x42' and len(packet) >= 12
    return str(ipaddress.ip_address(packet[-(4 if kind == 1 else 16):]))


def run():
    allowed = [ipaddress.ip_network('127.0.0.1/32')]
    assert _host('EXAMPLE.test') == 'example.test'
    assert _host('::ffff:7f00:1') == _host('::ffff:127.0.0.1')
    for invalid in ('example.test.', 'é.test', '[::1]', 'fe80::1%lo0'):
        try:
            _host(invalid)
        except ValueError:
            continue
        raise AssertionError('invalid host accepted')
    assert canon('::ffff:127.0.0.1') == ipaddress.ip_address('127.0.0.1')
    assert allow_all_answer(['127.0.0.1', '::1'], allowed) is None
    assert allow_all_answer(['127.0.0.2'], allowed) is None
    assert allow_all_answer(['::ffff:127.0.0.1'], allowed) == '127.0.0.1'
    assert allow_all_answer(['::1'], [ipaddress.ip_network('::1/128')]) == '::1'
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(('127.0.0.1', 0)); udp.settimeout(2)
    dns_port = udp.getsockname()[1]
    requests = []

    def dns_server():
        for n in range(3):
            data, peer = udp.recvfrom(2048)
            qtype = struct.unpack('!H', data[-4:-2])[0]
            requests.append(qtype)
            answer = socket.inet_pton(socket.AF_INET if qtype == 1 else socket.AF_INET6,
                                      '127.0.0.1' if qtype == 1 else ('::ffff:127.0.0.1' if n == 0 else '::1'))
            response = data[:2] + struct.pack('!HHHHH', 0x8180, 1, 1, 0, 0) + data[12:] + b'\xc0\x0c' + struct.pack('!HHIH', qtype, 1, 1, len(answer)) + answer
            udp.sendto(response, peer)

    worker = threading.Thread(target=dns_server)
    worker.start()
    first = query(dns_port, 28)
    changed = query(dns_port, 28)
    ipv4 = query(dns_port, 1)
    worker.join(3); udp.close()
    assert not worker.is_alive() and (first, changed, ipv4) == ('::ffff:7f00:1', '::1', '127.0.0.1')
    mixed = allow_all_answer([ipv4, changed], allowed)
    assert mixed is None
    assert allow_all_answer([changed], allowed) is None
    pinned = allow_all_answer([first], allowed)
    assert pinned == '127.0.0.1'

    positive = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    positive.bind(('127.0.0.1', 0)); positive.listen(); positive.settimeout(2)
    target_port = positive.getsockname()[1]
    negative = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    negative.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    negative.bind(('::1', target_port)); negative.listen(); negative.settimeout(0.4)
    received = []

    mixed_events = trace_connect(mixed, target_port)
    assert mixed_events == [], mixed_events

    def accept_target():
        connection, _ = positive.accept()
        received.append('allowed')
        connection.close()

    target = threading.Thread(target=accept_target)
    target.start()
    rebinding_events = trace_connect(pinned, target_port)
    assert rebinding_events == ['getaddrinfo 127.0.0.1', f'connect 127.0.0.1 {target_port}'], rebinding_events
    target.join(3)
    try:
        for denied in (negative,):
            try:
                unexpected, _ = denied.accept()
                unexpected.close()
                raise AssertionError('connection to denied address')
            except socket.timeout:
                pass
    finally:
        positive.close(); negative.close()
    assert not target.is_alive() and received == ['allowed']
    print('controlled_dns=AAAA:::ffff:127.0.0.1->::1,A:127.0.0.1 mixed=deny rebinding=pinned')
    print('allowed_listener_accepts=1 denied_rebound_v6_accepts=0 dns_queries=', requests)
    print('mixed_stage_events=', mixed_events)
    print('rebinding_stage_events=', rebinding_events)
    print('limitations: no IPv4 rebound listener, research resolver, synthetic TCP, no kernel packet capture or production policy')


if __name__ == '__main__':
    run()
