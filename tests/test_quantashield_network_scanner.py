"""Tests for quantashield_network_scanner. Local mock servers only (127.0.0.1)."""
from __future__ import annotations

import ast
import json
import socket
import ssl
import struct
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import NameOID

from tor.vector_network import quantashield_network_scanner as qs
from tor.vector_network.quantashield_network_scanner import (
    AuthorizationPolicy, CommandError, CommandTimeout, ErrorCode, Scanner, Status, Target,
    ValidationError, run_command, scan_ssh, scan_tls, validate_host, validate_port, validate_timeout,
)

LOCAL = "127.0.0.1"
INJECTIONS = [
    "127.0.0.1; touch {p}", "127.0.0.1 && touch {p}", "127.0.0.1 | touch {p}", "$(touch {p})",
    "`touch {p}`", "127.0.0.1\ntouch {p}", "-oProxyCommand=touch {p}", "--help", "host name",
    "a;b", "a'b", 'a"b', "a$b", "a>b", "a<b", "a\x00b", "../../etc/passwd", "", " ", "a" * 300,
    "exÃ¤mple.com", "http://127.0.0.1",
]


# ----------------------------- helpers / mock servers ----------------------------- #
def make_cert(tmp_path: Path, name: str, *, key_kind: str = "ec", expired: bool = False):
    key = rsa.generate_private_key(65537, 2048) if key_kind == "rsa" else ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(timezone.utc)
    start, end = (now - timedelta(days=30), now - timedelta(days=1)) if expired else (
        now - timedelta(days=1), now + timedelta(days=30))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(end)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
            .sign(key, hashes.SHA256()))
    cert_file, key_file = tmp_path / f"{name}.pem", tmp_path / f"{name}.key"
    cert_file.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_file.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                           serialization.PrivateFormat.TraditionalOpenSSL,
                                           serialization.NoEncryption()))
    return str(cert_file), str(key_file)


