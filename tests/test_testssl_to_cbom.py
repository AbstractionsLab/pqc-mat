"""
Tests for conversion of testssl.sh output to a CBOM (tor/vector_network/testssl_to_cbom.py).
"""

from tor.vector_network.testssl_to_cbom import generate_cbom, parse_testssl_json


def _finding(finding_id: str, finding: str) -> dict:
    return {"id": finding_id, "ip": "host.example/192.0.2.1", "port": "443", "severity": "INFO", "finding": finding}


def _algorithm_components(findings: list) -> list:
    cbom = generate_cbom(parse_testssl_json(findings), "host.example", "443")
    return [
        c for c in cbom["components"]
        if c.get("cryptoProperties", {}).get("assetType") == "algorithm"
    ]


def _algorithms(findings: list) -> set:
    return {
        (c["name"], c["cryptoProperties"]["algorithmProperties"].get("primitive"))
        for c in _algorithm_components(findings)
    }


def _algorithm_names(findings: list) -> set:
    return {c["name"] for c in _algorithm_components(findings)}


class TestTestsslToCbom:

    # ── Cipher-suite decomposition ──────────────────────────────────────────────

    def test_cipher_suite_mac_is_hmac_not_a_plain_hash(self):
        assert _algorithms([
            _finding("cipher-tls1_2_xc013",
                     "xc013   ECDHE-RSA-AES128-SHA   ECDH 256   AES   128   TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA"),
        ]) == {
            ("ECDHE", "key-agree"),
            ("RSA", "signature"),
            ("AES-128-CBC", "block-cipher"),
            ("HMAC-SHA1", "mac"),
        }

    def test_sslv3_cipher_suites_are_included(self):
        assert _algorithms([
            _finding("cipher-ssl3_x0a", "SSLv3   x0a   DES-CBC3-SHA   RSA   3DES   168   TLS_RSA_WITH_3DES_EDE_CBC_SHA"),
        ]) == {
            ("RSA-KeyTransport", "pke"),
            ("3DES-EDE-168-CBC", "block-cipher"),
            ("HMAC-SHA1", "mac"),
        }

    # ── Curves ──────────────────────────────────────────────────────────────────

    def test_testssl_curve_names_are_normalised(self):
        assert _algorithm_names([
            _finding("FS_ECDHE_curves", "prime256v1 secp384r1 X25519 X448"),
        ]) == {"secp256r1", "secp384r1", "x25519", "x448"}

    # ── DH groups ───────────────────────────────────────────────────────────────

    def test_dh_group_description_is_one_dh_group(self):
        assert _algorithms([
            _finding("DH_groups", "nginx/1024-bit MODP group with safe prime modulus"),
        ]) == {("DH-custom-1024", "key-agree")}

    def test_ffdhe_group_list_is_kept_as_named_groups(self):
        assert _algorithms([
            _finding("DH_groups", "ffdhe2048 ffdhe3072"),
        ]) == {("ffdhe2048", "key-agree"), ("ffdhe3072", "key-agree")}