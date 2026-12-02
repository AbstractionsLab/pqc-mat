# TOR - System Concept Document

## Document Overview

This System Concept document describes the TOR project, an automated cryptographic inventory and analysis system designed to assess organizational readiness for post-quantum cryptography (PQC) migration. The system performs comprehensive cryptographic asset discovery across both source code and network infrastructure, generating standardized Cryptographic Bills of Materials (CBOM) for quantum risk assessment.

**Key Objectives:**
- Automated detection of cryptographic algorithms in source code (Python, C, C++)
- Network service analysis for TLS/SSH cipher suite identification
- Quantum risk classification of the resulting inventories, with migration recommendations
- A web interface covering the whole flow, from scan to risk report

# Background

## Organizational Context and CyFORT Project

The TOR project is part of the CyFORT program, an initiative aimed at strengthening cybersecurity resilience of infrastructures against emerging threats.

## The Quantum Threat and the Urgency of PQC Migration

The advent of quantum computers represents a major threat to current cryptography. The "Harvest Now, Decrypt Later" (HNDL) scenario describes an attack where adversaries collect data encrypted today with classical algorithms (RSA, ECDSA, ECDH) with the intention of decrypting it later once sufficiently powerful quantum computers become available.

According to the TNO PQC Migration Handbook [1], experts predict a realistic probability of 25% that cryptographically relevant quantum computers will exist in 10 years, reaching over 60% in 20 years. Shor's algorithm [Sho94] would completely compromise current asymmetric primitives (RSA, ECDH, ECDSA, EdDSA), while Grover's algorithm [Gro96] gives at most a quadratic speed-up for brute-force key search against symmetric algorithms. Because Grover's algorithm parallelises poorly, real attacks remain far more expensive than this suggests, and NIST continues to approve AES-128.

Recommendations from NIST (National Institute of Standards and Technology), Germany's BSI, and France's ANSSI call for organizations to begin their migration to post-quantum cryptography (PQC) now. In August 2024, NIST published the first PQC standards, marking the beginning of a new phase of global migration.

## Need for Comprehensive Cryptographic Inventory

Without a comprehensive cryptographic inventory, organizations cannot assess their quantum attack surface nor effectively plan their transition to quantum-resistant algorithms. As indicated in the TNO Handbook [1], previous cryptographic migrations (e.g., SHA-1 to SHA-256) took more than 5 years even after specifications and implementations were available.

The Cryptographic Bill of Materials (CBOM), based on the CycloneDX standard [3], provides a standardized machine-readable format for inventorying cryptographic assets. The methodological approach presented in "Mapping Quantum Threats: An Engineering Inventory of Cryptographic Dependencies" by Carlos Benitez [2] emphasizes the importance of systematic discovery of cryptographic dependencies in modern infrastructures.


## Reference Documents

The preliminary work and design of TOR are based on the following documents:

1. **"The PQC Migration Handbook"** (2nd Edition, December 2024) - AIVD, CWI, TNO  
   Comprehensive methodological guide for PQC migration in three steps: quantum vulnerability diagnosis, planning, and execution  
   https://publications.tno.nl/publication/34643386/fXcPVHsX/TNO-2024-pqc-en.pdf

2. **"Mapping Quantum Threats: An Engineering Inventory of Cryptographic Dependencies"** - Carlos Benitez  
   Engineering analysis of cryptographic inventory methodologies facing quantum threats  
   https://arxiv.org/pdf/2509.24623v1

3. **CycloneDX CBOM Standard Specifications** (v1.6)  
   OWASP specifications for standardized representation of cryptographic inventories  
   https://github.com/CycloneDX/specification  

4. **CBOMkit Documentation & Source Code**  
   Open-source toolset for CBOM generation, visualization, analysis and quantum risk assessment developed by IBM Research and donated to the Post-Quantum Cryptography Alliance (PQCA)  
   https://github.com/PQCA/cbomkit  
   https://github.com/IBM/CBOM


## TOR Objective

TOR aims to create an automated analysis system to diagnose an organization's cryptographic posture from both network and source code perspectives. The objective is to identify all cryptographic algorithms in use within the analyzed scope (source code repositories and accessible network services), generate inventories compliant with the CBOM standard, and provide quantum risk assessment to prepare for PQC migration.

