# VECTOR-Score reference

VECTOR-Score reads any CycloneDX 1.6 CBOM JSON file, classifies each cryptographic algorithm component by its quantum risk posture, annotates the CBOM with `pqcmat:`-namespaced properties, and produces a Markdown risk report.

## Prerequisites

- Python 3.11 or later (the VECTOR images use 3.12)
- PyYAML (included in the Poetry dependencies at the project root)

VECTOR-Score does not require CodeQL, testssl.sh, or ZGrab2. Besides the VECTOR containers (`./vector.sh cli score ...` or `vector score ...` in the Dev Container), it can run on any machine where the project is installed with `poetry install`, against any valid CycloneDX CBOM.

## Invocation

```bash
# Minimal invocation — output files written next to the input file
vector score /path/to/cbom.json

# Specify output paths explicitly
vector score cbom.json --output cbom_scored.json --report risk_report.md

# Score only (suppress report generation)
vector score cbom.json --no-report
```

| Argument | Required | Default | Description |
|----------|----------|---------|-------------|
| `cbom` | yes | — | Path to a CycloneDX 1.6 CBOM JSON file |
| `--output` | no | `<stem>_scored.json` | Path for the annotated output CBOM |
| `--report` | no | `<stem>_risk_report.md` | Path for the Markdown risk report |
| `--no-report` | no | — | Skip report generation; write annotated CBOM only |

## Output files

### Annotated CBOM

A deep copy of the input CBOM with `pqcmat:`-namespaced properties appended to every algorithm component (`cryptoProperties.assetType == "algorithm"`). The input file is never modified.

Added properties on each algorithm component:

| Property name | Example value |
|---------------|---------------|
| `pqcmat:risk-classification` | `quantum-vulnerable` |
| `pqcmat:risk-score` | `high` |
| `pqcmat:rationale` | `RSA relies on the hardness of integer factorisation…` |
| `pqcmat:recommended-migration` | `ML-KEM-768 (NIST FIPS 203) for key encapsulation` |
| `pqcmat:reference` | `NIST FIPS 203` (repeated entry per reference) |
| `pqcmat:component-of` | `X25519MLKEM768` — only on the post-quantum part of a hybrid key exchange, naming the hybrid it belongs to |

When a hybrid key exchange (e.g. `X25519MLKEM768`) is listed with its parts, the post-quantum KEM part (e.g. `MLKEM768`) takes the hybrid's classification and risk score and gets `pqcmat:component-of`, so it is not reported as a separate standalone finding. Components without a usable name (empty or `none`) are left unannotated.

Two properties are also added to `metadata.properties`:

| Property name | Description |
|---------------|-------------|
| `pqcmat:scored-at` | ISO 8601 UTC timestamp of the scoring run |
| `pqcmat:scorer-version` | VECTOR-Score release version (e.g. `0.1`) |

### Risk report

A Markdown file containing:

1. Header — target application name, timestamp, scorer version, total algorithm count.
2. Summary table — counts grouped by risk classification with the associated risk score level.
3. Per-classification finding tables — algorithm name, primitive type, key size (if present), rationale, recommended migration target, and source code locations (for VECTOR-Code findings). Post-quantum parts of hybrids (`pqcmat:component-of`) are counted under their hybrid, not listed separately.
4. Normative references — links to NIST FIPS 203/204/205, BSI TR-02102-1, ANSSI, SP 800-131A Rev.2.

## Risk classifications

VECTOR-Score assigns one of six classifications to each algorithm component.

