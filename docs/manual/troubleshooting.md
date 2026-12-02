# Troubleshooting

## Installation

### Container build fails

**Symptom:** `./vector.sh build` or the Dev Container build fails or times out.

**Checks:**
- Docker is running: `docker info`
- At least 6 GB of free disk space: `df -h`
- Internet access: the build downloads CodeQL, testssl.sh, ZGrab2, cryptobom-forge and the demo project

**Resolution:** Run `./vector.sh build` again, or `Dev Containers: Rebuild Container` from the VS Code Command Palette. If a specific step fails, check its output in the build log. A checksum or `pip check` failure in the cryptobom-forge step means a pinned download changed upstream; report it in the project repository.

---

### `vector: command not found` or import error

**Symptom:** Running `vector` in the Dev Container returns `command not found`, or a subcommand fails with a Python `ModuleNotFoundError`.

**Cause:** The Python package is not installed in the active virtual environment, e.g. after a code pull or branch switch.

**Resolution:**
```bash
cd /home/vector/vector-project
poetry install
poetry shell
```

Then verify:
```bash
vector --help
```

---

### Code changes have no effect (standalone container)

**Cause:** `vector.sh` reuses the existing image; it only builds one when none exists.

**Resolution:** `./vector.sh build`.

---

### `cryptobom: command not found`

**Symptom:** VECTOR-Code fails at the "Generating CBOM" step with `Error: 'cryptobom' command not found. Install cryptobom-forge and ensure it is in PATH.`

**Cause:** `cryptobom-forge` is installed when the image is built, so the image is outdated or its build did not complete.

**Resolution:** Rebuild the container (`Dev Containers: Rebuild Container`, or `./vector.sh build` for the standalone image).

---

### `codeql: command not found`

**Symptom:** VECTOR-Code fails at the "Creating CodeQL databases" step.

**Cause:** The CodeQL CLI is only installed on x86_64 hosts (in `/opt/codeql`). On ARM hosts, e.g. Apple Silicon, the image is built without it.

**Resolution:** Check the architecture with `uname -m`. On `x86_64`, rebuild the image; on ARM, run VECTOR-Code on an x86_64 machine. VECTOR-Network and VECTOR-Score work on both.

---

### Dev Containers extension not found

**Resolution:** Install from the VS Code marketplace: search for `ms-vscode-remote.remote-containers`.

---

## Standalone container (`vector.sh`)

### Directory or file does not exist

**Symptom:** `vector.sh: error: <label> directory does not exist: <path>` (or `file does not exist`), before the container starts.

**Resolution:** `vector.sh` checks host paths before mounting them into the container:
- **`--output`**: create the directory first (`mkdir -p <dir>`); only the default `./output` is created automatically.
- **Source folder or CBOM file**: pass a path that exists on the host. The demo project inside the image is selected with `./vector.sh cli code demo`.

---

## VECTOR-Code

### No languages detected

**Symptom:**
```
Language detection
  Warning: No supported languages detected in <path>
  Supported languages: Python, C, C++
```
or `Error: No code lines detected in project: <path>`.

**Causes and resolutions:**

| Cause | Resolution |
|-------|-----------|
| The project is in a language not supported (Java, Go, Rust, etc.) | VECTOR-Code only supports Python, C, and C++ |
| All supported languages are below the 5% threshold | The project contains too little code in supported languages; consider whether the project is the right scope to analyze |
| Wrong path supplied | Verify the path exists and contains source code: `ls <path>` |
| `cloc` not installed (`Error: cloc is not installed`) | Rebuild the image; `cloc` is part of it |

---

### GitHub repository cannot be cloned

**Symptom:** `Error: git clone failed for '<url>': the repository was not found, or it may be private and require authentication.`

**Resolution:** Check the URL in a browser. Only public repositories are supported; for a private one, clone it yourself and scan the local folder. For a branch or tag, use `https://github.com/<owner>/<repo>/tree/<branch-or-tag>`.

---

### CodeQL database creation fails

**Symptom:**
```
Creating CodeQL databases
  Error creating db-python: <CodeQL error output>
```
followed by `Error: Failed to create CodeQL databases` when no database could be created.

**Checks:**
- `codeql --version` returns a version
- The source path is readable: `ls -la <path>`
- Sufficient disk space: each database requires ~100 MB, depending on project size

**Resolution:** Read the CodeQL error output printed after the message. Common causes are insufficient disk space and source files CodeQL cannot extract.

---

### CodeQL queries not found

**Symptom:**
```
Running crypto queries
  Queries not found for java
```
or `Queries path does not exist: <path>`.

**Cause:** There are no queries for that language (Java), or the query checkout under `/home/vector/tools/codeql-queries/` is missing.

**Resolution:** For Python and C/C++, verify the paths exist:
```bash
ls /home/vector/tools/codeql-queries/python/ql/src/experimental/cryptography/inventory
ls /home/vector/tools/codeql-queries/cpp/ql/src/experimental/cryptography/inventory
```

If they are missing, rebuild the image.

---

### No CBOM generated

**Symptom:** `Warning: No SARIF files generated` or `Warning: No CBOM file generated`, or the SARIF file `<output>/results/crypto-<lang>.sarif` has no results.

**Cause:** The query run failed for every language, or the queries found no cryptographic API calls.

