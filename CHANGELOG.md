# 0.6.0 (2026-12-02)

## Added

- Risk catalog coverage for algorithms that were previously reported as unknown, and for weak or legacy algorithms that were not flagged:
    - Weak or legacy algorithms: RSA/DH keys below 2048 bits, RSA PKCS#1 v1.5 key transport, ECB mode, legacy SSH algorithms, Blowfish, CAST5
    - Classical public-key algorithms: Brainpool curves, secp256k1, SRP, ECDHE-PSK
    - Post-quantum algorithms: FrodoKEM, Classic McEliece, HQC, LMS/HSS, XMSS/XMSS^MT, NTRU-HPS/HRSS, a separate entry for ML-KEM-512 (NIST Category 1), and the SSH hybrids `mlkem768nistp256-sha256` and `mlkem1024nistp384-sha384`
    - Regional algorithms emitted by VECTOR-Network: GOST (28147-89, R 34.10, R 34.11, Streebog), SM2, SM3, SM4 and Kerberos (KRB5) cipher suites
    - Common name variants such as `DES-EDE3-CBC`, `sha1WithRSAEncryption`, `ecdsa-with-SHA1`, `md5WithRSAEncryption`, `SHA-512/256` and `P-256`
- Fallback classifications for unrecognised signature, public-key encryption and key-agreement algorithms, with guidance specific to the primitive (previously only unrecognised KEMs had one)
- Unit tests for the risk classification, scoring and TLS conversion fixes, including regression tests for every catalog correction in this release

## Modified

- Hash algorithms included in a TLS cipher suite are reported now as HMAC instead of as a plain hash (e.g., HMAC-SHA1 instead of SHA1)
- The post-quantum part of a hybrid key exchange is no longer shown as a separate finding in the risk report, the CBOM explorer and the results chart
- Risk catalog reclassifications:
    - HMAC-SHA1 is rated medium risk instead of high (still secure as a MAC, but SHA-1 is retired by 2030); HMAC-MD5 remains high risk
    - DSA is classified as `classically-deprecated` instead of `quantum-vulnerable`, as FIPS 186-5 no longer approves it for signature generation
    - RSA key transport with PKCS#1 v1.5 padding (TLS static-RSA and RSA_PSK key exchange) is classified as `classically-deprecated` instead of `quantum-vulnerable`
    - SEED is classified as `quantum-safe` with low risk instead of `classically-deprecated` (sound cipher, but not NIST/BSI approved)
    - SHA-224, SHA-512/224 and SHA3-224 are rated low risk instead of none (NIST plans to disallow 224-bit hashes after 2030)
    - `diffie-hellman-group14-sha1` is rated medium risk instead of high, in line with RFC 9142
    - The retired pre-standard hybrids CECPQ1, CECPQ2 and X25519Kyber768Draft00/X25519Kyber512Draft00 are rated medium risk instead of low, with migration to X25519MLKEM768
- Hybrid configurations are recommended as the target during the PQC transition (as by BSI and ANSSI): hybrid key exchanges require no migration, and all standalone post-quantum algorithms recommend a hybrid combination instead of "no migration required" — key exchange (ML-KEM, FrodoKEM) and signatures, including the hash-based SLH-DSA and LMS/XMSS (composite signatures)
- Risk catalog entries with key-size bounds only apply when the component reports a numeric key size (e.g. `2048` or `2048 bits`), so weak RSA/DH keys are detected from the key size and not only from the algorithm name
- Risk catalog rationales use one consistent explanation of Grover's algorithm, and references were updated to NIST IR 8547 (final, 2026) and BSI TR-02102-1 v2026-01
- `TCS-011`, `ARC-011` and the VECTOR-Score user manual updated for the new classifications
- Update product presentation website

## Fixed