The system operates on two complementary analysis axes, whose results are scored by a third component:

- **VECTOR-Code** (initially named TOR-Code): Static source code analysis to detect cryptographic primitives in applications:
  - CLOC for language detection
  - CodeQL with queries for cryptographic discovery
  - cryptobom-forge for CBOM generation

- **VECTOR-Network** (initially named TOR-Network): Network service analysis (TLS, SSH) to identify cipher suites and cryptographic configurations using testssl.sh for comprehensive TLS analysis and ZGrab2 for SSH scanning

- **VECTOR-Score**: Quantum risk classification of any CycloneDX CBOM against a catalog based on NIST, BSI and ANSSI guidance

All three are available through the `vector` command line and through **VECTOR-GUI**, a browser-based interface.

# Solution Concept

TOR is designed as a modular system: two analysis components operating independently, a scoring component consuming their output, and a web interface on top of them.

## Component 1 : VECTOR-Code (Static Source Code Analysis)

### Purpose
Automated detection and inventory of cryptographic primitives within application source code across multiple programming languages.


### Supported Languages

| Language | Status | Query Source |
|----------|--------|--------------|
| **Python** | Fully Supported | CodeQL |
| **C/C++** | Fully Supported | CodeQL | 
| **Java** | Not supported | Detected by CLOC, but no Java queries are included in the VECTOR images |


### Technical Implementation Details

**0. Source Retrieval (GitHub URLs only)**
```bash
git clone --depth=1 --single-branch [--branch <ref>] <url> <temporary_dir>
```
- Public repositories only; the clone is deleted once the CodeQL databases are built

**1. Language Detection Phase**
```bash
cloc --json <repository_path>
```
- Identifies programming language distribution
- Languages below 5% of the lines of code are ignored
- Determines which CodeQL queries to execute
 
**2. CodeQL Database Creation**
```bash
codeql database create <db_path> --language=<lang> --source-root=<path> --build-mode=none
```
- Creates queryable database representation of source code
- Uses `--build-mode=none` to extract the source files without running a build, so that projects without a build system, or with one that does not work in the VECTOR container, can still be analyzed
- Trade-off for C/C++: the compiler settings a build would provide (include paths, macro definitions) are inferred, so library calls are only recognized when their headers can be resolved without the project's compiler flags
- Only source files are extracted; object code and binaries are not analyzed in any CodeQL build mode

**3. Query Execution**
```bash
codeql database analyze <db_path> --format=sarif-latest --output=<results.sarif> --sarif-add-snippets <query_directory>
```
- Executes cryptographic detection queries
- Queries identify algorithm usage, key sizes, modes of operation
- Output format SARIF 

**4. CBOM Generation**
```bash
cryptobom generate <results_dir> --application-name "<app_name>" --output-file <path_to_outputfile>
```
- Converts the SARIF findings of all languages to a single CBOM
- Maps cryptographic detections to CBOM component structure with algorithm type, primitive, and usage context

**5. CBOM Normalisation**
- cryptobom-forge emits a pre-release CBOM format; VECTOR normalises it to valid CycloneDX 1.6 (schema reference, component and asset types, primitive names, source locations as `evidence.occurrences`)

## Component 2 : VECTOR-Network (Network Infrastructure Analysis)

### Purpose
Comprehensive cryptographic configuration analysis of network services (TLS, SSH) to identify cipher suites, protocol versions, and key exchange algorithms.

### TLS Analysis with testssl.sh

**Why testssl.sh over ZGrab2 for TLS?**
- **Comprehensive enumeration**: Identifies ALL supported cipher suites, not just negotiated ones
- **Protocol version coverage**: Tests TLS 1.0, 1.1, 1.2, 1.3, SSL 2.0, SSL 3.0

**Execution:**
```bash
testssl.sh --ip one --protocols --cipher-per-proto --fs --server-defaults --jsonfile <output.json> <target>:<port>
```

**Captured Information:**
- Supported cipher suites (all, not negotiated only)
- Protocol versions enabled
- Certificate chain and validity
- Key exchange algorithms
- Forward Secrecy support

### SSH Analysis with ZGrab2