class _Server:
    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind((LOCAL, 0))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except (socket.timeout, OSError):
                continue
            threading.Thread(target=self._safe_handle, args=(conn,), daemon=True).start()

    def _safe_handle(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(5)
            self.handle(conn)
        except Exception:
            pass
        finally:
            conn.close()

    def handle(self, conn: socket.socket) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def close(self) -> None:
        self._stop.set()
        self._thread.join(1)
        self.sock.close()


class TlsServer(_Server):
    def __init__(self, certfile, keyfile, min_version=None, max_version=None):
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.ctx.load_cert_chain(certfile, keyfile)
        if min_version:
            self.ctx.minimum_version = min_version
        if max_version:
            self.ctx.maximum_version = max_version
        super().__init__()

    def handle(self, conn):
        with self.ctx.wrap_socket(conn, server_side=True) as tls:
            tls.recv(1)


class SilentServer(_Server):
    def handle(self, conn):
        time.sleep(3)


class PlainServer(_Server):
    def handle(self, conn):
        conn.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")


def build_kexinit(**overrides) -> bytes:
    lists = {
        "kex": ["curve25519-sha256", "diffie-hellman-group14-sha1", "ext-info-s", "kex-strict-s-v00@openssh.com"],
        "hostkey": ["ssh-ed25519", "rsa-sha2-512"],
        "enc_c2s": ["aes256-gcm@openssh.com", "aes128-ctr"], "enc_s2c": ["aes256-gcm@openssh.com", "aes128-ctr"],
        "mac_c2s": ["hmac-sha2-256"], "mac_s2c": ["hmac-sha2-256"],
        "comp_c2s": ["none"], "comp_s2c": ["none"], "lang_c2s": [], "lang_s2c": [],
    }
    lists.update(overrides)
    payload = bytes([20]) + b"\x00" * 16
    for items in lists.values():
        raw = ",".join(items).encode()
        payload += struct.pack(">I", len(raw)) + raw
    payload += b"\x00" + struct.pack(">I", 0)
    pad = 8 - ((5 + len(payload)) % 8)
    pad = pad + 8 if pad < 4 else pad
    return struct.pack(">IB", len(payload) + pad + 1, pad) + payload + b"\x00" * pad


class SshServer(_Server):
    def __init__(self, banner=b"SSH-2.0-OpenSSH_9.6p1 Test\r\n", packet=None):
        self.banner, self.packet = banner, packet if packet is not None else build_kexinit()
        super().__init__()

    def handle(self, conn):
        conn.sendall(self.banner)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = conn.recv(1)
            if not chunk:
                return
            buf += chunk
        conn.sendall(self.packet)
        time.sleep(0.1)


def free_port() -> int:
    s = socket.socket()
    s.bind((LOCAL, 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture()
def serve():
    servers = []

    def _factory(server):
        servers.append(server)
        return server

    yield _factory
    for s in servers:
        s.close()


@pytest.fixture(scope="module")
def valid_cert(tmp_path_factory):
    return make_cert(tmp_path_factory.mktemp("c"), "valid", key_kind="rsa")


@pytest.fixture(scope="module")
def expired_cert(tmp_path_factory):
    return make_cert(tmp_path_factory.mktemp("e"), "expired", expired=True)


def categories(result, category):
    return {f.algorithm for f in result.findings if f.algorithm_category == category}


# ----------------------------------- TLS tests ----------------------------------- #
def test_valid_tls_connection(serve, valid_cert):
    srv = serve(TlsServer(*valid_cert))
    res = scan_tls(LOCAL, srv.port, timeout=3)
    assert not res.errors
    assert {"TLSv1.2", "TLSv1.3"} <= categories(res, "protocol")
    assert categories(res, "cipher-suite")
    assert categories(res, "signature") == {"ecdsa-with-SHA256"} or categories(res, "signature") == {"sha256WithRSAEncryption"}
    assert categories(res, "public-key") == {"RSA-2048"}
    cert = res.metadata["tls"]["certificate"]
    assert cert["expired"] is False and cert["self_signed"] is True
    assert cert["trust"]["trusted"] is False  # self-signed mock cert is not trusted
    assert "CN=localhost" in cert["subject"] and len(cert["fingerprint_sha256"]) == 64


def test_expired_certificate_detected(serve, expired_cert):
    srv = serve(TlsServer(*expired_cert))
    res = scan_tls(LOCAL, srv.port, timeout=3)
    cert = res.metadata["tls"]["certificate"]
    assert cert["expired"] is True
    assert categories(res, "public-key") == {"EC-secp256r1"}
    assert all(f.details["expired"] for f in res.findings if f.algorithm_category == "signature")


def test_unsupported_tls_versions_reported(serve, valid_cert):
    srv = serve(TlsServer(*valid_cert, max_version=ssl.TLSVersion.TLSv1_2))
    res = scan_tls(LOCAL, srv.port, timeout=3)
    tls = res.metadata["tls"]
    assert "TLSv1.2" in tls["supported_versions"] and "TLSv1.3" in tls["rejected_versions"]
    assert "TLSv1.3" not in categories(res, "protocol")


def test_tls13_only_server_rejects_tls12(serve, valid_cert):
    srv = serve(TlsServer(*valid_cert, min_version=ssl.TLSVersion.TLSv1_3))
    res = scan_tls(LOCAL, srv.port, timeout=3)
    assert res.metadata["tls"]["supported_versions"] == ["TLSv1.3"]
    assert "TLSv1.2" in res.metadata["tls"]["rejected_versions"]


def test_cipher_enumeration(serve, valid_cert):
    srv = serve(TlsServer(*valid_cert))
    res = scan_tls(LOCAL, srv.port, timeout=3, enumerate_ciphers=True)
    enumerated = [f for f in res.findings if f.evidence_source == "tls-cipher-enumeration"]
    assert enumerated and res.metadata["tls"]["cipher_enumeration"] == "performed"


def test_non_tls_service_gives_handshake_failure(serve):
    srv = serve(PlainServer())
    res = scan_tls(LOCAL, srv.port, timeout=2)
    assert [e["code"] for e in res.errors] == [ErrorCode.HANDSHAKE_FAILURE.value]
    assert not res.findings


def test_tls_connection_refused():
    res = scan_tls(LOCAL, free_port(), timeout=2)
    assert res.errors[0]["code"] == ErrorCode.CONNECTION_REFUSED.value
    assert res.metadata["reachable"] is False


def test_tls_timeout(serve):
    srv = serve(SilentServer())
    started = time.monotonic()
    res = scan_tls(LOCAL, srv.port, timeout=0.5)
    assert res.errors and res.errors[0]["code"] == ErrorCode.TIMEOUT.value
    assert time.monotonic() - started < 3  # aborts on first timeout, does not stack timeouts
    assert res.metadata["tls"]["unprobed_versions"]


def test_dns_failure_tls_and_ssh():
    for fn in (scan_tls, scan_ssh):
        res = fn("no-such-host.invalid", 443, timeout=2)
        assert res.errors[0]["code"] == ErrorCode.DNS_FAILURE.value


def test_missing_certificate_details_are_unknown_not_guessed(serve, valid_cert, monkeypatch):
    monkeypatch.setattr(qs, "HAS_CRYPTOGRAPHY", False)
    srv = serve(TlsServer(*valid_cert))
    res = scan_tls(LOCAL, srv.port, timeout=3)
    unknown = [f for f in res.findings if f.status is Status.UNKNOWN]
    assert {f.algorithm_category for f in unknown} == {"signature", "public-key"}
    assert all(f.confidence == "none" and f.limitation for f in unknown)


# ----------------------------------- SSH tests ----------------------------------- #
def test_valid_ssh_service(serve):
    srv = serve(SshServer())
    res = scan_ssh(LOCAL, srv.port, timeout=3)
    assert not res.errors
    assert categories(res, "protocol") == {"SSH-2.0"}
    assert categories(res, "key-exchange") == {"curve25519-sha256", "diffie-hellman-group14-sha1"}
    assert categories(res, "host-key") == {"ssh-ed25519", "rsa-sha2-512"}
    assert categories(res, "encryption") == {"aes256-gcm@openssh.com", "aes128-ctr"}
    assert categories(res, "mac") == {"hmac-sha2-256"}
    assert res.metadata["ssh"]["software"].startswith("OpenSSH_9.6p1")
    assert "ext-info-s" in res.metadata["ssh"]["extensions"]
    enc = [f for f in res.findings if f.algorithm == "aes128-ctr"][0]
    assert enc.details["directions"] == ["client_to_server", "server_to_client"]
    assert all(f.evidence_source in ("ssh-banner", "ssh-kexinit") for f in res.findings)


def test_unavailable_ssh_service():
    res = scan_ssh(LOCAL, free_port(), timeout=2)
    assert res.errors[0]["code"] == ErrorCode.CONNECTION_REFUSED.value and not res.findings


def test_ssh_timeout(serve):
    srv = serve(SilentServer())
    res = scan_ssh(LOCAL, srv.port, timeout=0.5)
    assert res.errors[0]["code"] == ErrorCode.TIMEOUT.value


def test_non_ssh_service(serve):
    srv = serve(PlainServer())
    res = scan_ssh(LOCAL, srv.port, timeout=2)
    assert res.errors[0]["code"] == ErrorCode.PROTOCOL_ERROR.value and not res.findings


def test_ssh1_banner_is_reported_with_limitation(serve):
    srv = serve(SshServer(banner=b"SSH-1.5-Old\r\n"))
    res = scan_ssh(LOCAL, srv.port, timeout=2)
    assert categories(res, "protocol") == {"SSH-1.5"}
    assert "not enumerable" in res.metadata["ssh"]["limitation"]


@pytest.mark.parametrize("packet", [
    b"\x00\x00\x00\x05\x04\x14\x00\x00\x00",           # truncated
    struct.pack(">I", 0xFFFFFFFF) + b"junk",            # absurd length
    struct.pack(">IB", 10, 4) + bytes([21]) + b"\x00" * 8,  # not KEXINIT
])
def test_malformed_kexinit_is_handled(serve, packet):
    srv = serve(SshServer(packet=packet))
    res = scan_ssh(LOCAL, srv.port, timeout=2)
    assert res.errors[0]["code"] == ErrorCode.PROTOCOL_ERROR.value


# ------------------------- validation, unexpected input ------------------------- #
@pytest.mark.parametrize("bad", INJECTIONS)
def test_bad_hosts_rejected(bad):
    with pytest.raises(ValidationError):
        validate_host(bad.format(p="/tmp/x"))


@pytest.mark.parametrize("bad", [0, -1, 65536, "80; id", "abc", None, True, 1.5, [], "Ù¨Ù "])
def test_bad_ports_rejected(bad):
    with pytest.raises(ValidationError):
        validate_port(bad)


@pytest.mark.parametrize("bad", [0, -1, 301, "5", None, True, float("nan")])
def test_bad_timeouts_rejected(bad):
    with pytest.raises(ValidationError):
        validate_timeout(bad)


def test_valid_inputs_normalized():
    assert validate_host("Example.COM.") == "example.com"
    assert validate_host("::1") == "::1"
    assert validate_port("443") == 443
    assert qs.parse_target("[::1]:8443", 443) == ("::1", 8443)
    assert qs.parse_target("host.example", 22) == ("host.example", 22)


@pytest.mark.parametrize("fn", [scan_tls, scan_ssh])
def test_invalid_inputs_return_structured_error_without_network(fn):
    for host, port, timeout in [("a;b", 443, 1), (LOCAL, 99999, 1), (LOCAL, 443, -5), (None, 1, 1)]:
        res = fn(host, port, timeout=timeout)
        assert res.errors[0]["code"] == ErrorCode.INVALID_INPUT.value and not res.findings


def test_policy_requires_explicit_list_and_rejects_wide_ranges():
    with pytest.raises(ValidationError):
        AuthorizationPolicy([])
    with pytest.raises(ValidationError):
        AuthorizationPolicy(["10.0.0.0/8"])
    with pytest.raises(ValidationError):
        AuthorizationPolicy(["0.0.0.0/0"])
    policy = AuthorizationPolicy(["10.0.0.0/24", "lab.example"])
    assert policy.is_allowed("10.0.0.7") and policy.is_allowed("LAB.example")
    assert not policy.is_allowed("10.0.1.7") and not policy.is_allowed("other.example")


def test_unauthorized_target_is_not_scanned(serve):
    srv = serve(SshServer())
    report = Scanner(AuthorizationPolicy(["192.0.2.1"]), timeout=1).run([Target(LOCAL, srv.port, "ssh")])
    assert report.errors[0]["code"] == ErrorCode.NOT_AUTHORIZED.value and not report.findings


# ----------------------------- command injection safety ----------------------------- #
@pytest.mark.parametrize("payload", INJECTIONS[:8])
def test_injection_payloads_never_execute(tmp_path, payload):
    marker = tmp_path / "pwned"
    host = payload.format(p=marker)
    report = Scanner(AuthorizationPolicy([LOCAL]), timeout=1).run(
        [Target(host, 22, "ssh"), Target(host, 443, "tls")])
    assert [e["code"] for e in report.errors] == [ErrorCode.INVALID_INPUT.value] * 2
    assert not marker.exists()


def test_run_command_keeps_input_as_literal_argument(tmp_path):
    marker = tmp_path / "pwned"
    evil = f"x; touch {marker}"
    res = run_command([sys.executable, "-c", "import sys; print(sys.argv[1])", evil],
                      allowed_executables={Path(sys.executable).name}, timeout=10)
    assert res.stdout.strip() == evil and res.returncode == 0
    assert not marker.exists()


def test_run_command_rejects_unsafe_calls():
    allowed = {Path(sys.executable).name}
    with pytest.raises(CommandError):
        run_command("echo hi; id", allowed_executables={"echo"})       # string, not list
    with pytest.raises(CommandError):
        run_command(["/bin/sh", "-c", "id"], allowed_executables=allowed)  # not allow-listed
    with pytest.raises(CommandError):
        run_command(["id"], allowed_executables=[])
    with pytest.raises(CommandError):
        run_command([sys.executable, "a\x00b"], allowed_executables=allowed)
    with pytest.raises(CommandError):
        run_command(["definitely-not-a-real-binary"], allowed_executables={"definitely-not-a-real-binary"})


def test_run_command_timeout_kills_process():
    started = time.monotonic()
    with pytest.raises(CommandTimeout):
        run_command([sys.executable, "-c", "import time; time.sleep(10)"],
                    allowed_executables={Path(sys.executable).name}, timeout=0.5)
    assert time.monotonic() - started < 5


def test_run_command_does_not_leak_environment(monkeypatch):
    monkeypatch.setenv("SECRET_TOKEN", "hunter2")
    res = run_command([sys.executable, "-c", "import os; print(os.environ.get('SECRET_TOKEN'))"],
                      allowed_executables={Path(sys.executable).name})
    assert res.stdout.strip() == "None"


def test_no_shell_true_or_os_system_in_module():
    tree = ast.parse(Path(qs.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "shell":
            assert not (isinstance(node.value, ast.Constant) and node.value.value is True)
        if isinstance(node, ast.Attribute) and node.attr in {"system", "popen"}:
            pytest.fail(f"unsafe call: {node.attr}")


def test_log_sanitizer_strips_control_characters():
    assert qs.safe_for_log("a\nb\x1b[31m") == "a?b?[31m"
    assert len(qs.safe_for_log("x" * 1000)) == 120


# --------------------------- duplicates, incompleteness, CBOM --------------------------- #
def test_duplicate_findings_and_targets_are_collapsed(serve):
    srv = serve(SshServer())
    t = Target(LOCAL, srv.port, "ssh")
    report = Scanner(AuthorizationPolicy([LOCAL]), timeout=3).run([t, t, Target("127.0.0.1", str(srv.port), "SSH")])
    keys = [f.dedupe_key() for f in report.findings]
    assert len(keys) == len(set(keys)) and len(report.targets) == 1


def test_report_level_deduplication_across_results(serve):
    srv = serve(SshServer())
    first, second = scan_ssh(LOCAL, srv.port, timeout=3, scan_id="s"), scan_ssh(LOCAL, srv.port, timeout=3, scan_id="s")
    report = qs.ScanReport("s")
    report.add_result(first)
    count = len(report.findings)
    report.add_result(second)
    assert len(report.findings) == count


def test_scan_result_methods_dedupe():
    res = qs.ScanResult("s", LOCAL, 1, "tls")
    f = qs.Finding("a", LOCAL, LOCAL, 1, "tls", "TLSv1.2", "X", "cipher-suite", "src", "s", "t")
    res.add_finding(f)
    res.add_finding(f)
    assert len(res.findings) == 1


def test_missing_results_yield_empty_but_valid_report():
    report = Scanner(AuthorizationPolicy([LOCAL]), timeout=1).run([Target(LOCAL, free_port(), "tls")])
    data = report.to_dict()
    assert data["findings"] == [] and data["errors"][0]["code"] == "CONNECTION_REFUSED"
    json.dumps(data)


def test_too_many_targets_rejected():
    scanner = Scanner(AuthorizationPolicy([LOCAL]))
    with pytest.raises(ValidationError):
        scanner.run([Target(LOCAL, 1 + i, "tls") for i in range(qs.MAX_TARGETS + 1)])


REQUIRED_FIELDS = {"asset_id", "host", "ip", "port", "service", "protocol", "algorithm",
                   "algorithm_category", "evidence_source", "scan_id", "detected_at", "status", "confidence"}


def test_cbom_record_compatibility(serve, valid_cert):
    tls, ssh = serve(TlsServer(*valid_cert)), serve(SshServer())
    report = Scanner(AuthorizationPolicy([LOCAL]), timeout=3, scan_id="scan-123").run(
        [Target(LOCAL, tls.port, "tls"), Target(LOCAL, ssh.port, "ssh")])
    records = report.to_cbom_records()
    assert {r["service"] for r in records} == {"tls", "ssh"}
    for rec in records:
        assert REQUIRED_FIELDS <= set(rec)
        assert rec["scan_id"] == "scan-123"
        assert rec["status"] in {"confirmed", "unknown", "unavailable"}
        assert rec["asset_id"] == f"{rec['host']}:{rec['port']}/{rec['service']}"
        datetime.strptime(rec["detected_at"], "%Y-%m-%dT%H:%M:%SZ")
    payload = json.loads(json.dumps(report.to_dict()))
    assert payload["schema"] == qs.SCHEMA_ID and payload["scan_id"] == "scan-123"


def test_cli_end_to_end(serve, tmp_path, capsys):
    ssh = serve(SshServer())
    out = tmp_path / "report.json"
    code = qs.main(["--authorize", LOCAL, "--ssh", f"{LOCAL}:{ssh.port}", "--timeout", "3", "--output", str(out)])
    assert code == 0 and json.loads(out.read_text())["findings"]
    assert qs.main(["--authorize", LOCAL, "--ssh", f"{LOCAL}; id"]) == 2
    assert qs.main(["--authorize", "10.0.0.0/8", "--ssh", LOCAL]) == 2
    assert qs.main(["--authorize", "192.0.2.9", "--ssh", f"{LOCAL}:22"]) == 1
