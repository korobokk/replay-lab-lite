"""Private, per-lab CA, leaf rotation and CRL. Never install trust in the OS."""

import datetime as dt
import ipaddress
from pathlib import Path
import ssl
import json
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

local = Path(__file__).resolve().parents[1] / ".local"
directory = local / "pki"
PEM = ser.Encoding.PEM


def identity(name):
    return x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, name)])


def key_bytes(key):
    return key.private_bytes(PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())


def issue(log_host, rotate=False):
    directory.mkdir(exist_ok=True, parents=True)
    now = dt.datetime.now(dt.timezone.utc)
    ca_file = directory / "ca.crt"
    ca_key = directory / "ca.key"
    if not ca_file.exists():
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        name = identity("Replay Lab classroom root")
        ca = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=5))
            .not_valid_after(now + dt.timedelta(days=730))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), True)
            .add_extension(
                x509.KeyUsage(
                    False, False, False, False, False, True, True, False, False
                ),
                True,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False
            )
            .sign(key, hashes.SHA256())
        )
        with ca_key.open("xb") as f:
            f.write(key_bytes(key))
        ca_file.write_bytes(ca.public_bytes(PEM))
    ca = x509.load_pem_x509_certificate(ca_file.read_bytes())
    key = ser.load_pem_private_key(ca_key.read_bytes(), password=None)
    if ca.public_key() != key.public_key():
        raise ValueError("CA key does not match local root")
    revoked = []
    crlfile = directory / "revoked.crl"
    if crlfile.exists():
        oldlist = x509.load_pem_x509_crl(crlfile.read_bytes())
        if not oldlist.is_signature_valid(ca.public_key()):
            raise ValueError("Bad CRL")
        revoked.extend(oldlist)
    for service, host in [("edge", "localhost"), ("receiver", log_host)]:
        path = directory / (service + ".crt")
        try:
            alt = x509.IPAddress(ipaddress.ip_address(host))
        except ValueError:
            alt = x509.DNSName(host)
        if path.exists():
            old = x509.load_pem_x509_certificate(path.read_bytes())
            if (
                not rotate
                and old.not_valid_after_utc > now + dt.timedelta(days=3)
                and alt
                in old.extensions.get_extension_for_class(
                    x509.SubjectAlternativeName
                ).value
            ):
                continue
            (directory / (service + "-previous.crt")).write_bytes(old.public_bytes(PEM))
            revoked.append(
                x509.RevokedCertificateBuilder()
                .serial_number(old.serial_number)
                .revocation_date(now)
                .build()
            )
        leaf = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        names = [alt]
        if service == "edge":
            names.append(x509.IPAddress(ipaddress.ip_address("127.0.0.1")))
        crt = (
            x509.CertificateBuilder()
            .subject_name(identity(host))
            .issuer_name(ca.subject)
            .public_key(leaf.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1))
            .not_valid_after(now + dt.timedelta(days=90))
            .add_extension(x509.BasicConstraints(False, None), True)
            .add_extension(
                x509.KeyUsage(
                    True, False, True, False, False, False, False, False, False
                ),
                True,
            )
            .add_extension(x509.SubjectAlternativeName(names), False)
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()),
                False,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(leaf.public_key()), False
            )
            .sign(key, hashes.SHA256())
        )
        (directory / (service + ".key")).write_bytes(key_bytes(leaf))
        path.write_bytes(crt.public_bytes(PEM))
    builder = (
        x509.CertificateRevocationListBuilder()
        .issuer_name(ca.subject)
        .last_update(now - dt.timedelta(seconds=5))
        .next_update(now + dt.timedelta(days=40))
    )
    for item in revoked:
        builder = builder.add_revoked_certificate(item)
    crlfile.write_bytes(builder.sign(key, hashes.SHA256()).public_bytes(PEM))
    (directory / "trust.pem").write_bytes(ca_file.read_bytes() + crlfile.read_bytes())


def context():
    ctx = ssl.create_default_context(cafile=str(directory / "trust.pem"))
    ctx.verify_flags |= ssl.VERIFY_CRL_CHECK_LEAF
    return ctx


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--rotate", action="store_true")
    args = parser.parse_args()
    issue(
        json.loads((local.parent / "infrastructure/lab.json").read_text())["log_host"],
        args.rotate,
    )
