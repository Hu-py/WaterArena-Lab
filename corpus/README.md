# Public model corpus

This directory is a source inventory, not a collection of admitted Worlds. It extends the public Lab's engineering scope with **public-source metadata**. The Lab's existing synthetic fixture and dispatch contracts remain unchanged.

- `sources.json`: versioned source metadata; initially empty, not a claim of collected resources.
- `source_catalog.schema.json`: manifest contract.
- `waterlab/corpus_catalog.py`: offline structural and provenance checks.
- `tests/test_corpus_catalog.py`: synthetic contract tests.

Each entry records one model source, upstream immutable revision, file paths and content hashes when obtained, model engine, physical family, origin classification, lineage and rights evidence. Group forks, renamed copies, parameter variants and models of the same underlying system under a common lineage. Unknown lineage stays unresolved until reviewed; do not count copies as independent. A repository license alone does not clear model data or forcing rights.

Only metadata and explicitly redistribution-cleared files may enter this public repository. Store uncleared bytes, restricted forcing, unpublished literature, credentials and private work in a private local store, not Git or public Actions. Use links/DOIs for papers; no full texts or private notes. No automatic acquisition, network access, or model execution by the catalog validator. Exact source bytes and dependencies must be checked separately before use. Public catalog status does not establish model validity or benchmark admission.

Run: `python -m waterlab.corpus_catalog corpus/sources.json` and `python -m unittest discover -s tests -p test_corpus_catalog.py -v`.

Initial target scope: SWMM sources across distinct drainage network lineages; six family codes are an extension taxonomy, not evidence of integrated models.
