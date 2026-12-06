# Public model corpus

This directory is a source inventory, not a collection of admitted Worlds. It extends the public Lab's engineering scope with **public-source metadata**. The Lab's existing synthetic fixture and dispatch contracts remain unchanged.

- `sources.json`: versioned source metadata; first inventory, with source pins and metadata-only rights state.
- `source_catalog.schema.json`: manifest contract.
- `waterlab/corpus_catalog.py`: offline structural and provenance checks.
- `tests/test_corpus_catalog.py`: synthetic contract tests.

Each entry records one model source, upstream immutable revision, file paths and content hashes when obtained, model engine, physical family, origin classification, lineage and rights evidence. Group forks, renamed copies, parameter variants and models of the same underlying system under a common lineage. Unknown lineage stays unresolved until reviewed; do not count copies as independent. A repository license alone does not clear model data or forcing rights.

Only metadata and explicitly redistribution-cleared files may enter this public repository. Store uncleared bytes, restricted forcing, unpublished literature, credentials and private work in a private local store, not Git or public Actions. Use links/DOIs for papers; no full texts or private notes. No automatic acquisition, network access, or model execution by the catalog validator. Exact source bytes and dependencies must be checked separately before use. Public catalog status does not establish model validity or benchmark admission.

Run: `python -m waterlab.corpus_catalog corpus/sources.json` and `python -m unittest discover -s tests -p test_corpus_catalog.py -v`.

## First inventory (2026-12-06)

- 22 model-level records: 20 with SHA256 pins (13 historical model pins and 7 newly retrieved/hashed upstream files), 2 metadata-only nominations. Nine conservative grouping labels are not nine independently verified lineages.
- [Source notes](source_inventory_notes.json) record provenance, acquisition limitations and dependency caveats. [Collection backlog](collection_candidates.json) identifies larger model repositories and published datasets for stratified sampling. Do not sum advertised counts or treat scenario/event variants as independent.
- All 22 entries are metadata-only rights status; model-specific use and redistribution decisions must be reviewed separately. Newly read raw bytes were not persisted in Lab. Prior known models are development-exposed; not blind holdout candidates.

Initial target scope: SWMM sources across distinct drainage network lineages; six family codes are an extension taxonomy, not evidence of integrated models.
