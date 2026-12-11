"""QuantaShield - Network Discovery & Scanner Security module.

Authorized, non-aggressive TLS and SSH cryptographic-configuration scanner.

Design rules
------------
* Only targets explicitly listed in an :class:`AuthorizationPolicy` are scanned.
  No ranges larger than /24 (IPv4) or /120 (IPv6), no discovery sweeps.
* No shell is ever used. TLS and SSH are probed with sockets / ``ssl`` only.
  :func:`run_command` is the single, safe way to run an external program
  (argument list, ``shell=False``, executable allow-list, timeout).
* All input (host, port, timeout, service) is validated before use.
* Every finding states its evidence source and status
  (``confirmed`` / ``unknown`` / ``unavailable``) so unknowns are never
  reported as facts.
* Output is a flat, CBOM-friendly record list. This module does NOT define or
  change the shared CBOM schema; see ``CBOM_FIELD_NOTES`` for the mapping
  assumptions that must be agreed with the Integration & CBOM owner.

Optional dependency: ``cryptography`` (certificate parsing). Without it,
certificate details are reported as ``unknown`` instead of guessed.
"""
from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import uuid
import warnings
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:  # optional, used only to parse certificates
    from cryptography import x509
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import dsa, ec, ed448, ed25519, rsa

    HAS_CRYPTOGRAPHY = True
except ImportError:  # pragma: no cover - depends on environment
    HAS_CRYPTOGRAPHY = False

LOGGER = logging.getLogger("quantashield.network")

SCHEMA_ID = "quantashield.network-scan/1"  # local to this module, NOT the CBOM schema
DEFAULT_TIMEOUT = 5.0
MAX_TIMEOUT = 300.0
MAX_TARGETS = 64
MAX_CIPHER_PROBES = 256
MAX_SSH_PACKET = 35000  # RFC 4253 section 6.1
MAX_BANNER_BYTES = 8192

CBOM_FIELD_NOTES = {
    "asset_id": "deterministic '<host>:<port>/<service>'; confirm identity scheme with CBOM owner",
    "algorithm_category": "local vocabulary (protocol, cipher-suite, key-exchange, host-key, "
    "encryption, mac, compression, signature, public-key); needs mapping to CBOM primitives",
    "status/confidence": "confirmed|unknown|unavailable and high|none; no CBOM equivalent assumed",
}