| Classification | Risk score | Description |
|---------------|------------|-------------|
| `quantum-vulnerable` | High | Relies on integer factorization or discrete logarithm problems that are broken by Shor's algorithm on a cryptographically relevant quantum computer (CRQC). Includes RSA, ECDH/ECDHE, DHE, ECDSA, EdDSA, X25519/X448, NIST P-curves, Brainpool curves, secp256k1, SRP, SM2 and GOST R 34.10-2001/2012. Immediate migration planning required. |
| `classically-deprecated` | High (Medium for HMAC-SHA1 and `diffie-hellman-group14-sha1`) | Broken, retired or being retired for classical reasons, independent of quantum threats. Includes RC4, DES, 3DES, MD5, SHA-1, HMAC-MD5, HMAC-SHA1, IDEA, Blowfish, CAST5, DSA (FIPS 186-5), RSA/DH keys below 2048 bits, RSA PKCS#1 v1.5 key transport, ECB mode, legacy SSH algorithms, NULL ciphers, and EXPORT suites. Remove immediately (medium: plan replacement before SHA-1 is retired in 2030). |
| `non-hybrid` | Medium | NIST-standardized or NIST-candidate post-quantum algorithms that are not used in hybrid combinations. Includes ML-KEM (FIPS 203), ML-DSA (FIPS 204), SLH-DSA (FIPS 205), LMS/XMSS (SP 800-208), FN-DSA, HQC, FrodoKEM, Classic McEliece, and pre-standard or non-selected schemes such as CRYSTALS-Kyber, sntrup761, NTRU. The recommended migration is a hybrid combination with a classical algorithm, in line with BSI and ANSSI guidance; standalone use can suit constrained environments (embedded devices, IoT), being aware that PQC algorithms are still young and vulnerabilities might be discovered. |
| `hybrid` | Low (Medium for retired pre-standard experiments) | Combinations of a classical with a post-quantum cryptographic algorithms (e.g. X25519MLKEM768, SecP256r1MLKEM768, mlkem768x25519-sha256). Recommended for a smooth transition, maintaining interoperability and providing security relying on both, battle-tested classical algorithms and PQC algorithms. Current hybrids require no migration. Retired experiments (CECPQ1/2, X25519Kyber768Draft00) are rated medium and should move to X25519MLKEM768. |
| `quantum-safe` | None (Low for lower-strength or non-approved algorithms) | Symmetric and hash algorithms not practically threatened by quantum computers: Grover's algorithm gives at most a quadratic speed-up for key search, and its poor parallelisation makes real attacks far more expensive. Includes AES-128/192/256, Camellia, ARIA, ChaCha20-Poly1305, SHA-256/384/512, SHA-3, HMAC-SHA-256+. No migration required. Rated low: SHA-224 family (to be retired after 2030), SEED, SM3, SM4, Streebog and plain PSK. |
| `unknown` | High | Algorithm name did not match any catalog entry, or cannot be classified from its name alone (e.g. a bare `HMAC` or `KRB5`). Manual review required. |

## Data-driven catalog

The classification rules are stored in `tor/vector_score/data/algorithm-risk-catalog.yaml`. Each entry maps algorithm name patterns (exact strings or Python regular expressions) and optional key-size ranges (applied only when the component reports a numeric key size) to a classification, risk score, rationale, migration recommendation, and normative references. Extending coverage requires only editing the YAML file — no code changes are needed.

## Normative references

- NIST FIPS 203 — ML-KEM (Module-Lattice-Based Key-Encapsulation Mechanism Standard)
- NIST FIPS 204 — ML-DSA (Module-Lattice-Based Digital Signature Standard)
- NIST FIPS 205 — SLH-DSA (Stateless Hash-Based Digital Signature Standard)
- NIST SP 800-131A Rev.2 — Transitioning the Use of Cryptographic Algorithms and Key Lengths
- NIST IR 8547 — Transition to Post-Quantum Cryptography Standards (2026)
- NIST SP 800-208 — Recommendation for Stateful Hash-Based Signature Schemes
- BSI TR-02102-1 — Cryptographic Mechanisms: Recommendations and Key Lengths (2026-01)
- ANSSI — Recommandations de sécurité relatives aux mécanismes cryptographiques (2021)

## Integration with VECTOR-Code and VECTOR-Network

VECTOR-Score is compatible with CBOM output from both VECTOR-Code and VECTOR-Network, which both use the CycloneDX 1.6 component type `cryptographic-asset`. It also accepts un-normalised cryptobom-forge output (component type `crypto-asset`, `algorithmProperties.variant`, `detectionContext` source locations).

Typical pipeline:

```
VECTOR-Code / VECTOR-Network
        │
        ▼  <name>.json  (e.g. crypto-combined-cbom.json, github.com_ssh_cbom.json)
  VECTOR-Score
        │
        ├── <name>_scored.json       (annotated CBOM)
        └── <name>_risk_report.md
```