**Checks:**
- Review the SARIF file: it should have `"results": [...]`; an empty array means no findings
- Check the console output of the query step for `Error running CodeQL query for <lang>`
- Verify the project actually uses cryptographic APIs from supported libraries (Python `cryptography`, `hashlib`, `ssl`; OpenSSL in C/C++); see [Header resolution for C and C++](./vector-code.md#header-resolution-for-c-and-c)

---

### CBOM generation fails

**Symptom:**
```
Generating CBOM
  Error generating CBOM from <output>/results:
```
followed by the cryptobom command and its error output.

**Checks:**
- `cryptobom --help` works (confirms installation)
- The SARIF file exists and is valid JSON: `python3 -m json.tool <output>/results/crypto-python.sarif`

---

## VECTOR-Network

### Target unreachable

**Symptom:** `Error: testssl.sh exited with code <n> - target likely unreachable, refused the connection, or DNS resolution failed`, `Error: ZGrab2 scan failed - ...`, or `Error: CBOM generation failed. Please check the endpoint target information is correct and the network is available.`

**Checks:**
- The target is a host name or IP address only, without `https://` or a path
- The port is open: `nc -zv <target> <port>`
- No firewall or proxy requirement blocks outbound connections from the container

---

### ZGrab2 not found

**Symptom:** SSH scan fails with `Error: zgrab2 command not found`.

**Resolution:** Verify installation:
```bash
which zgrab2      # expected: /usr/local/bin/zgrab2
```

If missing, rebuild the image.

---

### testssl.sh not found

**Symptom:** TLS scan fails with `Error: testssl.sh not found at '/home/vector/tools/testssl.sh/testssl.sh'`.

**Resolution:** Verify the path:
```bash
ls -la /home/vector/tools/testssl.sh/testssl.sh
```

If the file is missing, rebuild the image. The path is fixed and cannot be changed via the CLI.

---

### Scan times out

**Symptom:** `Error: testssl.sh scan timed out after 600 seconds`, or an SSH scan that fails after 5 minutes.

**Timeouts:**
- SSH (ZGrab2): 300 seconds
- TLS (testssl.sh): 600 seconds by default

**Causes:**
- Target is responding slowly (high latency, rate limiting, firewall dropping packets)
- TLS scan against a server with a very large number of supported cipher suites

**Resolution:** Verify the target is accessible and responsive before scanning. In the Dev Container, the TLS limit can be raised with the `VECTOR_TESTSSL_TIMEOUT` environment variable (seconds):

```bash
VECTOR_TESTSSL_TIMEOUT=1200 vector network --protocol tls --target example.com --port 443
```

The SSH timeout is fixed.

---

### Empty or invalid scan output

**Symptom:** The raw scan file (`_ssh_scan.json` or `_tls_scan.json`) is empty, or the CBOM conversion fails.

**Causes and resolutions:**

| Message | Cause | Resolution |
|---------|-------|-----------|
| `Error: Scan file '<file>' is empty` / `was not created` | The scanner produced no output | Check that the service is running on the target port |
| `Error: Invalid zgrab2 structure: missing required keys (data/ssh/result)` | The server closed the connection before completing the SSH handshake | Try scanning a known-responsive server to confirm the tool works |
| `Error: Invalid JSON in '<file>'` | The scanner output was corrupted or truncated | Re-run the scan; if persistent, check for disk space issues |

---

### Unknown cipher or algorithm

**Symptom:** A TLS scan prints `Warning: cipher '<name>' not found in cipher-mapping.txt — skipped`, or an SSH CBOM contains an algorithm with generic properties only.

**Cause:** The cipher suite or algorithm name is not in the mapping files (`tls-mapping/cipher-mapping.txt`, `ssh-mapping/*.csv`).

**Impact:**
- **TLS:** the cipher suite is left out of the CBOM, so it is not scored. Review these warnings manually.
- **SSH:** the algorithm is still in the CBOM with default properties for its category, and VECTOR-Score classifies it by name.

**Resolution:** Add the name to the mapping files, or open an issue in the project repository.

---

## VECTOR-Score

### Many `unknown` findings

**Cause:** The algorithm names in the CBOM do not match any catalog entry (e.g. vendor-specific names).

**Resolution:** Review them manually. To add coverage, extend `tor/vector_score/data/algorithm-risk-catalog.yaml`; see the [VECTOR-Score reference](./vector-score.md#data-driven-catalog).

### Input file errors

**Symptom:** `Error: input file '<path>' does not exist.` or `Error: '<path>' is not valid JSON: ...`

**Resolution:** Pass the CBOM JSON file itself (e.g. `results/cbom/crypto-combined-cbom.json`), not the output directory.

---

## VECTOR-GUI

### Page not reachable

**Checks:**
- The GUI is running (`./vector.sh gui` or `vector gui`) and the port matches (default `5992`)
- In the Dev Container, the port is forwarded in the VS Code **Ports** panel

### Scan history is empty after a restart

**Cause:** The GUI keeps scans in memory only; they are lost when it stops.

**Resolution:** Download the scored CBOM and the risk report of each scan you want to keep.

### Network scan fails for a URL

**Cause:** The target field expects a host name only.

**Resolution:** Enter `github.com`, not `https://github.com/...`.
