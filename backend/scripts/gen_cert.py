"""Sinh CA nội bộ + chứng chỉ HTTPS cho localhost và IP LAN (điện thoại cần HTTPS để mở camera).

    python scripts/gen_cert.py                 # tạo CA (nếu chưa có) + ký lại chứng chỉ server
    python scripts/gen_cert.py --if-needed     # chỉ ký lại khi IP LAN đổi / sắp hết hạn / còn chứng chỉ tự ký cũ
    python scripts/gen_cert.py --ip 10.0.0.5   # thêm IP vào SAN (lặp được)
    python scripts/gen_cert.py --new-ca        # tạo CA mới (phải cài lại profile trên điện thoại)

Tệp trong certs/ (bị gitignore, KHÔNG chia sẻ ca-key.pem):
    ca.pem, ca-key.pem   CA gốc "Proctoring Local CA" — tạo một lần, giữ nguyên khi IP đổi
    ca.cer               CA dạng DER để cài lên điện thoại (tải ở https://<IP>:8443/api/system/ca.cer)
    cert.pem, key.pem    chứng chỉ server (kèm chuỗi CA) do CA ký, uvicorn dùng

CA bị giới hạn (Name Constraints) chỉ ký được cho localhost và dải IP nội bộ, nên kể cả khi lộ
khoá CA cũng không giả mạo được website công khai trên thiết bị đã tin cậy nó.
"""
from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import sys
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CA_DAYS = 3650
LEAF_DAYS = 397          # iOS/macOS từ chối chứng chỉ server có hạn quá dài
RENEW_BEFORE_DAYS = 30
PRIVATE_NETS = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"]


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _write_key(path: Path, key: rsa.RSAPrivateKey) -> None:
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                       serialization.NoEncryption()))


def _load(path: Path) -> x509.Certificate:
    return x509.load_pem_x509_certificate(path.read_bytes())


def ensure_ca(out: Path, new: bool = False) -> tuple[x509.Certificate, rsa.RSAPrivateKey, bool]:
    """Trả về (CA, khoá CA, đã_tạo_mới)."""
    ca_p, key_p = out / "ca.pem", out / "ca-key.pem"
    if ca_p.exists() and key_p.exists() and not new:
        key = serialization.load_pem_private_key(key_p.read_bytes(), password=None)
        return _load(ca_p), key, False
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Proctoring Local CA"),
                      x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Multicam Proctoring (dev)")])
    now = _now()
    ca = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                     crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.NameConstraints(
            permitted_subtrees=[x509.DNSName("localhost")] + [x509.IPAddress(ipaddress.ip_network(n))
                                                             for n in PRIVATE_NETS],
            excluded_subtrees=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write_key(key_p, key)
    ca_p.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    (out / "ca.cer").write_bytes(ca.public_bytes(serialization.Encoding.DER))
    return ca, key, True


def wanted_ips(extra: list[str] | tuple[str, ...] = ()) -> set[str]:
    from app.utils import lan_ip
    return {"127.0.0.1", lan_ip(), *extra}


def renew_reason(out: Path, ips: set[str]) -> str | None:
    """Lý do cần ký lại chứng chỉ server, None nếu chứng chỉ hiện tại vẫn dùng được."""
    cert_p, ca_p = out / "cert.pem", out / "ca.pem"
    if not (cert_p.exists() and (out / "key.pem").exists() and ca_p.exists()):
        return "chưa có chứng chỉ/CA"
    cert, ca = _load(cert_p), _load(ca_p)
    try:
        cert.verify_directly_issued_by(ca)  # kiểm tra cả chữ ký, không chỉ tên bên phát hành
    except (ValueError, TypeError, InvalidSignature):
        return "chứng chỉ cũ tự ký hoặc không do CA nội bộ hiện tại ký"
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return "chứng chỉ không có SAN"
    have = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
    if missing := ips - have:
        return f"IP mới chưa có trong chứng chỉ: {', '.join(sorted(missing))}"
    if cert.not_valid_after_utc - _now() < dt.timedelta(days=RENEW_BEFORE_DAYS):
        return "chứng chỉ sắp hết hạn"
    return None


def issue_leaf(out: Path, ca: x509.Certificate, ca_key: rsa.RSAPrivateKey, ips: set[str]) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = _now()
    san = [x509.DNSName("localhost")] + [x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(ips)]
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Proctoring Local")]))
        .issuer_name(ca.subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=LEAF_DAYS))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=True,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                     crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    _write_key(out / "key.pem", key)
    # Gửi kèm CA trong chuỗi để client dựng được đường tin cậy
    (out / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM)
                                   + ca.public_bytes(serialization.Encoding.PEM))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", action="append", default=[], help="IP bổ sung vào SAN (có thể lặp)")
    ap.add_argument("--out", default=str(ROOT / "certs"))
    ap.add_argument("--if-needed", action="store_true", help="chỉ ký lại khi cần (run.py dùng)")
    ap.add_argument("--new-ca", action="store_true", help="tạo CA mới (thiết bị phải cài lại)")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ips = wanted_ips(args.ip)

    reason = renew_reason(out, ips)
    if args.if_needed and reason is None and not args.new_ca:
        return
    ca, ca_key, created = ensure_ca(out, new=args.new_ca)
    if created:
        print(f"Đã tạo CA nội bộ {out / 'ca.pem'} — cài {out / 'ca.cer'} lên điện thoại (xem HUONG_DAN.md)")
    issue_leaf(out, ca, ca_key, ips)
    print(f"Đã ký chứng chỉ server cho: localhost, {', '.join(sorted(ips))}"
          + (f"  (lý do: {reason})" if reason and args.if_needed else ""))


if __name__ == "__main__":
    main()
