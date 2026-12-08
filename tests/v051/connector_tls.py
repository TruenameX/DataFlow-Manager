"""Synthetic TLS with unique CA identity, permitting multi-server trust bundles."""
from datetime import datetime,timedelta,timezone
import ipaddress
from uuid import uuid4
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID,ExtendedKeyUsageOID


def write_tls(directory):
    directory.mkdir(mode=0o700)
    now=datetime.now(timezone.utc);ca_key=ec.generate_private_key(ec.SECP256R1())
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'DFM v05 CA '+uuid4().hex)])
    ski=x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    ca=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=True,path_length=0),critical=True).add_extension(ski,critical=False).sign(ca_key,hashes.SHA256()))
    key=ec.generate_private_key(ec.SECP256R1())
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'127.0.0.1')])).issuer_name(name)
        .public_key(key.public_key()).serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(days=2))
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ski),critical=False)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address('127.0.0.1')),x509.DNSName('storage.test'),x509.DNSName('dfm-synthetic.storage.test')]),critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False).sign(ca_key,hashes.SHA256()))
    ca_path,cert_path,key_path=(directory/n for n in ('ca.pem','server.pem','server.key'))
    for path,data in [(ca_path,ca.public_bytes(serialization.Encoding.PEM)),(cert_path,cert.public_bytes(serialization.Encoding.PEM)),
        (key_path,key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))]:
        path.write_bytes(data);path.chmod(0o600)
    return ca_path,cert_path,key_path
