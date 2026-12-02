# Understanding CBOM output

Both VECTOR-Code and VECTOR-Network produce output files in the Cryptography Bill of Materials (CBOM) format, a specification of the [CycloneDX](https://cyclonedx.org/) standard for cryptographic asset inventories. This page explains how to read and use those files. For the properties that VECTOR-Score adds, see the [VECTOR-Score reference](./vector-score.md#output-files).

## File format

[CBOM files](https://cyclonedx.org/capabilities/cbom/) are JSON files that follow the CycloneDX 1.6 standard schema. VECTOR-Code output is produced by cryptobom-forge and then normalised by VECTOR to valid CycloneDX 1.6; VECTOR-Network output is generated directly by VECTOR's parsers.

## Top-level structure

```json
{
  "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
  "bomFormat": "CycloneDX",
  "specVersion": "1.6",
  "serialNumber": "urn:uuid:<uuid>",
  "version": 1,
  "metadata": { ... },
  "components": [ ... ],
  "dependencies": [ ... ]
}
```

| Field | Description |
|-------|-------------|
| `bomFormat` | Always `"CycloneDX"` |
| `specVersion` | Always `"1.6"` |
| `serialNumber` | Unique identifier for this CBOM document |
| `metadata` | Information about the analyzed application or server and the tools used |
| `components` | Array of cryptographic assets found — this is the main content |
| `dependencies` | Relationships between components (VECTOR-Code only; network CBOMs link components through references inside `cryptoProperties` instead) |

## Metadata section

### VECTOR-Code metadata

```json
"metadata": {
  "component": {
    "bom-ref": "<uuid>",
    "name": "pyca/cryptography",
    "type": "application"
  },
  "timestamp": "2026-04-11T10:31:10.891396+00:00",
  "tools": [
    { "name": "cyclonedx-python-lib", "vendor": "CycloneDX", "version": "4.2.2" },
    { "name": "CodeQL", "vendor": "GitHub", "version": "2.26.2" }
  ]
}
```

- `metadata.component.name` is the value passed to `--name` (default: `application`, or `<owner>/<repo>` for a GitHub URL).
- `metadata.tools` lists `cyclonedx-python-lib` (used by cryptobom-forge) and CodeQL with their versions.

### VECTOR-Network metadata

TLS CBOMs identify the server in `metadata.component`:

```json
"metadata": {
  "timestamp": "2026-11-20T09:12:44Z",
  "component": {
    "type": "application",
    "name": "example.com",
    "description": "TLS service on example.com:443"
  }
}
```

SSH CBOMs add server details in `metadata.properties`:

```json
"metadata": {
  "timestamp": "2026-11-20T09:15:02Z",
  "component": {
    "type": "application",
    "name": "github.com",
    "description": "SSH service on github.com:22"
  },
  "properties": [
    { "name": "server.ip",       "value": "140.82.121.4" },
    { "name": "server.domain",   "value": "github.com" },
    { "name": "server.protocol", "value": "ssh" },
    { "name": "scan.port",       "value": "22" },
    { "name": "server.software", "value": "..." },
    { "name": "server.hassh",    "value": "..." }
  ]
}
```

`server.software`, `server.os` and `server.hassh` (the [HASSH](https://github.com/salesforce/hassh) fingerprint of the server's algorithm offer) are present when the server reveals them.

After scoring, VECTOR-Score adds `pqcmat:scored-at` and `pqcmat:scorer-version` to `metadata.properties`.

## Component types

Every entry in the `components` array is a cryptographic asset with `"type": "cryptographic-asset"`. The kind of asset is indicated by `cryptoProperties.assetType`:

| `assetType` | What it represents | Produced by |
|-------------|-------------------|-------------|
| `algorithm` | A cryptographic algorithm or primitive (cipher, hash, MAC, KEM, signature, curve, DH group, etc.) | Both |
| `certificate` | An X.509 certificate or certificate reference | Both (TLS: the server certificates) |
| `related-crypto-material` | A key, key pair, IV, nonce, or other cryptographic material | VECTOR-Code; SSH (server host key) |
| `protocol` | A protocol component (TLS version with its cipher suites, SSH version) | VECTOR-Network |

## Algorithm components

Most components are of type `algorithm`. Example from a VECTOR-Code scan:

```json
{
  "bom-ref": "cryptography:algorithm:52ebfcd4-2307-445b-9883-a72bea8983dd",
  "type": "cryptographic-asset",
  "name": "AES",
  "cryptoProperties": {
    "assetType": "algorithm",
    "algorithmProperties": {
      "primitive": "block-cipher",
      "mode": "other",
      "padding": "unknown",
      "cryptoFunctions": ["encrypt"]
    }
  },
  "evidence": {
    "occurrences": [
      {
        "location": "src/hazmat/primitives/ciphers/algorithms.py",
        "line": 42,
        "additionalContext": "alg = algorithms.AES(key)\n    mode = modes.XTS(tweak)"
      }
    ]
  }
}
```

Example from a VECTOR-Network TLS scan:

```json
{
  "type": "cryptographic-asset",
  "bom-ref": "<uuid>",
  "name": "ECDHE",
  "cryptoProperties": {
    "assetType": "algorithm",
    "algorithmProperties": {
      "primitive": "key-agree",
      "cryptoFunctions": ["keygen", "keyagree"]
    }
  },
  "description": "Cipher suite component"
}
```

**Key fields in `algorithmProperties`:**

| Field | Description |
|-------|-------------|
| `primitive` | Cryptographic primitive class: `block-cipher`, `stream-cipher`, `ae`, `hash`, `mac`, `signature`, `pke`, `key-agree`, `kem`, `kdf`, `ecc`, etc. |
| `parameterSetIdentifier` | Key or output size where known (e.g. `2048` for an RSA key, `256` for HMAC-SHA256). VECTOR-Score uses it for size-dependent rules |
| `mode` | Mode of operation for block ciphers: `cbc`, `gcm`, `ctr`, `ccm`, `xts`, etc. |
| `padding` | Padding scheme: `pkcs1v15`, `oaep`, `raw`, `unknown` |
| `curve` | Elliptic curve name for curve components |
| `cryptoFunctions` | How the algorithm is used: `encrypt`, `decrypt`, `sign`, `verify`, `keygen`, `keyagree`, `digest`, `tag`, etc. |
| `primitiveRefs` | For composite algorithms (VECTOR-Network): references to the parts, e.g. a hybrid `X25519MLKEM768` refers to its `X25519` (classical) and `MLKEM768` (post-quantum) components |

**`evidence.occurrences` (VECTOR-Code only):**
Shows exactly where in the source code the API call was found — file path (`location`), line number, and surrounding source code snippet. Each entry in the array corresponds to one call site detected by CodeQL. VECTOR-Score copies these locations into the risk report.

## Certificate components

TLS scans add one component per server certificate:

```json
{
  "type": "cryptographic-asset",
  "bom-ref": "<uuid>",
  "name": "Server Certificate",
  "cryptoProperties": {
    "assetType": "certificate",
    "certificateProperties": {
      "certificateFormat": "X.509",
      "keyUsage": "Digital Signature, Key Encipherment",
      "signatureAlgorithmRef": "<bom-ref of e.g. SHA256-RSA>",
      "subjectPublicKeyRef": "<bom-ref of e.g. RSA-2048>"
    }
  }
}
```

The signature algorithm and public key are separate `algorithm` components, so VECTOR-Score scores them like any other algorithm. Servers with several certificates produce `Server Certificate #1`, `Server Certificate #2`, etc.

## Related crypto material components

These represent keys, key pairs, and similar material. Example from VECTOR-Code:

```json
{
  "type": "cryptographic-asset",
  "name": "private-key-rsa",
  "cryptoProperties": {
    "assetType": "related-crypto-material",
    "relatedCryptoMaterialProperties": {
      "type": "private-key",
      "algorithmRef": "<bom-ref of the RSA component>",
      "size": 2048
    }
  }
}
```

`type` values include `private-key`, `public-key`, `secret-key`, `key`, `initialization-vector`, `nonce`, `salt` and `shared-secret`. SSH scans add one `Server Host Key` component of type `public-key`, whose `value` is the SHA-256 host key fingerprint.

## Protocol components (VECTOR-Network)

Network CBOMs include protocol-level components that tie together an algorithm suite. TLS scans add one component per offered protocol version:

```json
{
  "type": "cryptographic-asset",
  "name": "TLSv1.3",
  "cryptoProperties": {
    "assetType": "protocol",
    "protocolProperties": {
      "type": "tls",
      "version": "TLSv1.3",
      "cipherSuites": [
        {
          "name": "TLS_AES_256_GCM_SHA384",
          "algorithms": ["<bom-ref of AES-256-GCM>", "<bom-ref of SHA384>"]
        }
      ]
    }
  }
}
```

SSH scans add one component (e.g. `SSH-2.0`) whose single cipher suite, named `negotiated`, refers to the algorithms selected in the handshake.

## Identifying quantum-vulnerable entries

The quickest way is to run [VECTOR-Score](./vector-score.md), which classifies every algorithm component and writes a risk report. When reviewing a CBOM by hand, look at the `name` of each `algorithm` component:

**Broken by Shor's algorithm on a quantum computer (`quantum-vulnerable`):**

| What to look for | Example `name` values |
|-----------------|-----------------------|
| RSA (any use) | `RSA`, `RSA-2048` |
| Elliptic curve key agreement | `ECDH`, `ECDHE`, `X25519`, `secp256r1` |
| Elliptic curve signatures | `ECDSA`, `EdDSA`, `ssh-ed25519` |
| Finite-field Diffie-Hellman | `DH`, `DHE`, `ffdhe2048` |

**Classically deprecated, independent of quantum computers:** e.g. `DSA`, `MD5`, `SHA-1`, `RC4`, `3DES`, RSA or DH keys below 2048 bits.

**Not practically threatened by quantum computers:** symmetric algorithms and hashes such as `AES-128`, `AES-256`, `ChaCha20-Poly1305`, `SHA-256`, `SHA-384`. Grover's algorithm gives at most a quadratic speed-up for key search, but it parallelises poorly, so real attacks remain far more expensive; NIST continues to approve AES-128.

**Post-quantum:** `ML-KEM-*`, `ML-DSA-*`, `SLH-DSA-*` used alone (`non-hybrid`), or combined with a classical algorithm such as `X25519MLKEM768` (`hybrid`, the recommended target during the transition).

See the [risk classifications](./vector-score.md#risk-classifications) for the complete rules.

## Using the CBOM

**Scoring with VECTOR-Score:**
`vector score <cbom.json>` writes an annotated copy of the CBOM and a Markdown risk report. The web GUI does this automatically for every scan.

**Reviewing manually:**
Open the JSON file in any text editor or JSON viewer. Search for `"name"` within `algorithm` components to enumerate the algorithms present. For VECTOR-Code findings, `evidence.occurrences` tells you where each algorithm is used in the source code.

**Other CBOM tools:**
The files are standard CycloneDX 1.6, so other CBOM tools, such as [CBOMkit](https://github.com/PQCA/cbomkit), can read them.

**Counting findings:**

```bash
# Count total components
python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(len(d['components']))" crypto-python-cbom.json

# List all unique algorithm names
python3 -c "
import json, sys
d = json.load(open(sys.argv[1]))
names = set()
for c in d['components']:
    if c.get('cryptoProperties', {}).get('assetType') == 'algorithm':
        names.add(c.get('name', ''))
for n in sorted(names):
    print(n)
" crypto-python-cbom.json
```
