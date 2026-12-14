"""Create new isolated, loopback-only disposable v054 test resources."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from uuid import uuid4

from cryptography import x509
from cryptography.hazmat.primitives import serialization as ser, hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, rsa

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / ".secrets" / "remote-v054"
SIDE = "python@sha256:bc21b0346f531d55bcf3759f1f03df668fa0f0ba6bb1f5fa50f395f9dd680ea7"
IMAGES = {
    "hdfs":"apache/hadoop@sha256:69ffa97339aff768c4e6120c3fb27aa04c121402b1c8158408a5fb5be586a30e",
    "sftp":"atmoz/sftp@sha256:a4d5c4c5d7e43148f42ff049af68258f6b0a9dadacccd279bc6ef66de5ab680d",
}


def docker(*args):
    p = subprocess.run(["docker", *args], capture_output=True)
    if p.returncode:
        raise RuntimeError("docker operation failed: " + args[0])
    return p.stdout.decode().strip()


def create(storage):
    os.umask(0o077)
    uid = uuid4().hex[:12]
    fixture = BASE / uid
    fixture.mkdir(parents=True)
    password = secrets.token_urlsafe(32)
    config = dict(host="127.0.0.1",root="/data")
    auth = dict(username="files",password=password)
    info = dict(storage=storage,config=config,auth=auth,id=uid)
    if storage == "hdfs":
        key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,"v054-hdfs")])
        start = datetime.now(timezone.utc) - timedelta(minutes=10)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(start).not_valid_after(start + timedelta(days=30))
                .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),False)
                .sign(key,hashes.SHA256()))
        (fixture/"cert.pem").write_bytes(cert.public_bytes(ser.Encoding.PEM))
        (fixture/"server.key").write_bytes(key.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.PKCS8,ser.NoEncryption()))
        (fixture/"password").write_text(password)
        info["ca_file"] = str(fixture/"cert.pem")
        target = "9843"
        entry = "/bin/bash"
        command = ["/fixture/start.sh"]
        for file in ("start.sh","gateway.py"):
            shutil.copyfile(HERE/"remote"/file,fixture/file)
        (fixture/"start.sh").chmod(0o644)
        fixture.chmod(0o755)
    else:
        key = ed25519.Ed25519PrivateKey.generate()
        pub = key.public_key().public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH)
        passphrase = secrets.token_urlsafe(26)
        info["key_auth"] = dict(username="files",passphrase=passphrase,private_key=key.private_bytes(
            ser.Encoding.PEM,ser.PrivateFormat.OpenSSH,ser.BestAvailableEncryption(passphrase.encode())).decode())
        (fixture/"authorized_keys").write_bytes(pub+b"\n")
        (fixture/"account").write_text("files:"+password+"\n")
        hostkey = ed25519.Ed25519PrivateKey.generate()
        (fixture/"host").write_bytes(hostkey.private_bytes(ser.Encoding.PEM,ser.PrivateFormat.OpenSSH,ser.NoEncryption()))
        blob = hostkey.public_key().public_bytes(ser.Encoding.OpenSSH,ser.PublicFormat.OpenSSH).split()[1]
        config["host_key"] = "SHA256:" + base64.b64encode(hashlib.sha256(base64.b64decode(blob)).digest()).decode().rstrip("=")
        target = "22"
        entry = "/bin/sh"
        command = ["-ec", """
id files >/dev/null 2>&1 || adduser -D files
chpasswd </fixture/account
mkdir -p /home/files/.ssh /home/files/data
chown root:root /home/files
chmod 755 /home/files
cp /fixture/authorized_keys /home/files/.ssh/
chown -R files /home/files/data /home/files/.ssh
cp /fixture/host /etc/ssh/ssh_host_ed25519_key
chmod 600 /etc/ssh/ssh_host_ed25519_key
exec /usr/sbin/sshd -D -e -o DisableForwarding=yes -o 'ForceCommand=internal-sftp -P symlink,hardlink' -o ChrootDirectory=%h -o 'AllowUsers=files'
"""]
    container = docker("run","-d","--label","dfm.v054="+uid,"--name","dfm-v054-"+storage+"-"+uid,
                       "--memory","1500m" if storage=="hdfs" else "128m", "--cpus","2",
                       "-v",f"{fixture}:/fixture:ro", "-p",f"127.0.0.1::{target}",
                       "--entrypoint",entry,IMAGES[storage],*command)
    if storage=="hdfs":
        info["gateway"] = docker("run","-d","--name","dfm-v054-gateway-"+uid,"--read-only",
            "--cap-drop","ALL","--network","container:"+container,"--label","dfm.v054="+uid,
            "--memory","128m","-v",f"{fixture}:/fixture:ro",SIDE,"python","-B","/fixture/gateway.py")
    info["container"] = container
    config["port"] = int(docker("port",container,target).rsplit(":",1)[1])
    (BASE/(uid+".json")).write_text(json.dumps(info))
    print(storage,uid,config["port"])


if __name__ == "__main__":
    for backend in sys.argv[1:]:
        create(backend)