- Results from consecutive network scans were being compiled cumulatively into the same report, regardless of the target. This bug has been fixed, producing now separate reports per target scanned.
- Several false positives in risk reports, such as SHA-1 and MD5 reported as broken where they are only used as HMAC, descriptive text from scan output reported as unknown algorithms, and Java's `RSA/ECB` transformation reported as ECB mode
- Several false negatives in risk reports, such as SSLv2/SSLv3 cipher suites and common elliptic curves missing, weak signatures and ciphers classified as unknown, EXPORT cipher suite names (e.g. `EXP-RC4-MD5`) not matched, and 1536-bit RSA/DH keys not flagged
- AES components without a key size (e.g. `AES-128-CBC`) were given the AES-256 rationale; a bare `HMAC` was reported as HMAC-SHA1 and is now reported as unknown
- Incorrect statements and references in the risk catalog, among them: SEED described as having a 64-bit block, SHA-224 credited with 128-bit collision resistance, FN-DSA described as published in FIPS 206 (2024), wrong RFCs cited for NULL (RFC 8996), EXPORT (RFC 7568) and hybrid (RFC 9420) cipher suites, quantum-related claims attributed to NIST SP 800-131A Rev.2, and unverified BSI endorsements of ChaCha20-Poly1305, BLAKE2 and NTRU
- `ARC-011` stated that VECTOR-Score needs only the Python standard library; it now lists PyYAML, which loads the risk catalog


# 0.5.0 (2026-10-17)

## Added

- In the VECTOR GUI, support for scanning code from a Github URL and stopping active scans from the scan details page.
- Test cases and validation test reports for Web GUI source input file and stopping the scan.

## Modified