**Execution:**
```bash
echo '<target>' | zgrab2 ssh --port <port> -o <results.json>
```

**Captured Information:**
- SSH protocol version (SSH-1.x, SSH-2.0)
- Key exchange algorithms offered
- Host key algorithms
- Encryption ciphers (symmetric algorithms)
- MAC algorithms

### Custom CBOM Generation

**Python Parsers:**
- `testssl_to_cbom.py`: Converts testssl.sh JSON -> CBOM
- `zgrab2_to_cbom.py`: Converts ZGrab2 JSON -> CBOM

The parsers decompose each cipher suite or SSH algorithm into its building blocks (key exchange, authentication, encryption, MAC, curves, DH groups) using mapping tables, and split hybrid key exchanges into their classical and post-quantum parts.

## Component 3 : VECTOR-Score (Quantum Risk Scoring)

### Purpose
Classification of every algorithm in a CBOM by its quantum risk posture, with a recommended migration target.

- Input: any CycloneDX 1.6 CBOM, in particular VECTOR-Code and VECTOR-Network output
- Rules: a data-driven YAML catalog based on NIST FIPS 203/204/205, NIST IR 8547, SP 800-131A, BSI TR-02102-1 and ANSSI
- Classifications: `quantum-vulnerable`, `classically-deprecated`, `non-hybrid`, `hybrid`, `quantum-safe`, `unknown`
- Output: an annotated CBOM (`pqcmat:` properties) and a Markdown risk report

See the [VECTOR-Score reference](./vector-score.md).

## Component 4 : VECTOR-GUI (Web Interface)

A Flask application to start VECTOR-Code scans (folder upload or GitHub URL) and VECTOR-Network scans, follow their output live, stop them, and review the automatically scored results: risk report, CBOM explorer and raw scanner output.

## Related Tools: CBOMkit

CBOMkit is an open-source toolset developed by IBM Research and donated to the Post-Quantum Cryptography Alliance (PQCA). It covers a similar use case for source code (CBOM generation, visualization and risk assessment). VECTOR produces standard CycloneDX 1.6 CBOMs that CBOMkit and other CBOM tools can read; VECTOR's own scoring is done by VECTOR-Score.


## System Execution Workflow

### Automated Pipeline
```
1. User Input        Local folder or GitHub URL; host and port of a TLS/SSH service
              │
              ▼
2. VECTOR-Code       (Clone) -> Language detection -> CodeQL analysis -> CBOM
              │
              ▼
3. VECTOR-Network    Scan service -> testssl.sh/ZGrab2 -> Parse -> CBOM
              │
              ▼
4. VECTOR-Score      Classify algorithms -> annotated CBOM + risk report
              │
              ▼
5. Output            One CBOM per project / per scan target, scored CBOMs and risk reports
```

### Deployment Considerations
- **Environment**: Docker images based on Python 3.12 (standalone container via `vector.sh`, or VS Code Dev Container) with all tools installed at pinned versions
- **Host**: x86_64 for VECTOR-Code (CodeQL CLI); VECTOR-Network and VECTOR-Score also run on ARM
- **Dependencies**: cryptobom-forge v1.1.0, CLOC, CodeQL, testssl.sh, ZGrab2, PyYAML, Flask

## Technology Stack Summary

| Component | Technology | Version | Purpose |
|-----------|-----------|---------|---------|
| Language Detection | CLOC | Debian package | Identify programming languages |
| Static Analysis | CodeQL CLI | 2.26.2 (pinned) | Create queryable code databases |
| Crypto Queries | CodeQL (`github/codeql`) | Pinned commit | Detect cryptographic patterns |
| SARIF Conversion | cryptobom-forge | v1.1.0 | Generate CycloneDX CBOMs |
| TLS Analysis | testssl.sh | Pinned commit | Comprehensive TLS scanning |
| SSH Analysis | ZGrab2 | v1.0.0 | SSH handshake analysis |
| Risk Scoring | VECTOR-Score | — | Quantum risk classification (YAML catalog, PyYAML) |
| Web Interface | Flask | 3.1.3 | VECTOR-GUI |
| Output Format | CycloneDX | v1.6 | Industry-standard SBOM/CBOM |

