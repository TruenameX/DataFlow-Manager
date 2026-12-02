"""Standalone SPIKE-003 experiment; creates and retains a disposable local cluster.

Run explicitly only after the preceding experiment's resource check. Never uses
the project database, existing PostgreSQL configuration, or production secrets.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import struct
import subprocess
import uuid

import psycopg
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


_REGISTRY_FIELDS = frozenset({
    'directory', 'server_version', 'endpoint', 'database', 'role', 'status',
    'secret_source', 'certificates', 'processes', 'data_directory',
    'synthetic_secret_paths', 'synthetic_service_file', 'logs', 'databases',
    'other_attempt_directory',
})


def _save_registry(manifest: Path, records: dict) -> None:
    """Update this runner's fields without overwriting other runners' evidence.

    Runners must still execute sequentially: this is not a cross-process lock.
    """
    current = json.loads(manifest.read_text()) if manifest.exists() else {}
    if not isinstance(current, dict):
        raise ValueError('invalid resource registry')
    for key in _REGISTRY_FIELDS:
        if key in records:
            current[key] = records[key]
    manifest.write_text(json.dumps(current, indent=2) + '\n')


def certificate(subject, key, issuer, issuer_key, *, ca, san=(), expired=False):
    now = dt.datetime.now(dt.timezone.utc)
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer)
        .public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=3))
        .not_valid_after(now - dt.timedelta(days=2) if expired else now + dt.timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True))
    if san:
        builder = builder.add_extension(x509.SubjectAlternativeName(list(san)), critical=False)
    return builder.sign(issuer_key, hashes.SHA256())


def main():
    retry = os.environ.get('SPIKE003_RETRY')
    root = Path('tests') / (retry if retry else 'spike003_' + uuid.uuid4().hex)
    if retry:
        if retry != 'spike003_86d346a49a7e493a8e200143e77f401d' or not root.is_dir():
            raise RuntimeError('invalid retry target')
    else:
        root.mkdir(mode=0o700)
    root = root.resolve()
    data = root / 'data'
    log = root / 'postgres.log'
    manifest = root / 'resources.json'
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('PG')}
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    records = {'directory': str(root), 'server_version': '14.17', 'endpoint': f'127.0.0.1:{port}',
               'database': 'postgres', 'role': 'spike003', 'status': 'initializing',
               'secret_source': 'synthetic password file in cluster directory', 'certificates': [],
               'processes': []}
    if retry:
        old = json.loads(manifest.read_text())
        records['processes'] = old.get('processes', [])
        records['certificates'] = old.get('certificates', [])
        for key in ('data_directory', 'synthetic_secret_paths', 'synthetic_service_file', 'logs', 'databases', 'other_attempt_directory'):
            if key in old:
                records[key] = old[key]
    def save():
        _save_registry(manifest, records)
    def run(*args):
        result = subprocess.run(args, env=env, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=60)
        if result.returncode:
            raise RuntimeError(f'{Path(args[0]).name} failed: exit {result.returncode}')
    save()
    password_file = root / 'synthetic_password'
    if retry:
        password = password_file.read_text().strip()
    else:
        password = secrets.token_urlsafe(30)
        password_file.write_text(password + '\n')
        password_file.chmod(0o600)
        run('/usr/local/bin/initdb', '-D', str(data), '-U', 'spike003',
            '--auth-local=trust', '--auth-host=scram-sha-256', '--pwfile', str(password_file))
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'SPIKE003 synthetic CA')])
    server_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'spike003.invalid')])
    ca_cert = certificate(ca_name, ca_key, ca_name, ca_key, ca=True)
    san = (x509.DNSName('spike003.invalid'), x509.IPAddress(ipaddress.ip_address('127.0.0.1')))
    server_cert = certificate(server_name, server_key, ca_name, ca_key, ca=False, san=san)
    expired_cert = certificate(server_name, server_key, ca_name, ca_key, ca=False, san=san, expired=True)
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    wrong_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'SPIKE003 other CA')])
    wrong_ca = certificate(wrong_name, wrong_key, wrong_name, wrong_key, ca=True)
    paths = {}
    for name, cert in (('ca.pem', ca_cert), ('server.pem', server_cert),
                       ('expired.pem', expired_cert), ('wrong_ca.pem', wrong_ca)):
        paths[name] = root / name
        paths[name].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path = root / 'server.key'
    key_path.write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    key_path.chmod(0o600)
    records['certificates'] = [str(p) for p in paths.values()] + [str(key_path)]
    (data / 'pg_hba.conf').write_text('local all all trust\nhostssl all all 127.0.0.1/32 scram-sha-256\nhostnossl all all 127.0.0.1/32 reject\n')
    with (data / 'postgresql.conf').open('a') as config:
        config.write(f"\nlisten_addresses='127.0.0.1'\nport={port}\nunix_socket_directories=''\n"
                     f"ssl=on\nssl_cert_file='{paths['server.pem']}'\nssl_key_file='{key_path}'\n"
                     "log_statement='all'\nlog_connections=on\nlog_error_verbosity=verbose\n")
    started = False
    def start():
        nonlocal started
        run('/usr/local/bin/pg_ctl', '-D', str(data), '-l', str(log), '-w', 'start')
        started = True
        pid = int((data / 'postmaster.pid').read_text().splitlines()[0])
        records['processes'].append({'pid': pid, 'state': 'running'})
        records['status'] = 'running'
        save()
    def stop():
        nonlocal started
        run('/usr/local/bin/pg_ctl', '-D', str(data), '-w', 'stop', '-m', 'fast')
        started = False
        records['processes'][-1]['state'] = 'stopped'
        records['status'] = 'stopped; resources retained'
        save()
    def connect(host='spike003.invalid', ca='ca.pem', supplied=password, sslmode='verify-full', auth='scram-sha-256'):
        kwargs = {} if auth is None else {'require_auth': auth}
        return psycopg.connect(host=host, hostaddr='127.0.0.1', port=port,
            dbname='postgres', user='spike003', password=supplied, sslmode=sslmode,
            sslrootcert=str(paths[ca]), gssencmode='disable',
            connect_timeout=3, autocommit=True, **kwargs)
    def trial(label, expected, *, server_code=None, **kwargs):
        before = log.stat().st_size
        ok = False
        error_seen = False
        try:
            with connect(**kwargs) as conn:
                ok = conn.pgconn.ssl_in_use
        except psycopg.OperationalError:
            error_seen = True
        if ok != expected:
            raise AssertionError(label)
        import time
        time.sleep(0.05)
        with log.open('rb') as stream:
            stream.seek(before)
            evidence = stream.read().decode(errors='replace')
        assert evidence.count('connection received:') == 1, f'{label}: unexpected server connection count'
        if expected:
            assert 'connection authenticated:' in evidence and 'method=scram-sha-256' in evidence
            assert 'connection authorized:' in evidence and 'SSL enabled' in evidence
        else:
            assert error_seen and 'connection authorized:' not in evidence
            if server_code:
                assert re.search(r'\b(?:FATAL|ERROR|LOG):\s+' + re.escape(server_code) + r':', evidence), f'{label}: server code not observed'
        qualified = expected or bool(server_code)
        print(f'{label}: {"PASS" if qualified else "REJECTED (cause unverified)"}', flush=True)
    def structural_tls_control(label, hostname, ca, expected_code):
        context = ssl.create_default_context(cafile=str(paths[ca]))
        with socket.create_connection(('127.0.0.1', port), timeout=3) as raw:
            raw.sendall(struct.pack('!II', 8, 80877103))
            assert raw.recv(1) == b'S'
            try:
                with context.wrap_socket(raw, server_hostname=hostname):
                    raise AssertionError(f'{label}: certificate unexpectedly accepted')
            except ssl.SSLCertVerificationError as error:
                assert error.verify_code == expected_code, f'{label}: unexpected verification code'
        print(f'{label}: OpenSSL verification code {expected_code}')
    def ambient_controls():
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            listener.settimeout(0.2)
            alternate_port = listener.getsockname()[1]
            os.environ['PGHOSTADDR'] = '127.0.0.2'
            os.environ['PGPORT'] = str(alternate_port)
            os.environ['PGPASSFILE'] = str(root / 'absent-passfile')
            try:
                trial('explicit destination overrides PGHOSTADDR/PGPORT', True)
                try:
                    peer, _ = listener.accept()
                    peer.close()
                    raise AssertionError('ambient destination contacted')
                except TimeoutError:
                    pass
            finally:
                for key in ('PGHOSTADDR', 'PGPORT', 'PGPASSFILE'):
                    del os.environ[key]
            service_file = root / 'synthetic_service.conf'
            service_file.write_text(f'[spike003]\nhostaddr=127.0.0.1\nport={alternate_port}\n')
            os.environ['PGSERVICEFILE'] = str(service_file)
            os.environ['PGSERVICE'] = 'spike003'
            try:
                trial('explicit destination overrides service', True)
                try:
                    peer, _ = listener.accept()
                    peer.close()
                    raise AssertionError('service destination contacted')
                except TimeoutError:
                    pass
            finally:
                del os.environ['PGSERVICE']
                del os.environ['PGSERVICEFILE']
            pass_file = root / 'synthetic_pgpass'
            pass_file.write_text(f'*:{port}:postgres:spike003:{password}\n')
            pass_file.chmod(0o600)
            records['synthetic_secret_paths'] = list(dict.fromkeys(records.get('synthetic_secret_paths', []) + [str(pass_file)]))
            records['synthetic_service_file'] = str(service_file)
            save()
            os.environ['PGPASSFILE'] = str(pass_file)
            try:
                trial('explicit wrong password does not use passfile', False, server_code='28P01', supplied='synthetic-wrong-password')
                trial('correct password with passfile', True)
            finally:
                del os.environ['PGPASSFILE']
            uri = f'postgresql://spike003@127.0.0.1:{alternate_port}/postgres'
            before_uri = log.stat().st_size
            rejected_uri = False
            try:
                with psycopg.connect(host='spike003.invalid', hostaddr='127.0.0.1', port=port,
                    dbname=uri, user='spike003', password=password, sslmode='verify-full',
                    sslrootcert=str(paths['ca.pem']), gssencmode='disable',
                    require_auth='scram-sha-256', connect_timeout=2, autocommit=True):
                    raise AssertionError('URI accepted as literal database')
            except psycopg.OperationalError:
                rejected_uri = True
            assert rejected_uri
            import time
            time.sleep(0.05)
            with log.open('rb') as stream:
                stream.seek(before_uri)
                evidence = stream.read().decode(errors='replace')
            assert re.search(r'\bFATAL:\s+3D000:', evidence), 'expected server SQLSTATE 3D000'
            try:
                peer, _ = listener.accept()
                peer.close()
                raise AssertionError('URI destination contacted')
            except TimeoutError:
                pass
            print('conninfo dbname attempted alternate destination: False')
    def auth_policy_controls():
        hba = data / 'pg_hba.conf'
        original_hba = hba.read_text()
        try:
            hba.write_text('local all all trust\nhostssl all all 127.0.0.1/32 trust\nhostnossl all all 127.0.0.1/32 reject\n')
            run('/usr/local/bin/pg_ctl', '-D', str(data), 'reload')
            import time
            time.sleep(0.2)
            for label, auth, expected in (
                ('trust with require_auth=none', 'none', True),
                ('trust with unconstrained auth', None, True),
                ('trust with require_auth=scram', 'scram-sha-256', False),
            ):
                before = log.stat().st_size
                ok = False
                try:
                    with connect(auth=auth) as conn:
                        ok = conn.pgconn.ssl_in_use
                except psycopg.OperationalError:
                    pass
                time.sleep(0.05)
                with log.open('rb') as stream:
                    stream.seek(before)
                    evidence = stream.read().decode(errors='replace')
                assert evidence.count('connection received:') == 1
                assert ok == expected
                if expected:
                    assert 'connection authorized:' in evidence and 'SSL enabled' in evidence
                print(f'{label}: expected acceptance={expected}, observed={ok}')
        finally:
            hba.write_text(original_hba)
            run('/usr/local/bin/pg_ctl', '-D', str(data), 'reload')
            time.sleep(0.2)
        try:
            hba.write_text('local all all trust\nhostssl all all 127.0.0.1/32 scram-sha-256\nhostssl all all 127.0.0.1/32 trust\nhostnossl all all 127.0.0.1/32 reject\n')
            run('/usr/local/bin/pg_ctl', '-D', str(data), 'reload')
            time.sleep(0.2)
            trial('SCRAM failure does not fall through to trust', False,
                  server_code='28P01', supplied='synthetic-wrong-password')
            trial('SCRAM failure with unconstrained auth does not fall through to trust',
                  False, server_code='28P01', supplied='synthetic-wrong-password', auth=None)
            trial('SCRAM first rule positive control', True)
        finally:
            hba.write_text(original_hba)
            run('/usr/local/bin/pg_ctl', '-D', str(data), 'reload')
            time.sleep(0.2)
    def connector_rejection(host='spike003.invalid', ca='ca.pem', supplied=password):
        from dataflow_manager.security.check_errors import CheckCategory, TargetFailure
        from dataflow_manager.security.network_policy import PinnedDestination
        from dataflow_manager.security.source_connector import connect_checked
        before = log.stat().st_size
        try:
            connect_checked(PinnedDestination(host, '127.0.0.1', port), database='postgres',
                            username='spike003', password=supplied, ca_file=str(paths[ca]))
            raise AssertionError('connector accepted a rejected target')
        except TargetFailure as error:
            # libpq on the checked stack does not expose a reliable cause.
            assert error.category is CheckCategory.UNKNOWN_ERROR
        import time
        time.sleep(0.05)
        with log.open('rb') as stream:
            stream.seek(before)
            segment = stream.read().decode(errors='replace')
        assert segment.count('connection received:') == 1
        assert 'connection authorized:' not in segment
        assert 'statement:' not in segment
        print('production connector negative control: rejected, category unknown', flush=True)
    try:
        start()
        trial('valid hostname + hostaddr + SCRAM', True)
        # Exercise the actual TASK-011 connector, not just the SPIKE client.
        from dataflow_manager.security.network_policy import PinnedDestination
        from dataflow_manager.security.source_connector import connect_checked
        before_connector = log.stat().st_size
        connect_checked(PinnedDestination('spike003.invalid', '127.0.0.1', port),
                        database='postgres', username='spike003', password=password,
                        ca_file=str(paths['ca.pem']))
        import time
        time.sleep(0.05)
        with log.open('rb') as stream:
            stream.seek(before_connector)
            connector_log = stream.read().decode(errors='replace')
        assert connector_log.count('connection received:') == 1
        assert 'method=scram-sha-256' in connector_log and 'SSL enabled' in connector_log
        assert 'statement:' not in connector_log
        print('production connector TLS/SCRAM no SQL: PASS')
        auth_policy_controls()
        trial('SCRAM after restoring HBA', True)
        ambient_controls()
        with connect() as connection:
            before_cancel = log.read_text(errors='replace').count('connection received:')
            connection.cancel()
            import time
            time.sleep(0.2)
            after_cancel = log.read_text(errors='replace').count('connection received:')
            assert after_cancel - before_cancel == 1
            print('cancel extra server connections observed: 1')
        trial('IP SAN', True, host='127.0.0.1')
        trial('invalid name', False, host='wrong.invalid')
        connector_rejection(host='wrong.invalid')
        structural_tls_control('invalid name', 'wrong.invalid', 'ca.pem', 62)
        trial('positive control after invalid name', True)
        trial('invalid CA', False, server_code='08P01', ca='wrong_ca.pem')
        connector_rejection(ca='wrong_ca.pem')
        structural_tls_control('invalid CA', 'spike003.invalid', 'wrong_ca.pem', 20)
        trial('positive control after invalid CA', True)
        trial('wrong password', False, server_code='28P01', supplied='synthetic-wrong-password')
        connector_rejection(supplied='synthetic-wrong-password')
        trial('positive control after wrong password', True)
        trial('no unauthenticated fallback', False, auth='none')
        trial('no plaintext', False, server_code='28000', sslmode='disable')
        stop()
        paths['server.pem'].write_bytes(expired_cert.public_bytes(serialization.Encoding.PEM))
        start()
        trial('expired server certificate', False, server_code='08P01')
        connector_rejection()
        structural_tls_control('expired server certificate', 'spike003.invalid', 'ca.pem', 10)
        stop()
        paths['server.pem'].write_bytes(server_cert.public_bytes(serialization.Encoding.PEM))
        with (data / 'postgresql.conf').open('a') as config:
            config.write('\nssl=off\n')
        start()
        trial('verify-full against server without TLS', False)
        connector_rejection()
        stop()
        with (data / 'postgresql.conf').open('a') as config:
            config.write('\nssl=on\n')
        start()
        trial('positive control after server without TLS', True)
        stop()
        body = log.read_text(errors='replace')
        assert 'statement:' not in body
        assert '28P01' in body
        print('server logged SQL: False')
        print('server recorded auth rejection (28P01): True')
        records['status'] = 'stopped; resources retained'
        save()
        print('registry:', manifest)
    finally:
        if started:
            stop()


if __name__ == '__main__':
    main()
