"""
Tests for algorithm_classifier.py — quantum risk classification logic.

Covers TCS-011 (quantum-vulnerable classification) and TCS-012 (non-hybrid classification),
plus additional cases for quantum-safe, classically-deprecated, and unknown.
"""

from vector_score.algorithm_classifier import classify, RiskClassification


class TestAlgorithmClassifier:
    # ── TCS-011: quantum-vulnerable algorithms ──────────────────────────────────

    def test_rsa_is_quantum_vulnerable(self):
        """TCS-011 step 2: RSA classified as quantum-vulnerable."""
        result = classify("RSA", "pke", None)
        assert result.classification == "quantum-vulnerable"
        assert result.risk_score == "high"

    def test_ecdhe_is_quantum_vulnerable(self):
        """TCS-011 step 3: ECDHE classified as quantum-vulnerable."""
        result = classify("ECDHE", "key-agree", None)
        assert result.classification == "quantum-vulnerable"
        assert result.risk_score == "high"

    def test_dhe_is_quantum_vulnerable(self):
        """TCS-011 step 4: DHE classified as quantum-vulnerable."""
        result = classify("DHE", "key-agree", None)
        assert result.classification == "quantum-vulnerable"
        assert result.risk_score == "high"

    def test_ecdsa_is_quantum_vulnerable(self):
        """TCS-011 step 5: ECDSA classified as quantum-vulnerable."""
        result = classify("ECDSA", "signature", None)
        assert result.classification == "quantum-vulnerable"
        assert result.risk_score == "high"

    def test_dsa_is_classically_deprecated(self):
        """DSA is no longer approved for signature generation (FIPS 186-5)."""
        for name in ("DSA", "DSS", "DSA-2048"):
            result = classify(name, "signature", None)
            assert result.classification == "classically-deprecated", name
            assert result.risk_score == "high", name

    def test_x25519_is_quantum_vulnerable(self):
        result = classify("X25519", "key-agree", None)
        assert result.classification == "quantum-vulnerable"
        assert result.risk_score == "high"

    def test_ecdh_variants_are_quantum_vulnerable(self):
        for name in ["ECDH", "ECDH/RSA", "ECDH/ECDSA"]:
            result = classify(name, "key-agree", None)
            assert result.classification == "quantum-vulnerable", f"Expected quantum-vulnerable for {name}"

    def test_ffdhe2048_is_quantum_vulnerable(self):
        result = classify("ffdhe2048", "dh", None)
        assert result.classification == "quantum-vulnerable"

    def test_ec_certificate_keys_are_quantum_vulnerable(self):
        for name in ("EC-256", "EC-384"):
            result = classify(name, "ecc", None)
            assert result.classification == "quantum-vulnerable", name

    def test_ecdsa_with_sha2_is_quantum_vulnerable(self):
        for name in ("ECDSA+SHA256", "ECDSA+SHA384", "ECDSA-SHA256"):
            result = classify(name, "signature", None)
            assert result.classification == "quantum-vulnerable", name

    # ── TCS-012: non-hybrid algorithms ─────────────────────────────────────────

    def test_mlkem768_is_non_hybrid(self):
        """TCS-012 step 2: ML-KEM-768 classified as non-hybrid."""
        result = classify("ML-KEM-768", "kem", None)
        assert result.classification == "non-hybrid"
        assert result.risk_score == "medium"

    def test_mlkem1024_is_non_hybrid(self):
        """TCS-012 step 3: ML-KEM-1024 classified as non-hybrid."""
        result = classify("ML-KEM-1024", "kem", None)
        assert result.classification == "non-hybrid"
        assert result.risk_score == "medium"

    def test_mldsa65_is_non_hybrid(self):
        """TCS-012 step 4: ML-DSA-65 classified as non-hybrid."""
        result = classify("ML-DSA-65", "signature", None)
        assert result.classification == "non-hybrid"
        assert result.risk_score == "medium"

    def test_slhdsa_is_non_hybrid(self):
        """TCS-012 step 5: SLH-DSA classified as non-hybrid."""
        result = classify("SLH-DSA", "signature", None)
        assert result.classification == "non-hybrid"
        assert result.risk_score == "medium"

    def test_mlkem512_is_non_hybrid(self):
        result = classify("ML-KEM-512", "kem", None)
        assert result.classification == "non-hybrid"

    def test_crystals_kyber_is_non_hybrid(self):
        result = classify("CRYSTALS-Kyber-768", "kem", None)
        assert result.classification == "non-hybrid"

    def test_sntrup761_is_non_hybrid(self):
        result = classify("sntrup761", "kem", None)
        assert result.classification == "non-hybrid"

    def test_hmac_sha1_and_hmac_md5_are_classically_deprecated(self):
        result = classify("HMAC-SHA1", "mac", None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "medium"
        result = classify("HMAC-MD5", "mac", None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "high"

    def test_etm_hmac_is_classified_like_plain_hmac(self):
        for plain in ("hmac-sha1", "hmac-md5"):
            etm = classify(f"{plain}-etm@openssh.com", "mac", None)
            assert etm.classification == classify(plain, "mac", None).classification, plain
            assert etm.classification != "unknown", plain

    # ── Quantum-safe algorithms ─────────────────────────────────────────────────

    def test_aes256_gcm_is_quantum_safe(self):
        result = classify("AES-256-GCM", "block-cipher", "256")
        assert result.classification == "quantum-safe"
        assert result.risk_score == "none"

    def test_aes128_is_quantum_safe(self):
        result = classify("AES-128-GCM", "block-cipher", "128")
        assert result.classification == "quantum-safe"
        assert result.risk_score == "none"

    def test_sha256_is_quantum_safe(self):
        result = classify("SHA-256", "hash", "256")
        assert result.classification == "quantum-safe"
        assert result.risk_score == "none"

    def test_sha384_is_quantum_safe(self):
        result = classify("SHA-384", "hash", "384")
        assert result.classification == "quantum-safe"

    def test_sha512_is_quantum_safe(self):
        result = classify("SHA-512", "hash", "512")
        assert result.classification == "quantum-safe"

    def test_chacha20_poly1305_is_quantum_safe(self):
        result = classify("ChaCha20-Poly1305", "ae", None)
        assert result.classification == "quantum-safe"

    def test_aes_rationale_matches_key_size(self):
        """AES names without a key size parameter must not get the AES-256 rationale."""
        for name, size, expected in (("AES-128-CBC", None, "AES-128"), ("AES-192-GCM", None, "AES-192"),
                                     ("AES-256-GCM", None, "AES-256"), ("AES", "192", "AES-192"),
                                     ("AES-GCM", "128", "AES-128"), ("aes256-gcm@openssh.com", None, "AES-256")):
            result = classify(name, "block-cipher", size)
            assert result.classification == "quantum-safe", name
            assert result.rationale.startswith(expected), (name, size)
        assert "unreported key size" in classify("AES", "block-cipher", None).rationale

    def test_lower_strength_or_non_approved_symmetric_algorithms_are_low_risk(self):
        for name in ("SEED-128-CBC", "SM4-GCM", "SHA-224", "SHA-512/224", "SHA3-224", "HMAC-SHA224",
                     "Streebog-256", "SM3", "PSK"):
            result = classify(name, None, None)
            assert result.classification == "quantum-safe", name
            assert result.risk_score == "low", name

    def test_additional_classical_curves_are_quantum_vulnerable(self):
        for name in ("brainpoolP256r1", "brainpoolP384r1", "secp256k1", "P-256", "SM2", "GOST-2001", "GOST",
                     "SRP", "ECDHE-PSK", "DHE-PSK"):
            assert classify(name, None, None).classification == "quantum-vulnerable", name

    def test_camellia_aria_and_ccm8_are_quantum_safe(self):
        for name, size in (("Camellia-128-CBC", "128"), ("Camellia-256-CBC", "256"),
                           ("ARIA-256-GCM", "256"), ("AES-128-CCM-8", "128")):
            result = classify(name, "block-cipher", size)
            assert result.classification == "quantum-safe", name

    # ── Classically deprecated algorithms ──────────────────────────────────────

    def test_rc4_is_classically_deprecated(self):
        result = classify("RC4", "stream-cipher", None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "high"

    def test_des_is_classically_deprecated(self):
        result = classify("DES", "block-cipher", None)
        assert result.classification == "classically-deprecated"

    def test_md5_is_classically_deprecated(self):
        result = classify("MD5", "hash", None)
        assert result.classification == "classically-deprecated"

    def test_null_cipher_is_classically_deprecated(self):
        result = classify("NULL", None, None)
        assert result.classification == "classically-deprecated"

    def test_sha1_is_classically_deprecated(self):
        result = classify("SHA-1", "hash", None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "high"

    def test_3des_is_classically_deprecated(self):
        result = classify("3DES-EDE", "block-cipher", None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "high"

    def test_ciphers_with_key_size_are_classically_deprecated(self):
        for name, size in (("3DES-EDE-168-CBC", "168"), ("DES-56-CBC", "56"), ("RC2-40-CBC", "40"),
                           ("IDEA-128-CBC", "128")):
            result = classify(name, "block-cipher", size)
            assert result.classification == "classically-deprecated", name

    def test_sha1_and_md5_signature_algorithms_are_classically_deprecated(self):
        for name in ("RSA+SHA1", "ECDSA+SHA1", "DSA+SHA1", "RSA+MD5"):
            result = classify(name, "signature", None)
            assert result.classification == "classically-deprecated", name

    def test_sha1_and_md5_certificate_signatures_are_classically_deprecated(self):
        for name in ("SHA1-RSA", "ECDSA-SHA1", "DSA-SHA1", "MD5-RSA"):
            result = classify(name, "signature", None)
            assert result.classification == "classically-deprecated", name

    def test_rsa_and_dh_keys_below_2048_bits_are_classically_deprecated(self):
        for name, size in (("RSA-1024", "1024 bits"), ("RSA-KeyTransport-512", "512"),
                           ("DHE-1024", "1024"), ("DH-custom-512", "512"), ("DH-custom-1024", "1024"),
                           ("RSA-1536", None), ("DH-1536", None), ("DH-group-1536", None)):
            result = classify(name, None, size)
            assert result.classification == "classically-deprecated", name
        for name, size in (("RSA-2048", "2048 bits"), ("DHE-2048", "2048"), ("DH-custom-2048", "2048")):
            result = classify(name, None, size)
            assert result.classification == "quantum-vulnerable", name

    def test_weak_key_size_from_parameter_set_identifier(self):
        """A key size below 2048 bits is detected even when it is not part of the name."""
        for name, size in (("RSA", "1024"), ("RSA", "1024 bits"), ("DHE", "1536")):
            assert classify(name, None, size).classification == "classically-deprecated", (name, size)
        for name, size in (("RSA", "2048"), ("RSA", None), ("DHE", "3072"), ("DHE", None)):
            assert classify(name, None, size).classification == "quantum-vulnerable", (name, size)

    def test_rsa_pkcs1v15_key_transport_is_classically_deprecated(self):
        for name, size in (("RSA-KeyTransport", None), ("RSA-KeyTransport-2048", "2048"),
                           ("RSA-PSK", None), ("RSAES-PKCS1-v1_5", None)):
            result = classify(name, "pke", size)
            assert result.classification == "classically-deprecated", name
            assert result.risk_score == "high", name
        assert classify("RSA-OAEP-3072", "pke", None).classification == "quantum-vulnerable"

    def test_ecb_mode_is_classically_deprecated(self):
        for name in ("AES-ECB", "AES-128-ECB", "TRIPLEDES-ECB"):
            result = classify(name, "block-cipher", None)
            assert result.classification == "classically-deprecated", name
        assert classify("AES-GCM", "block-cipher", None).classification == "quantum-safe"

    def test_legacy_ssh_algorithms_are_classically_deprecated(self):
        for name in ("ssh-dss", "ssh-rsa", "DH-group-1024", "diffie-hellman-group1-sha1",
                     "diffie-hellman-group-exchange-sha1"):
            result = classify(name, None, None)
            assert result.classification == "classically-deprecated", name
            assert result.risk_score == "high", name
        result = classify("diffie-hellman-group14-sha1", None, None)
        assert result.classification == "classically-deprecated"
        assert result.risk_score == "medium"
        for name in ("rsa-sha2-256", "rsa-sha2-512", "diffie-hellman-group14-sha256", "DH-group-2048"):
            result = classify(name, None, None)
            assert result.classification == "quantum-vulnerable", name

    def test_export_cipher_suites_are_classically_deprecated(self):
        for name in ("EXPORT", "EXP-RC4-MD5", "EXP-DES-CBC-SHA", "EXP1024-DES-CBC-SHA", "EXPORT-RC4-40"):
            assert classify(name, None, None).classification == "classically-deprecated", name

    def test_rsa_ecb_is_not_reported_as_ecb_mode(self):
        """Java's RSA/ECB transformation does not use ECB mode."""
        assert classify("RSA-ECB", "pke", None).classification == "quantum-vulnerable"
        for name in ("AES-256-ECB", "DES-EDE3-ECB"):
            assert classify(name, "block-cipher", None).classification == "classically-deprecated", name

    def test_legacy_name_variants_are_classically_deprecated(self):
        for name in ("DES-EDE3-CBC", "sha1WithRSAEncryption", "ecdsa-with-SHA1", "md5WithRSAEncryption",
                     "hmac-md5-etm@openssh.com", "arcfour256"):
            assert classify(name, None, None).classification == "classically-deprecated", name

    def test_64_bit_block_ciphers_are_classically_deprecated(self):
        for name in ("Blowfish", "CAST5-CBC", "cast128-cbc", "GOST-28147", "GOST-28147-IMIT"):
            result = classify(name, "block-cipher", None)
            assert result.classification == "classically-deprecated", name
            assert result.risk_score == "high", name

    # ── Hybrid algorithms ───────────────────────────────────────────────────────

    def test_x25519mlkem768_is_hybrid(self):
        result = classify("X25519MLKEM768", None, None)
        assert result.classification == "hybrid"
        assert result.risk_score == "low"

    def test_secp256r1mlkem768_is_hybrid(self):
        result = classify("SecP256r1MLKEM768", None, None)
        assert result.classification == "hybrid"
        assert result.risk_score == "low"

    def test_ssh_hybrid_key_exchange_is_hybrid(self):
        for name in ("sntrup761x25519-sha512", "sntrup761x25519-sha512@openssh.com", "mlkem768x25519-sha256"):
            result = classify(name, None, None)
            assert result.classification == "hybrid", name
            assert result.risk_score == "low", name

    def test_hybrid_needs_no_migration(self):
        assert classify("X25519MLKEM768", None, None).recommended_migration.startswith("No migration required")

    def test_retired_hybrid_experiments_are_medium_risk(self):
        for name in ("X25519Kyber768Draft00", "X25519Kyber512Draft00", "CECPQ1", "CECPQ2"):
            result = classify(name, None, None)
            assert result.classification == "hybrid", name
            assert result.risk_score == "medium", name
            assert "X25519MLKEM768" in result.recommended_migration, name

    # ── Additional post-quantum algorithms ──────────────────────────────────────

    def test_mlkem512_has_its_own_entry(self):
        result = classify("ML-KEM-512", "kem", None)
        assert result.risk_score == "medium"
        assert "Category 1" in result.rationale

    def test_standalone_pqc_recommends_hybrid(self):
        for name in ("ML-KEM-768", "ML-DSA-65", "SLH-DSA", "LMS", "XMSS"):
            migration = classify(name, None, None).recommended_migration
            assert "hybrid" in migration.lower(), name
            assert not migration.startswith("No migration required"), name

    def test_additional_pqc_algorithms_are_non_hybrid(self):
        for name in ("FrodoKEM-976", "FrodoKEM-1344", "Classic-McEliece-6688128f", "HQC-128",
                     "LMS_SHA256_M32_H10", "XMSS-SHA2_10_256", "FN-DSA-512", "NTRU-HPS-2048-509"):
            result = classify(name, None, None)
            assert result.classification == "non-hybrid", name
            assert result.risk_score == "medium", name

    # ── Unknown algorithm ───────────────────────────────────────────────────────

    def test_unknown_algorithm_returns_unknown(self):
        result = classify("SuperQuantumAlgo9000", None, None)
        assert result.classification == "unknown"

    def test_empty_name_returns_unknown(self):
        result = classify("", None, None)
        assert result.classification == "unknown"

    def test_bare_hmac_is_unknown(self):
        """The hash function cannot be inferred from a bare HMAC name."""
        assert classify("HMAC", "mac", None).classification == "unknown"

    def test_krb5_is_unknown_with_specific_guidance(self):
        result = classify("KRB5", "key-agree", None)
        assert result.classification == "unknown"
        assert "Kerberos" in result.rationale

    def test_primitive_fallbacks(self):
        for primitive in ("signature", "pke", "key-agree", "kem"):
            result = classify("UnlistedAlgorithm", primitive, None)
            assert result.classification == "unknown", primitive
            assert result.risk_score == "high", primitive
            assert result.references, primitive
        assert classify("UnlistedAlgorithm", "hash", None).references == []

    # ── Return type ─────────────────────────────────────────────────────────────

    def test_returns_risk_classification_dataclass(self):
        result = classify("RSA", "pke", None)
        assert isinstance(result, RiskClassification)
        assert result.classification
        assert result.risk_score
        assert result.rationale
        assert result.recommended_migration
        assert isinstance(result.references, list)

    def test_references_is_non_empty_for_known_algorithm(self):
        result = classify("RSA", "pke", None)
        assert len(result.references) > 0
