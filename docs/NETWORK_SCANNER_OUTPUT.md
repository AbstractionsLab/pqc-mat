# Network scanner JSON vs. CycloneDX CBOM

| | `quantashield_network_scanner.py` JSON | CycloneDX 1.6 CBOM (`*_ssh_cbom.json`, `*_tls_cbom.json`) |
| --- | --- | --- |
| Producer | Native socket/`ssl` scanner (no external tools) | `zgrab2_to_cbom.py` / `testssl_to_cbom.py` |
| Schema | Module-local `quantashield.network-scan/1` | CycloneDX 1.6 (`components`, `bom-ref`, `dependencies`) |
| Shape | Flat finding list with `status` (`confirmed`/`unknown`/`unavailable`) and evidence | Graph of cryptographic-asset components linked by `bom-ref` |
| Used by | Direct review / future integration | Risk scoring (`vector_score`), reports, dashboard |

The scanner JSON is **not** a CBOM and must not be fed to the scorer. Integration
needs an explicit mapping (see `CBOM_FIELD_NOTES` in the scanner), agreed with the
CBOM and scoring leads.

## SSH CBOM fixes (CycloneDX 1.6)

| Invalid before | Now |
| --- | --- |
| `cryptoFunctions: keyagree` | `keyderive` |
| `primitive: ecc` / `dh` | `key-agree` (curve, parameter set and name kept) |
| `algorithmProperties.primitiveRefs` | top-level `dependencies[]` (`ref` -> `dependsOn`) |
| `algorithmProperties.etm` / `macType` | component `properties`: `ssh.mac.etm`, `ssh.mac.type` |
| `cryptoFunctions: compress` | `primitive: other`, `cryptoFunctions: other` |

## TLS CBOM fixes (`testssl_to_cbom.py`)

Same `keyagree`, `ecc` and `primitiveRefs` fixes as SSH. In addition, certificate
`keyUsage` (not allowed in `certificateProperties`) moved to component property
`tls.cert.keyUsage`, and an EC certificate public key uses `primitive: other`.
Both outputs validate with 0 violations against the CycloneDX 1.6 schema.

## `cryptography` requirement

`quantashield_network_scanner.py` needs the optional `cryptography` package only to
parse certificates. Without it, certificate fields are reported as `unknown`
(never guessed). It is not declared in `pyproject.toml` / `poetry.lock`; adding it
means regenerating the lock file, so it must be agreed with the dependency owner
first (`poetry add cryptography`, then commit `pyproject.toml` and `poetry.lock`).
