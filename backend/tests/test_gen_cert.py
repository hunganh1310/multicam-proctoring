"""CA nội bộ: chứng chỉ server do CA ký, ký lại khi IP đổi nhưng giữ nguyên CA."""
import importlib.util
import ssl
from pathlib import Path

from cryptography import x509

_spec = importlib.util.spec_from_file_location("gen_cert", Path(__file__).resolve().parents[1] / "scripts" / "gen_cert.py")
gen_cert = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen_cert)


def _issue(out: Path, ips: set[str]) -> x509.Certificate:
    ca, key, _ = gen_cert.ensure_ca(out)
    gen_cert.issue_leaf(out, ca, key, ips)
    return ca


def test_chung_chi_server_do_ca_ky_va_tls_chap_nhan(tmp_path):
    ca = _issue(tmp_path, {"127.0.0.1", "192.168.0.102"})
    leaf = x509.load_pem_x509_certificates((tmp_path / "cert.pem").read_bytes())[0]
    leaf.verify_directly_issued_by(ca)
    assert ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "192.168.0.102" in {str(i) for i in san.get_values_for_type(x509.IPAddress)}
    # Python ssl (OpenSSL) nạp được cặp chứng chỉ/khoá và tin chuỗi khi có CA
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
    ssl.create_default_context(cafile=str(tmp_path / "ca.pem"))
    assert (tmp_path / "ca.cer").read_bytes()[:1] == b"\x30"  # DER


def test_ky_lai_khi_doi_ip_nhung_giu_nguyen_ca(tmp_path):
    ca1 = _issue(tmp_path, {"127.0.0.1", "192.168.1.12"})
    assert gen_cert.renew_reason(tmp_path, {"127.0.0.1", "192.168.1.12"}) is None
    assert "192.168.0.102" in gen_cert.renew_reason(tmp_path, {"127.0.0.1", "192.168.0.102"})
    ca2 = _issue(tmp_path, {"127.0.0.1", "192.168.0.102"})
    assert ca1.fingerprint(ca1.signature_hash_algorithm) == ca2.fingerprint(ca2.signature_hash_algorithm)
    assert gen_cert.renew_reason(tmp_path, {"127.0.0.1", "192.168.0.102"}) is None


def test_chung_chi_tu_ky_cu_bi_thay(tmp_path):
    _issue(tmp_path, {"127.0.0.1"})
    (tmp_path / "ca.pem").rename(tmp_path / "ca_old.pem")
    (tmp_path / "ca-key.pem").unlink()
    gen_cert.ensure_ca(tmp_path)  # CA mới -> chứng chỉ cũ không còn do CA này ký
    assert "tự ký" in gen_cert.renew_reason(tmp_path, {"127.0.0.1"})