# --------------------------------------------------------------------------- #
# Errors, enums
# --------------------------------------------------------------------------- #
class ErrorCode(str, Enum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"
    DNS_FAILURE = "DNS_FAILURE"
    CONNECTION_REFUSED = "CONNECTION_REFUSED"
    TIMEOUT = "TIMEOUT"
    UNREACHABLE = "UNREACHABLE"
    HANDSHAKE_FAILURE = "HANDSHAKE_FAILURE"
    PROTOCOL_ERROR = "PROTOCOL_ERROR"


class Status(str, Enum):
    CONFIRMED = "confirmed"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class ScanError(Exception):
    """Expected scan failure with a stable error code."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ValidationError(ValueError):
    """User-supplied input failed validation."""


class AuthorizationError(ValueError):
    """Target is not covered by the authorization policy."""


# --------------------------------------------------------------------------- #
# Input validation
# --------------------------------------------------------------------------- #
_HOST_LABEL = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")
_SERVICES = ("tls", "ssh")


def safe_for_log(value: object, limit: int = 120) -> str:
    """Render untrusted data for logs: printable ASCII only, length-capped."""
    text = str(value)[:limit]
    return "".join(c if 32 <= ord(c) < 127 else "?" for c in text)


def validate_host(host: object) -> str:
    """Return a normalized hostname or IP literal, or raise ValidationError.

    Only letters, digits, hyphens and dots (hostnames) or valid IP literals are
    accepted, so shell metacharacters, whitespace and option-like values
    (e.g. ``-oProxyCommand=...``) can never pass.
    """
    if not isinstance(host, str):
        raise ValidationError("host must be a string")
    candidate = host.strip()
    if not candidate or len(candidate) > 253:
        raise ValidationError("host is empty or too long")
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        pass
    candidate = candidate.rstrip(".")
    labels = candidate.split(".")
    if not all(_HOST_LABEL.match(label) for label in labels):
        raise ValidationError(f"invalid hostname: {safe_for_log(host)!r}")
    return candidate.lower()


def validate_port(port: object) -> int:
    if isinstance(port, bool):
        raise ValidationError("port must be an integer")
    if isinstance(port, str) and port.strip().isascii() and port.strip().isdigit():
        port = int(port.strip())
    if not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValidationError(f"port must be an integer in 1-65535, got {safe_for_log(port)!r}")
    return port


def validate_timeout(timeout: object) -> float:
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValidationError("timeout must be a number")
    if not 0 < float(timeout) <= MAX_TIMEOUT:
        raise ValidationError(f"timeout must be > 0 and <= {MAX_TIMEOUT:g} seconds")
    return float(timeout)


def validate_service(service: object) -> str:
    if not isinstance(service, str) or service.lower() not in _SERVICES:
        raise ValidationError(f"service must be one of {_SERVICES}")
    return service.lower()


def parse_target(spec: str, default_port: int) -> Tuple[str, int]:
    """Parse ``host``, ``host:port`` or ``[ipv6]:port`` into validated parts."""
    if not isinstance(spec, str):
        raise ValidationError("target must be a string")
    spec = spec.strip()
    if spec.startswith("["):
        host, sep, rest = spec[1:].partition("]")
        if not sep or (rest and not rest.startswith(":")):
            raise ValidationError("malformed IPv6 target")
        port = rest[1:] if rest else default_port
    elif spec.count(":") == 1:
        host, port = spec.split(":")
    else:  # bare hostname, bare IPv4, or bare IPv6
        host, port = spec, default_port
    return validate_host(host), validate_port(port)


# --------------------------------------------------------------------------- #
# Authorization policy
# --------------------------------------------------------------------------- #
class AuthorizationPolicy:
    """Explicit allow-list of hosts / IPs / small CIDR ranges that may be scanned."""

    def __init__(self, allowed: Iterable[str]) -> None:
        self._hosts: set = set()
        self._networks: list = []
        for entry in allowed:
            entry = str(entry).strip()
            if "/" in entry:
                try:
                    net = ipaddress.ip_network(entry, strict=False)
                except ValueError as exc:
                    raise ValidationError(f"invalid network: {safe_for_log(entry)!r}") from exc
                limit = 24 if net.version == 4 else 120
                if net.prefixlen < limit:
                    raise ValidationError(f"authorized network too large (min /{limit}): {entry}")
                self._networks.append(net)
            else:
                normalized = validate_host(entry)
                try:
                    self._networks.append(ipaddress.ip_network(normalized))
                except ValueError:
                    self._hosts.add(normalized)
        if not self._hosts and not self._networks:
            raise ValidationError("an explicit, non-empty authorization list is required")

    def is_allowed(self, host: str) -> bool:
        normalized = validate_host(host)
        try:
            ip = ipaddress.ip_address(normalized)
        except ValueError:
            return normalized in self._hosts
        return any(ip in net for net in self._networks)


# --------------------------------------------------------------------------- #
# Result model
# --------------------------------------------------------------------------- #
def new_scan_id() -> str:
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def make_asset_id(host: str, port: int, service: str) -> str:
    host_part = f"[{host}]" if ":" in host else host
    return f"{host_part}:{port}/{service}"


@dataclass
class Finding:
    asset_id: str
    host: str
    ip: Optional[str]
    port: int
    service: str
    protocol: str
    algorithm: str
    algorithm_category: str
    evidence_source: str
    scan_id: str
    detected_at: str
    status: Status = Status.CONFIRMED
    confidence: str = "high"
    details: Dict[str, Any] = field(default_factory=dict)
    limitation: Optional[str] = None

    def dedupe_key(self) -> Tuple[str, str, str, str, str]:
        return (self.asset_id, self.service, self.protocol, self.algorithm_category, self.algorithm)

    def to_record(self) -> Dict[str, Any]:
        """Flat record intended for the CBOM integration layer."""
        return {
            "asset_id": self.asset_id,
            "host": self.host,
            "ip": self.ip,
            "port": self.port,
            "service": self.service,
            "protocol": self.protocol,
            "algorithm": self.algorithm,
            "algorithm_category": self.algorithm_category,
            "evidence_source": self.evidence_source,
            "scan_id": self.scan_id,
            "detected_at": self.detected_at,
            "status": self.status.value,
            "confidence": self.confidence,
            "details": self.details,
            "limitation": self.limitation,
        }


@dataclass
class ScanResult:
    """Outcome of scanning one (host, port, service)."""

    scan_id: str
    host: str
    port: int
    service: str
    findings: List[Finding] = field(default_factory=list)
    errors: List[Dict[str, str]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add_error(self, code: ErrorCode, message: str) -> None:
        self.errors.append({"code": code.value, "message": message})

    def add_finding(self, finding: Finding) -> None:
        key = finding.dedupe_key()
        if all(existing.dedupe_key() != key for existing in self.findings):
            self.findings.append(finding)


@dataclass
class ScanReport:
    scan_id: str
    started_at: str = field(default_factory=utc_now_iso)
    finished_at: Optional[str] = None
    findings: List[Finding] = field(default_factory=list)
    errors: List[Dict[str, str]] = field(default_factory=list)
    targets: List[Dict[str, Any]] = field(default_factory=list)
    _seen: set = field(default_factory=set, repr=False)

    def add_error(self, target: str, code: ErrorCode, message: str) -> None:
        self.errors.append({"target": target, "code": code.value, "message": message})

    def add_result(self, result: ScanResult) -> None:
        target = make_asset_id(result.host, result.port, result.service)
        for err in result.errors:
            self.add_error(target, ErrorCode(err["code"]), err["message"])
        for finding in result.findings:
            key = finding.dedupe_key()
            if key not in self._seen:
                self._seen.add(key)
                self.findings.append(finding)
        self.targets.append({"asset_id": target, "service": result.service, **result.metadata})

    def to_cbom_records(self) -> List[Dict[str, Any]]:
        return [f.to_record() for f in self.findings]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": SCHEMA_ID,
            "scan_id": self.scan_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "findings": self.to_cbom_records(),
            "errors": self.errors,
            "targets": self.targets,
        }


# --------------------------------------------------------------------------- #
# Networking helpers
# --------------------------------------------------------------------------- #
def _resolve(host: str, port: int) -> tuple:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ScanError(ErrorCode.DNS_FAILURE, f"cannot resolve host {safe_for_log(host)}") from exc
    except UnicodeError as exc:
        raise ScanError(ErrorCode.DNS_FAILURE, "host cannot be encoded for DNS") from exc
    if not infos:
        raise ScanError(ErrorCode.DNS_FAILURE, f"no address for {safe_for_log(host)}")
    return infos[0]


def _open_socket(info: tuple, timeout: float) -> socket.socket:
    family, socktype, proto, _canon, sockaddr = info
    sock = socket.socket(family, socktype, proto)
    try:
        sock.settimeout(timeout)
        sock.connect(sockaddr)
        return sock
    except BaseException:
        sock.close()
        raise


def _classify_os_error(exc: BaseException, host: str, port: int) -> ScanError:
    target = f"{safe_for_log(host)}:{port}"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return ScanError(ErrorCode.TIMEOUT, f"connection to {target} timed out")
    if isinstance(exc, ConnectionRefusedError):
        return ScanError(ErrorCode.CONNECTION_REFUSED, f"{target} refused the connection")
    if isinstance(exc, ssl.SSLError):
        return ScanError(ErrorCode.HANDSHAKE_FAILURE, f"TLS handshake with {target} failed")
    if isinstance(exc, ConnectionError):
        return ScanError(ErrorCode.PROTOCOL_ERROR, f"connection to {target} was reset")
    return ScanError(ErrorCode.UNREACHABLE, f"{target} is unreachable")


def _connect_checked(host: str, port: int, timeout: float) -> tuple:
    """Resolve and confirm TCP reachability. Returns the addrinfo tuple."""
    info = _resolve(host, port)
    try:
        with contextlib.closing(_open_socket(info, timeout)):
            pass
    except OSError as exc:
        raise _classify_os_error(exc, host, port) from exc
    return info


def _ip_of(info: tuple) -> str:
    return str(info[4][0])


def _prepare(
    host: object, port: object, timeout: object, service: str, scan_id: Optional[str]
) -> Tuple[ScanResult, Optional[Tuple[str, int, float]]]:
    sid = scan_id or new_scan_id()
    result = ScanResult(sid, safe_for_log(host, 255), port if isinstance(port, int) else 0, service)
    try:
        clean = (validate_host(host), validate_port(port), validate_timeout(timeout))
    except ValidationError as exc:
        result.add_error(ErrorCode.INVALID_INPUT, str(exc))
        return result, None
    result.host, result.port = clean[0], clean[1]
    return result, clean


# --------------------------------------------------------------------------- #
# TLS scanner
# --------------------------------------------------------------------------- #
_TLS_VERSIONS: List[Tuple[str, ssl.TLSVersion]] = [
    ("TLSv1", ssl.TLSVersion.TLSv1),
    ("TLSv1.1", ssl.TLSVersion.TLSv1_1),
    ("TLSv1.2", ssl.TLSVersion.TLSv1_2),
    ("TLSv1.3", ssl.TLSVersion.TLSv1_3),
]
_LEGACY = {"TLSv1", "TLSv1.1"}


@dataclass
class _Probe:
    state: str  # accepted | rejected | local_unsupported | timeout
    version: Optional[str] = None
    cipher: Optional[Tuple[str, str, int]] = None
    der: Optional[bytes] = None


def _client_context(version: Optional[ssl.TLSVersion], cipher: Optional[str] = None) -> ssl.SSLContext:
    """Discovery-only client context: it never trusts the peer, it only observes."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # observation only; trust is checked separately
    if version is not None:
        with warnings.catch_warnings():
            # Probing legacy TLS 1.0/1.1 is intentional: we detect, never negotiate for use.
            warnings.simplefilter("ignore", DeprecationWarning)
            ctx.minimum_version = version
            ctx.maximum_version = version
    if version != ssl.TLSVersion.TLSv1_3:
        ctx.set_ciphers(f"{cipher or 'ALL'}:@SECLEVEL=0")
    return ctx


def _probe_tls(
    info: tuple, host: str, version: Optional[ssl.TLSVersion], timeout: float, cipher: Optional[str] = None
) -> _Probe:
    try:
        ctx = _client_context(version, cipher)
    except (ValueError, ssl.SSLError):
        return _Probe("local_unsupported")
    sni = None if _is_ip(host) else host
    try:
        with contextlib.closing(_open_socket(info, timeout)) as sock:
            with ctx.wrap_socket(sock, server_hostname=sni) as tls:
                return _Probe(
                    "accepted", tls.version(), tls.cipher(), tls.getpeercert(binary_form=True)
                )
    except (socket.timeout, TimeoutError):
        return _Probe("timeout")
    except (ssl.SSLError, ConnectionError, EOFError):
        return _Probe("rejected")
    except OSError:
        return _Probe("rejected")


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _cert_datetime(cert: Any, attr: str) -> datetime:
    value = getattr(cert, f"{attr}_utc", None)
    if value is None:
        value = getattr(cert, attr).replace(tzinfo=timezone.utc)
    return value


def _public_key_name(cert: Any) -> str:
    try:
        key = cert.public_key()
    except (UnsupportedAlgorithm, ValueError):
        return "unknown"
    if isinstance(key, rsa.RSAPublicKey):
        return f"RSA-{key.key_size}"
    if isinstance(key, ec.EllipticCurvePublicKey):
        return f"EC-{key.curve.name}"
    if isinstance(key, ed25519.Ed25519PublicKey):
        return "Ed25519"
    if isinstance(key, ed448.Ed448PublicKey):
        return "Ed448"
    if isinstance(key, dsa.DSAPublicKey):
        return f"DSA-{key.key_size}"
    return type(key).__name__


def analyze_certificate(der: bytes, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Parse a DER certificate. Requires ``cryptography``; raises ValueError on bad data."""
    if not HAS_CRYPTOGRAPHY:
        raise ValueError("cryptography package not installed")
    now = now or datetime.now(timezone.utc)
    try:
        cert = x509.load_der_x509_certificate(der)
    except ValueError as exc:
        raise ValueError("certificate could not be parsed") from exc
    oid = cert.signature_algorithm_oid
    sig_name = getattr(oid, "_name", "") or ""
    if not sig_name or sig_name.lower().startswith("unknown"):
        sig_name = oid.dotted_string
    not_before = _cert_datetime(cert, "not_valid_before")
    not_after = _cert_datetime(cert, "not_valid_after")
    return {
        "subject": cert.subject.rfc4514_string(),
        "issuer": cert.issuer.rfc4514_string(),
        "not_before": not_before.isoformat(),
        "not_after": not_after.isoformat(),
        "expired": now > not_after,
        "not_yet_valid": now < not_before,
        "self_signed": cert.issuer == cert.subject,  # heuristic: issuer == subject
        "signature_algorithm": sig_name,
        "public_key": _public_key_name(cert),
        "fingerprint_sha256": cert.fingerprint(hashes.SHA256()).hex(),
    }


def _validate_trust(info: tuple, host: str, timeout: float) -> Dict[str, Any]:
    """Separate, verifying handshake: is the chain trusted and does the name match?"""
    ctx = ssl.create_default_context()
    try:
        with contextlib.closing(_open_socket(info, timeout)) as sock:
            with ctx.wrap_socket(sock, server_hostname=host):
                return {"trusted": True, "error": None}
    except ssl.SSLCertVerificationError as exc:
        return {"trusted": False, "error": safe_for_log(exc.verify_message or "verification failed")}
    except (socket.timeout, TimeoutError):
        return {"trusted": None, "error": "timeout during trust validation"}
    except OSError:
        return {"trusted": None, "error": "trust validation handshake failed"}


def scan_tls(
    host: object,
    port: object = 443,
    *,
    timeout: object = DEFAULT_TIMEOUT,
    scan_id: Optional[str] = None,
    enumerate_ciphers: bool = False,
    now: Optional[datetime] = None,
) -> ScanResult:
    """Scan one TLS endpoint: versions, ciphers (optional enumeration), certificate."""
    result, clean = _prepare(host, port, timeout, "tls", scan_id)
    if clean is None:
        return result
    host_s, port_i, timeout_f = clean
    try:
        info = _connect_checked(host_s, port_i, timeout_f)
    except ScanError as err:
        result.add_error(err.code, err.message)
        result.metadata["reachable"] = False
        return result

    ip = _ip_of(info)
    asset = make_asset_id(host_s, port_i, "tls")
    stamp = utc_now_iso()

    def finding(protocol: str, algorithm: str, category: str, source: str, **kw: Any) -> Finding:
        return Finding(asset, host_s, ip, port_i, "tls", protocol, algorithm, category, source,
                       result.scan_id, stamp, **kw)

    supported: List[str] = []
    rejected: List[str] = []
    unprobed: List[str] = []
    probes: Dict[str, _Probe] = {}
    for idx, (name, version) in enumerate(_TLS_VERSIONS):
        probe = _probe_tls(info, host_s, version, timeout_f)
        if probe.state == "accepted":
            supported.append(name)
            probes[name] = probe
        elif probe.state == "timeout":
            result.add_error(ErrorCode.TIMEOUT, f"TLS handshake timed out while probing {name}")
            unprobed.extend(n for n, _ in _TLS_VERSIONS[idx:])
            break
        elif probe.state == "local_unsupported":
            unprobed.append(name)
        else:
            rejected.append(name)

    result.metadata["tls"] = {
        "supported_versions": supported,
        "rejected_versions": rejected,
        "unprobed_versions": unprobed,
        "version_note": "a rejected legacy version means the handshake failed: the server refused "
        "it or the local OpenSSL cannot offer it",
        "cipher_enumeration": "performed" if enumerate_ciphers else "not requested",
    }
    result.metadata["reachable"] = True

    if not supported:
        if not result.errors:
            result.add_error(ErrorCode.HANDSHAKE_FAILURE,
                             "no TLS version could be negotiated (service may not be TLS)")
        return result

    for name in supported:
        probe = probes[name]
        result.add_finding(finding(name, name, "protocol", "tls-handshake"))
        if probe.cipher:
            cipher_name, _proto, bits = probe.cipher
            result.add_finding(finding(name, cipher_name, "cipher-suite", "tls-handshake",
                                       details={"bits": bits, "selected_by": "server"}))

    if enumerate_ciphers:
        _enumerate_ciphers(result, info, host_s, timeout_f, supported, finding)

    _add_certificate_findings(result, info, host_s, timeout_f, supported, probes, finding, now)
    return result


def _enumerate_ciphers(result: ScanResult, info: tuple, host: str, timeout: float,
                       supported: List[str], make_finding: Any) -> None:
    """Probe each locally-known cipher for TLS <= 1.2. TLS 1.3 suites cannot be selected
    through the stdlib ssl module, so only the negotiated TLS 1.3 suite is known."""
    probes_done = 0
    for name, version in _TLS_VERSIONS:
        if name not in supported or version == ssl.TLSVersion.TLSv1_3:
            continue
        try:
            ctx = _client_context(version)
        except (ValueError, ssl.SSLError):
            continue
        names = sorted({c["name"] for c in ctx.get_ciphers() if not c["name"].startswith("TLS_")})
        for cipher_name in names:
            if probes_done >= MAX_CIPHER_PROBES:
                result.metadata["tls"]["cipher_enumeration"] = f"truncated at {MAX_CIPHER_PROBES} probes"
                return
            probes_done += 1
            probe = _probe_tls(info, host, version, timeout, cipher_name)
            if probe.state == "timeout":
                result.add_error(ErrorCode.TIMEOUT, "cipher enumeration aborted: timeout")
                return
            if probe.state == "accepted" and probe.cipher:
                result.add_finding(make_finding(name, probe.cipher[0], "cipher-suite",
                                                "tls-cipher-enumeration",
                                                details={"bits": probe.cipher[2]}))
    result.metadata["tls"]["tls13_cipher_note"] = "TLS 1.3 suites are not enumerable via stdlib ssl"


def _add_certificate_findings(result: ScanResult, info: tuple, host: str, timeout: float,
                              supported: List[str], probes: Dict[str, _Probe],
                              make_finding: Any, now: Optional[datetime]) -> None:
    best = supported[-1]
    der = probes[best].der
    if not der:
        result.metadata["tls"]["certificate"] = {"status": Status.UNKNOWN.value,
                                                 "limitation": "server presented no certificate"}
        return
    try:
        cert = analyze_certificate(der, now)
    except ValueError as exc:
        result.metadata["tls"]["certificate"] = {"status": Status.UNKNOWN.value, "limitation": str(exc)}
        for category in ("signature", "public-key"):
            result.add_finding(make_finding(best, "unknown", category, "tls-certificate",
                                            status=Status.UNKNOWN, confidence="none",
                                            limitation=str(exc)))
        return
    cert["trust"] = _validate_trust(info, host, timeout)
    cert["status"] = Status.CONFIRMED.value
    result.metadata["tls"]["certificate"] = cert
    summary = {k: cert[k] for k in ("subject", "issuer", "not_before", "not_after", "expired",
                                    "not_yet_valid", "self_signed", "fingerprint_sha256")}
    result.add_finding(make_finding(best, cert["signature_algorithm"], "signature",
                                    "tls-certificate", details=summary))
    result.add_finding(make_finding(best, cert["public_key"], "public-key",
                                    "tls-certificate", details=summary))


# --------------------------------------------------------------------------- #
# SSH scanner (pure socket; no external ssh/nmap commands)
# --------------------------------------------------------------------------- #
_SSH_BANNER = re.compile(r"^SSH-(\d+\.\d+)-(\S+)(?:\s+(.*))?$")
_SSH_PSEUDO = re.compile(r"^(ext-info-[cs]|kex-strict-[cs]-v00@openssh\.com)$")
_SSH_LISTS = (
    "kex_algorithms", "server_host_key_algorithms",
    "encryption_algorithms_client_to_server", "encryption_algorithms_server_to_client",
    "mac_algorithms_client_to_server", "mac_algorithms_server_to_client",
    "compression_algorithms_client_to_server", "compression_algorithms_server_to_client",
    "languages_client_to_server", "languages_server_to_client",
)
_SSH_CLIENT_BANNER = b"SSH-2.0-QuantaShield_Scanner\r\n"


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ScanError(ErrorCode.PROTOCOL_ERROR, "connection closed before SSH key exchange init")
        data.extend(chunk)
    return bytes(data)


def _read_ssh_banner(sock: socket.socket) -> str:
    total = 0
    while total < MAX_BANNER_BYTES:
        line = bytearray()
        while True:
            byte = sock.recv(1)
            if not byte:
                raise ScanError(ErrorCode.PROTOCOL_ERROR, "connection closed before SSH banner")
            total += 1
            if byte == b"\n":
                break
            line.extend(byte)
            if total >= MAX_BANNER_BYTES:
                raise ScanError(ErrorCode.PROTOCOL_ERROR, "SSH banner too long")
        text = line.decode("ascii", errors="replace").rstrip("\r")
        if text.startswith("SSH-"):
            return text
        if total > 1024 and not text.startswith("SSH-"):
            break
    raise ScanError(ErrorCode.PROTOCOL_ERROR, "service did not present an SSH banner")


def parse_kexinit(payload: bytes) -> Dict[str, List[str]]:
    """Parse an SSH_MSG_KEXINIT payload (RFC 4253 section 7.1) into name-lists."""
    if len(payload) < 17 or payload[0] != 20:
        raise ScanError(ErrorCode.PROTOCOL_ERROR, "first SSH packet was not KEXINIT")
    offset = 17  # message type + 16-byte cookie
    parsed: Dict[str, List[str]] = {}
    for name in _SSH_LISTS:
        if offset + 4 > len(payload):
            raise ScanError(ErrorCode.PROTOCOL_ERROR, "truncated KEXINIT packet")
        (length,) = struct.unpack(">I", payload[offset:offset + 4])
        offset += 4
        if length > len(payload) - offset:
            raise ScanError(ErrorCode.PROTOCOL_ERROR, "invalid name-list length in KEXINIT")
        raw = payload[offset:offset + length].decode("ascii", errors="replace")
        offset += length
        parsed[name] = [item for item in raw.split(",") if item]
    return parsed


def _read_kexinit(sock: socket.socket) -> Dict[str, List[str]]:
    (length,) = struct.unpack(">I", _recv_exact(sock, 4))
    if not 6 <= length <= MAX_SSH_PACKET:
        raise ScanError(ErrorCode.PROTOCOL_ERROR, "invalid SSH packet length")
    body = _recv_exact(sock, length)
    padding = body[0]
    if padding + 1 > length:
        raise ScanError(ErrorCode.PROTOCOL_ERROR, "invalid SSH padding length")
    return parse_kexinit(body[1:length - padding])


def scan_ssh(
    host: object,
    port: object = 22,
    *,
    timeout: object = DEFAULT_TIMEOUT,
    scan_id: Optional[str] = None,
) -> ScanResult:
    """Scan one SSH endpoint: banner, protocol version and advertised algorithms."""
    result, clean = _prepare(host, port, timeout, "ssh", scan_id)
    if clean is None:
        return result
    host_s, port_i, timeout_f = clean
    try:
        info = _resolve(host_s, port_i)
        with contextlib.closing(_open_socket(info, timeout_f)) as sock:
            banner = _read_ssh_banner(sock)
            sock.sendall(_SSH_CLIENT_BANNER)
            match = _SSH_BANNER.match(banner)
            if not match:
                raise ScanError(ErrorCode.PROTOCOL_ERROR, "malformed SSH banner")
            proto_version = match.group(1)
            if proto_version not in ("2.0", "1.99"):
                lists: Optional[Dict[str, List[str]]] = None
            else:
                lists = _read_kexinit(sock)
    except ScanError as err:
        result.add_error(err.code, err.message)
        result.metadata["reachable"] = err.code not in (
            ErrorCode.DNS_FAILURE, ErrorCode.CONNECTION_REFUSED, ErrorCode.UNREACHABLE)
        return result
    except OSError as exc:
        err = _classify_os_error(exc, host_s, port_i)
        result.add_error(err.code, err.message)
        result.metadata["reachable"] = False
        return result

    ip = _ip_of(info)
    asset = make_asset_id(host_s, port_i, "ssh")
    stamp = utc_now_iso()
    protocol = f"SSH-{proto_version}"
    software = match.group(2)

    def finding(algorithm: str, category: str, source: str, **kw: Any) -> Finding:
        return Finding(asset, host_s, ip, port_i, "ssh", protocol, algorithm, category, source,
                       result.scan_id, stamp, **kw)

    result.metadata["reachable"] = True
    result.metadata["ssh"] = {"protocol_version": proto_version, "software": safe_for_log(software, 80)}
    result.add_finding(finding(protocol, "protocol", "ssh-banner",
                               details={"software": safe_for_log(software, 80)}))
    if lists is None:
        result.metadata["ssh"]["limitation"] = "SSH 1.x: algorithms are not enumerable"
        result.add_error(ErrorCode.PROTOCOL_ERROR, "SSH protocol 1.x detected; algorithms not enumerated")
        return result

    extensions = [a for a in lists["kex_algorithms"] if _SSH_PSEUDO.match(a)]
    result.metadata["ssh"]["extensions"] = extensions
    groups = (
        ("key-exchange", "kex_algorithms", None),
        ("host-key", "server_host_key_algorithms", None),
        ("encryption", "encryption_algorithms_client_to_server", "encryption_algorithms_server_to_client"),
        ("mac", "mac_algorithms_client_to_server", "mac_algorithms_server_to_client"),
        ("compression", "compression_algorithms_client_to_server", "compression_algorithms_server_to_client"),
    )
    for category, first, second in groups:
        directions: Dict[str, List[str]] = {}
        for key in (first, second):
            if key is None:
                continue
            label = "client_to_server" if key.endswith("client_to_server") else "server_to_client"
            for algo in lists[key]:
                directions.setdefault(algo, []).append(label)
        if second is None:
            directions = {a: [] for a in lists[first] if not _SSH_PSEUDO.match(a)}
        for algo, dirs in directions.items():
            details = {"directions": dirs} if dirs else {}
            result.add_finding(finding(algo, category, "ssh-kexinit", details=details))
    return result


# --------------------------------------------------------------------------- #
# Orchestration
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Target:
    host: str
    port: int
    service: str


class Scanner:
    """Runs authorized scans and aggregates deduplicated results."""

    def __init__(self, policy: AuthorizationPolicy, *, timeout: float = DEFAULT_TIMEOUT,
                 enumerate_ciphers: bool = False, scan_id: Optional[str] = None) -> None:
        self.policy = policy
        self.timeout = validate_timeout(timeout)
        self.enumerate_ciphers = enumerate_ciphers
        self.scan_id = scan_id or new_scan_id()

    def run(self, targets: Sequence[Target]) -> ScanReport:
        if len(targets) > MAX_TARGETS:
            raise ValidationError(f"too many targets (max {MAX_TARGETS})")
        report = ScanReport(self.scan_id)
        seen = set()
        for target in targets:
            label = safe_for_log(f"{target.host}:{target.port}/{target.service}")
            try:
                host = validate_host(target.host)
                port = validate_port(target.port)
                service = validate_service(target.service)
            except ValidationError as exc:
                report.add_error(label, ErrorCode.INVALID_INPUT, str(exc))
                continue
            key = (host, port, service)
            if key in seen:
                continue
            seen.add(key)
            if not self.policy.is_allowed(host):
                report.add_error(label, ErrorCode.NOT_AUTHORIZED, "target is not in the authorization list")
                LOGGER.warning("refused unauthorized target %s", label)
                continue
            LOGGER.info("scanning %s", label)
            if service == "tls":
                result = scan_tls(host, port, timeout=self.timeout, scan_id=self.scan_id,
                                  enumerate_ciphers=self.enumerate_ciphers)
            else:
                result = scan_ssh(host, port, timeout=self.timeout, scan_id=self.scan_id)
            report.add_result(result)
        report.finished_at = utc_now_iso()
        return report


# --------------------------------------------------------------------------- #
# Safe external command execution
# --------------------------------------------------------------------------- #
class CommandError(RuntimeError):
    """External command could not be run safely or failed to start."""


class CommandTimeout(CommandError):
    """External command exceeded its timeout and was killed."""


@dataclass
class CommandResult:
    args: Tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    truncated: bool = False


def run_command(args: Sequence[str], *, allowed_executables: Iterable[str], timeout: float = 30.0,
                max_output: int = 1_000_000) -> CommandResult:
    """Run an external program safely. Use this instead of any ``shell`` based call.

    * ``args`` must be a list/tuple of strings (a single string is rejected),
      so user input stays one literal argument and is never parsed by a shell.
    * The executable's basename must be in ``allowed_executables``.
    * Always ``shell=False``, stdin closed, timeout enforced, minimal environment.
    """
    if isinstance(args, (str, bytes)) or not isinstance(args, (list, tuple)) or not args:
        raise CommandError("args must be a non-empty list of strings")
    if not all(isinstance(a, str) and "\x00" not in a for a in args):
        raise CommandError("all arguments must be strings without NUL bytes")
    allowed = set(allowed_executables)
    if not allowed:
        raise CommandError("an executable allow-list is required")
    if os.path.basename(args[0]) not in allowed:
        raise CommandError(f"executable not allowed: {safe_for_log(os.path.basename(args[0]))}")
    timeout = validate_timeout(timeout)
    env = {"PATH": os.environ.get("PATH", ""), "LANG": "C", "LC_ALL": "C"}
    try:
        proc = subprocess.run(list(args), capture_output=True, text=True, errors="replace",
                              timeout=timeout, shell=False, stdin=subprocess.DEVNULL, env=env,
                              check=False)
    except subprocess.TimeoutExpired as exc:
        raise CommandTimeout(f"command timed out after {timeout:g}s") from exc
    except (FileNotFoundError, PermissionError, OSError) as exc:
        raise CommandError(f"command could not be started: {type(exc).__name__}") from exc
    out, err = proc.stdout or "", proc.stderr or ""
    truncated = len(out) > max_output or len(err) > max_output
    LOGGER.debug("command %s exited with %s", safe_for_log(os.path.basename(args[0])), proc.returncode)
    return CommandResult(tuple(args), proc.returncode, out[:max_output], err[:max_output], truncated)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="QuantaShield authorized TLS/SSH scanner. Only authorized targets are scanned.")
    parser.add_argument("--authorize", action="append", required=True, metavar="HOST_OR_CIDR",
                        help="explicitly authorized host/IP/CIDR (repeatable, CIDR no broader than /24)")
    parser.add_argument("--tls", action="append", default=[], metavar="HOST[:PORT]")
    parser.add_argument("--ssh", action="append", default=[], metavar="HOST[:PORT]")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--enumerate-ciphers", action="store_true",
                        help="probe each cipher for TLS<=1.2 (more connections)")
    parser.add_argument("--output", help="write JSON report to this file instead of stdout")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        policy = AuthorizationPolicy(args.authorize)
        targets = [Target(*parse_target(s, 443), "tls") for s in args.tls]
        targets += [Target(*parse_target(s, 22), "ssh") for s in args.ssh]
        if not targets:
            raise ValidationError("provide at least one --tls or --ssh target")
        report = Scanner(policy, timeout=args.timeout,
                         enumerate_ciphers=args.enumerate_ciphers).run(targets)
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    payload = json.dumps(report.to_dict(), indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(payload + "\n")
    else:
        print(payload)
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
