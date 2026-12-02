# Technical specifications aimed at traceability

This folder holds the authoritative, traceable specifications for VECTOR within PQC-MAT, managed with Doorstop following the [C5-DEC](https://github.com/AbstractionsLab/c5dec) methodology and its supporting SpecEngine tooling. Use it for defining what the system must do and why, not how to operate it (that belongs in the [user manual](../manual/README.md)).

The published specifications and traceability reports are available on the [traceability web page](https://abstractionslab.github.io/pqc-mat/traceability/index.html); the committed copy lives in `docs/traceability/`.

## What lives here

| Path | Document type | Role in hierarchy |
|------|--------------|-------------------|
| `mrs/` | MRS — Mission requirements specifications | Root of the tree |
| `srs/` | SRS — Software/system requirements specifications | Child of MRS |
| `arc/` | ARC — Architecture | Child of MRS |
| `swd/` | SWD — Software design | Child of ARC |
| `tcs/` | TCS — Test case specifications | Child of SRS |
| `trp/` | TRP — Test reports | Child of TCS |
| `SpecEngine/` | C5-DEC SpecEngine scripts and their configuration | — |
| `publish.sh` | Publish pipeline | — |
| `docs/publish/` | Generated HTML output (not committed) | Produced by `publish.sh` |

Each document folder has a `.doorstop.yml` (prefix, parent, default attributes, published and reviewed attributes) and an `assets/` folder for supporting files.

## Doorstop hierarchy

```
MRS ──┬──> SRS ──> TCS ──> TRP
      └──> ARC ──> SWD
```

Links are **upward-only** (child → parent) and point only to items of the **direct parent document** (SRS → MRS, ARC → MRS, SWD → ARC, TCS → SRS, TRP → TCS). Adding downward links causes `RecursionError` during publishing.

## Conventions

- **Numbering**: three digits per prefix (e.g., `SRS-001`) as set in each `.doorstop.yml`.
- **Format**: markdown items with YAML frontmatter followed by a markdown body; fill every attribute listed under `attributes.defaults` with a real value.
- **Body structure**: SRS items have *Rationale* and *Acceptance criteria* sections; SWD items *Design intent*, *Inputs*, *Processing*, *Outputs*, *Failure handling*; TCS items *Preconditions and setup actions*, *Test steps*, *Expected outcome*; TRP items report each test step with a `?c5-defect-0` … `?c5-defect-4` keyword consistent with their `defect-category`.
- **Automated test cases**: when a TCS step is automated, it names the pytest file and command (e.g. `poetry run pytest tests/test_algorithm_classifier.py -v`), and the tests reference the step in their docstrings (`"""TCS-011 step 2: ..."""`).
- **Assets**: place supporting files per document under its `assets/` subfolder (e.g., `arc/assets/diagrams/`).
- **Diagrams**: use image files (e.g. draw.io exports) in `assets/`, as the ARC items do. Mermaid blocks are only rendered by `c5mermaid.py` when the Mermaid CLI (`mmdc`) is installed, which the VECTOR images do not include.
- **Review hashes**: Doorstop fingerprints change when text or reviewed attributes update — re-review after the content is approved with `poetry run doorstop review <UID>`. Editing a parent makes its children's links *suspect*; check the children, then `poetry run doorstop review <UID>` or `poetry run doorstop clear <UID>`.
- **Named items**: `MRS-TOR`, `SRS-TOR`, `ARC-TOR` and `SWD-TOR` are non-normative section headings for the TOR subsystem; they are excluded from numeric coverage statistics by default.

## Working with items

Run these from the repository root (where `pyproject.toml` is):

```bash
# Validate the tree
poetry run doorstop

# Add a new item (auto UID)
poetry run doorstop add SRS

# Link child to parent (upward-only)
poetry run doorstop link TCS-001 SRS-001

# Review an item after its content is approved
poetry run doorstop review SRS-001

# Clear suspect links when the child is still valid after a parent change
poetry run doorstop clear TRP-011

# Find links that violate the parent-document rule (remove --dry-run to fix)
python docs/specs/SpecEngine/prune_bad_links.py --dry-run
```

More detail: [`docs/dev/copilot-doorstop-context.md`](../dev/copilot-doorstop-context.md).

## Publishing

Doorstop 3.0b10 cannot publish on Python 3.13 or later, so run the pipeline in the dev container (Python 3.12):

```bash
cd docs/specs
./publish.sh
```

`publish.sh` runs the full pipeline from `docs/specs/`:

1. `c5-keyword.py ./trp replace` — replaces `?c5-defect-X` keywords in TRP files with styled HTML (in place)
2. `c5mermaid.py .` — renders Mermaid blocks to images (in place; needs `mmdc`)
3. `c5publish.py` — generates Bootstrap-styled HTML of every document into `docs/publish/`, including `index.html` and `traceability.csv`
4. `c5-keyword.py ./trp undo` and `c5mermaid.py . undo` — restore the item files
5. `c5traceability.py --config ./SpecEngine/c5traceability_config.yaml --csv ./docs/publish/traceability.csv --html` — prints coverage statistics and writes `docs/publish/traceability_stats.html`
6. `c5browser.py` — generates the interactive item browser `docs/publish/items_browser.html`
7. `c5publish.py --linkify-only` — turns item IDs in the published HTML into links
8. `c5graph.py` — generates the interactive traceability graph `docs/publish/specs-graph.html`
9. `c5fingerprint.py` — updates the fingerprints of files referenced by items and flags `[STALE]` items (in place)

If the script stops before step 4, item files may be left modified: check `git diff` and run the two `undo` commands.

To update the public traceability page, copy the content of `docs/publish/` over `docs/traceability/` and commit it.

## SpecEngine scripts

All scripts live in `SpecEngine/`.

| Script | Purpose |
|--------|---------|
| `c5publish.py` | Invokes the Doorstop HTML publisher and applies Bootstrap CSS patches; `--linkify-only` only links item IDs in existing HTML. Its `--include-cc-db` option is inherited from C5-DEC and has no effect in this repository |
| `c5-keyword.py` | Replaces `?c5-defect-X` keywords with styled HTML spans in TRP files before publishing (`replace`), then restores them (`undo`) |
| `c5mermaid.py` | Renders ```` ```mermaid ```` blocks to images with the Mermaid CLI and restores them afterwards (`undo`); `--dry-run` reports only |
| `c5traceability.py` | Configurable traceability analyser (see [below](#traceability-statistics)) |
| `c5traceability_config.yaml` | Document order, coverage checks and defect sources for `c5traceability.py` |
| `c5browser.py` | Interactive HTML item browser (see [below](#specification-browser)) |
| `c5browser_config.yaml` | Columns and labels for `c5browser.py`; its `doc_types` list is only a fallback when auto-discovery fails |
| `c5graph.py` | Interactive Cytoscape.js traceability graph (`specs-graph.html`) |
| `c5fingerprint.py` | Content fingerprints for files referenced in item `references:` lists (see [below](#dependency-fingerprinting)) |
| `prune_bad_links.py` | Removes links whose target is not in the document's parent document (`--dry-run` to preview) |
| `doorstop_yml_to_md.py` | Converts YAML Doorstop items to the markdown item format |
| `migrate_tcs_trp.py` | One-off migration that merged the earlier C5-DEC test documents (TST/TSS and TRA/TRB/TRS) into TCS and TRP; kept for reference |

## Traceability statistics

`c5traceability.py` reads a Doorstop traceability CSV and produces configurable coverage analysis. Without `--csv` it reads the committed `docs/traceability/traceability.csv`; `publish.sh` passes the freshly generated `docs/publish/traceability.csv`. The output sections are driven by `c5traceability_config.yaml`:

| Section | What it produces |
|---------|----------------|
| 1. Summary totals | Unique item count per document type |
| 2…N. Coverage checks | One section per check defined in `c5traceability_config.yaml`; each reports covered vs. uncovered items for a given parent–child document pair |
| N+1. Defect severity summary | Scans TRP items for `?c5-defect-X` keywords and summarises severity distribution; flags major/critical items (level ≥ 3) |
| N+2. Overall health score | Aggregate coverage percentage across all checks with a progress bar |

Output is color-coded in the terminal using `rich` (falls back to plain text if unavailable). The HTML report uses Bootstrap and is written to `docs/publish/traceability_stats.html`.

If `c5traceability_config.yaml` is not found, the tool discovers the document hierarchy from the `.doorstop.yml` files and infers checks from every parent–child edge. After adding or renaming a document, regenerate the configuration with `--discover --discover-write`.

```bash
cd docs/specs

# Console output only (reads docs/traceability/traceability.csv)
poetry run python SpecEngine/c5traceability.py

# Console + HTML report from the latest publish output
poetry run python SpecEngine/c5traceability.py --csv docs/publish/traceability.csv --html

# Custom HTML output location
poetry run python SpecEngine/c5traceability.py --html --output docs/publish/stats.html

# Include named items (e.g. SRS-TOR) in statistics
poetry run python SpecEngine/c5traceability.py --include-named

# Auto-discover document hierarchy from .doorstop.yml files and print resulting config
poetry run python SpecEngine/c5traceability.py --discover

# Auto-discover and write the result to c5traceability_config.yaml, then run analysis
poetry run python SpecEngine/c5traceability.py --discover --discover-write

# Use a custom config file
poetry run python SpecEngine/c5traceability.py --config custom_config.yaml
```

## Specification browser

`c5browser.py` discovers the document types from the `.doorstop.yml` files, parses each item's YAML frontmatter and H1 heading, and produces a standalone Bootstrap + DataTables HTML page at `docs/publish/items_browser.html`.

Features:
- **One tab per document type** — MRS, ARC, SRS, SWD, TCS, TRP
- **Sortable columns** — click any header to sort ascending/descending
- **Per-tab filter** — the search box filters rows by any visible column (e.g. type "VECTOR-Score" to show only items mentioning it)
- **Numeric fields colour-coded** — urgency, importance, risk etc. are rendered with severity colours (green → red)
- **Defect badges** on TRP rows show severity level at a glance
- Named items (e.g. `SRS-TOR`) are shown muted; `active: false` items are struck through

```bash
cd docs/specs

# Default output: docs/publish/items_browser.html
poetry run python SpecEngine/c5browser.py

# Custom output path
poetry run python SpecEngine/c5browser.py --output docs/publish/browser.html

# Custom specs directory
poetry run python SpecEngine/c5browser.py --specs-dir /path/to/specs
```

## Dependency fingerprinting

`c5fingerprint.py` closes the traceability loop between specification items and their dependent source files. Any Doorstop item whose `references:` list contains file paths gets a `references_content_fingerprint` field written into its YAML frontmatter. The field stores a per-file SHA-256 digest (16-hex-char prefix) and a combined digest over all referenced files. No item in this repository uses `references:` yet.

When a referenced source file changes, the stored fingerprint no longer matches the computed one — the item is flagged as `[STALE]`, signalling that the corresponding requirement or test specification may need to be revisited.

**Example** of a `references:` list and the fingerprint written for it:

```yaml
references:
  - path: tor/vector_score/algorithm_classifier.py
    type: file
  - path: tests/test_algorithm_classifier.py
    type: file
references_content_fingerprint:
  combined: 4a7b9c1d2e3f4a5b
  files:
    tor/vector_score/algorithm_classifier.py: 9c0d1e2f3a4b5c6d
    tests/test_algorithm_classifier.py: 1a2b3c4d5e6f7a8b
```

Files that are missing at the time of the run are recorded as `"missing"` and excluded from the combined digest.

```bash
cd docs/specs

# Update stale fingerprints in-place
poetry run python SpecEngine/c5fingerprint.py

# Dry-run: compute and report, no writes (exit 0)
poetry run python SpecEngine/c5fingerprint.py --dry-run

# CI gate: exit 1 if any stale items found, no writes
poetry run python SpecEngine/c5fingerprint.py --check

# Verbose: show per-item and per-file detail
poetry run python SpecEngine/c5fingerprint.py --verbose
```

**Note:** `references_content_fingerprint` is a computed annotation — it is intentionally kept out of `attributes.reviewed` in `.doorstop.yml`, so updating it does not require re-reviewing the item itself.

## When to use which document

| Document | Use for |
|----------|---------|
| MRS | Mission and stakeholder needs; value and urgency |
| SRS | Software requirements and acceptance criteria |
| ARC | Architecture constraints and decisions |
| SWD | Software design details and diagrams |
| TCS | Test case specifications |
| TRP | Executed test reports with defect categorization |