- The GUI now allows selecting an input file (from the GUI's endpoint) for VECTOR Code via a file explorer
- Docker images were upgraded to Python 3.12 (`python:3.12-slim-trixie`) and made smaller and faster to rebuild: the Go toolchain is no longer shipped (only the zgrab2 binary, now at `/usr/local/bin/zgrab2`), the CodeQL CLI is pinned and checksum-verified, and source code changes no longer rebuild the external tools; OpenSSL C headers are included in the images to enable dependency resolution by CodeQL
- `.dockerignore` now excludes `.git`, CI and editor configuration, `docs/`, and `output/` from the build context
- cryptobom-forge is installed in the container from the new `cryptobom-requirements.txt`, shared by `Dockerfile` and `dev.Dockerfile`. It pins the wheel with its SHA-256, the cyclonedx-python-lib fork at a commit, and all other dependencies at exact versions
- VECTOR-Code scans are faster: the CodeQL crypto inventory queries are precompiled when the Docker images are built instead of being compiled on every scan
- The user manual and technical documentation have been updated as per this release

## Fixed
- TOR's image build was failing due to external updates to the CodeQL GitHub repository. The commit-pinning mechanism in `Dockerfile` and `dev.Dockerfile` was changed to account for updates to the dependencies.


# 0.4.0 (2026-07-22)

## Added

- `vector gui [--port PORT]` CLI subcommand to start the web interface directly, enabling `vector.sh` to reach the GUI without overriding the container entry point (SRS-019)
- `vector.sh` runner script at the repository root: builds the standalone image on demand, starts VECTOR in CLI or GUI mode; usage documented in `docs/manual/start.md`
- Standalone VECTOR container (`Dockerfile`) for direct execution on endpoints and embedding into CI/CD pipelines (SRS-018)
- Unit tests for GitHub URL resolution (`tests/test_github_resolver.py`): URL parsing, clone/cleanup lifecycle, explicit error on non-existent repositories
- New requirements: `SRS-018` (standalone container deployment), `SRS-019` (runner script and `vector gui`)
- Test cases and validation test reports
    - (`docs/specs/tcs/TCS-015`) and (`docs/specs/trp/TRP-015`) for the web-based interface
    - (`docs/specs/tcs/TCS-016`) and (`docs/specs/trp/TRP-016`) for the standalone container
    - (`docs/specs/tcs/TCS-017`) and (`docs/specs/trp/TRP-017`) for the runner script
    - (`docs/specs/tcs/TCS-018`) and (`docs/specs/trp/TRP-018`) for Github URL support in VECTOR-Code

## Modified

- Updated Go base image from 1.24 to 1.25 in `Dockerfile` and `dev.Dockerfile`
- Refreshed `README.md`, `tor/README.md`, `docs/manual/start.md`, and `docs/manual/installation.md`: corrected output directory paths, GUI invocation commands, Go version references, and quick-start examples
- Improved GUI failure output: `_extract_failure_reason` now surfaces the last `Error`/`Warning`/`Unexpected error` line with its `Details:` context instead of a generic fallback message

# 0.3.0 (2026-06-24)

## Added

- Dev Container mount of host home directory to `/mnt/host-home`, enabling direct scanning of code on the host machine via `vector code /mnt/host-home/...`
- VECTOR-Code multi-language unified reporting: generates a single consolidated risk report when multiple languages are detected.
- Source code location tracking: the report includes file paths and line numbers of algorithms found in code scanning
- Web Interface: Added Flask-based web interface for submitting VECTOR-Code and VECTOR-Network scans, monitoring progress in real time, and reviewing risk findings (risk report, CBOM explorer, raw output)
- Scanning source code via Github URL is supported in VECTOR Code
- Product presentation page (`docs/website/product-presentation.html`) and release notes page (`docs/website/release-notes.html`) published as standalone HTML artifacts
- Unit tests for CBOM generator (`test_cbom_generator.py`) and risk report validation (`test_risk_report.py`)

## Modified

- Streamlined VECTOR-Score quantum risk classifications from 7 to 6 categories (merged `quantum-weakened` and `post-quantum` into `non-hybrid`)
- Updated documentation, specifications, and tests to reflect the new classification model
- Enhanced algorithm risk catalog with improved regex patterns
- Renamed `tests/content/` to `tests/data/` for clarity

## Fixed

- Unknown algorithms were silently omitted from the risk report; they now appear under the `unknown` classification

# 0.2.0 (2026-05-11)

## Added

- Unified `vector` CLI entry point (`vector/cli.py`) with three subcommands: `vector code`, `vector network`, and `vector score`
- `[tool.poetry.scripts]` entry in `pyproject.toml` registering `vector = "vector.cli:main"`
- `packages` declaration in `pyproject.toml` covering `vector`, `vector_code`, `vector_network`, and `vector_score`
- `run()` function in each module's `main.py` (`vector_code`, `vector_network`, `vector_score`) so the CLI can call module logic directly without going through `argparse`
- `__init__.py` files for `tor/`, `tor/vector_code/`, and `tor/vector_network/` to make them proper Python packages
- `poetry install` troubleshooting entry and note in `docs/manual/installation.md` and `docs/manual/troubleshooting.md`

## Modified

- Renamed `tor/VECTOR-Code/` to `tor/vector_code/` (Python-valid package name)
- Renamed `tor/VECTOR-Network/` to `tor/vector_network/` (Python-valid package name); `network-scanning.py` renamed to `main.py`
- Renamed `tor/VECTOR-Score/` to `tor/vector_score/` (Python-valid package name)
- Fixed implicit relative imports in `tor/vector_code/main.py` (`from src.*` → `from .src.*`)
- Fixed implicit relative imports in `tor/vector_score/cbom_scorer.py` and `tor/vector_score/main.py` (`from algorithm_classifier` / `from cbom_scorer` / `from report_generator` to dotted relative form)
- Updated test imports in `tests/test_algorithm_classifier.py` and `tests/test_cbom_scorer.py` to use `from vector_score.*` package imports instead of `sys.path.insert`
- Updated all user manual pages (`start.md`, `vector-code.md`, `vector-network.md`, `vector-score.md`, `installation.md`, `troubleshooting.md`) to document the `vector` CLI
- Updated `README.md` and `tor/README.md` quick-start sections to use `vector` CLI commands
- Embedded VECTOR-Code CBOM generation pipeline diagram into `ARC-002` (VECTOR-Code processing component)
- Embedded VECTOR-Network cryptography scanning diagram into `ARC-004` (External analysis tool adapters)
- Corrected swapped diagram filenames under `docs/specs/arc/assets/diagrams/`

## Fixed

- Make the `dev.Dockerfile` cross platform (skip CodeQL CLI if not x64)

# 0.1.0 (2026-05-09)

- Initial release of PQC-MAT providing the VECTOR subsystem