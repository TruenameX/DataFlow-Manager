"""Read-only checks of the labelled Vertica fixture. Never export management config."""
import hashlib
import json
from pathlib import Path
import subprocess

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from vertica_stand import load, attest, docker, PRIVATE
from vertica_live import client

HERE = Path(__file__).parent


def identity(pem):
    cert = x509.load_pem_x509_certificate(pem)
    return (hashlib.sha256(cert.public_bytes(Encoding.DER)).hexdigest(),
            hashlib.sha256(cert.public_key().public_bytes(
                Encoding.DER, PublicFormat.SubjectPublicKeyInfo)).hexdigest())


def main():
    state, _ = load()
    info = attest(state)
    audit = json.loads((HERE / 'vertica-management-security.json').read_text())
    assert info['State']['Running'] and state['run_id'] == audit['run_id']
    assert info['NetworkSettings']['Ports']['5433/tcp'] == [
        {'HostIp': '127.0.0.1', 'HostPort': str(state['port'])}]
    cid = state['container_id']
    old = (PRIVATE / 'old-management-leaf.pem').read_bytes()
    base = '/opt/vertica/config/https_certs/'
    leaf = docker('exec', cid, 'openssl', 'x509', '-in', base+'nma_cert.pem').encode()
    for kind, pem in [('old', old), ('new', leaf)]:
        assert identity(pem) == (audit[kind+'_leaf_sha256'], audit[kind+'_public_key_sha256'])
    assert identity(old)[1] != identity(leaf)[1]
    check = subprocess.run(['docker', 'exec', '-i', cid, 'openssl', 'verify',
                            '-CAfile', base+'rootca.pem'], input=old, capture_output=True)
    assert check.returncode == 2 and b'unable to get local issuer certificate' in check.stderr
    # mTLS inside the container. Only the peer digest and counts leave the fixture.
    code = r'''
import ssl, socket, hashlib, json, pathlib, re
ctx = ssl.create_default_context(cafile='rootca.pem')
ctx.load_cert_chain('dbadmin.pem', 'dbadmin.key')
with socket.create_connection(('127.0.0.1',5554),timeout=5) as raw:
    with ctx.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
        peer = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
        tls.sendall(b'GET / HTTP/1.0\r\nHost: 127.0.0.1\r\n\r\n')
        assert tls.recv(12).startswith(b'HTTP/')
count = hits = matches = 0
private = pathlib.Path('/etc/dfm')
credentials = [(private/'admin-password').read_bytes().strip()]
credentials.extend(json.loads((private/name).read_text())['password'].encode()
                   for name in ('auth.json', 'readonly-auth.json'))
assert all(len(value)>=16 for value in credentials)
for folder in ('/opt/vertica/log','/tmp','/vertica/tmp','/data'):
    for path in pathlib.Path(folder).rglob('*'):
        if path.is_symlink() or not path.is_file() or path.suffix not in ('.log','.tmp','.out','.err'): continue
        count += 1
        with path.open('rb') as f:
            for line in f:
                hits += bool(re.search(b'-----BEGIN [A-Z ]*PRIVATE KEY-----', line))
                matches += any(value in line for value in credentials)
print(json.dumps(dict(peer=peer,logs=count,key_markers=hits,credential_matches=matches)))
'''
    result = json.loads(docker('exec', '-i', '-w', base, cid, 'python3', '-', input=code.encode()))
    assert result['peer'] == audit['new_leaf_sha256'] and not result['key_markers'] and not result['credential_matches']
    with client('readonly') as connection:
        connection.check()
        assert connection.connection.ssl()
    result.update(run_id=state['run_id'], old_chain='REJECTED_UNKNOWN_ISSUER',
                  key_pair_changed=True, management_mtls='PASS', readonly_sql_tls='PASS')
    (HERE / 'vertica-closure.json').write_text(json.dumps(result, indent=2)+'\n')
    print('PASS Vertica management and SQL TLS')


if __name__ == '__main__':
    main()
