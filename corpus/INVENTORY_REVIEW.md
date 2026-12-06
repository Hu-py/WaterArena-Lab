# Seed source inventory review · 2026-12-06

The 22 source entries contain 20 distinct model-byte hash pins and two nominations, distributed over nine provisional grouping labels. No exact model hash crosses labels. These are source records, not 22 independent environments or 9 verified lineages. The public catalog remains metadata-only.

## Reviewed upstream evidence

| Source | Exact revision / evidence | Decision |
|---|---|---|
| EPA/OWA/NCIMM mirror | [Unlicense file](https://github.com/SWMMEnablement/1729-SWMM5-Models/blob/3725238554579ec6cd85e732096156e66d78918d/LICENSE), blob 9502aa6e51f2c1fcc6909dec55a2ff8d0ef428ae | Repository license verified; heterogeneous third-party examples need per-model attribution/origin review. |
| Brambleton | [MIT file](https://github.com/UVAdMIST/smart_stormwater_swmm_models/blob/84857bc74c536f486676e43a20a7501a34345d29/LICENSE), blob 39342e393d589cb36812d1e91dc732ba9b908db9 | Repository license verified; confirm model and forcing scope. |
| Hague | [README](https://github.com/UVAdMIST/swmm_wq_rl/blob/96a836bea3ccf74e5fdfecbf38d98400a44ad8b7/README.md), blob 376bdf17ac99fa4745bab79e8368a00cc7107427 | Explicit Norfolk Hague study and [paper](https://doi.org/10.1039/D1EW00582K); LICENSE at root not found, do not assume reuse permission. Do not count passive/control variants independently. |
| SWMManywhere | [BSD-3-Clause file](https://github.com/ImperialCollegeLondon/SWMManywhere/blob/d4d198936acd260d29185b7cd0a8ee0c231069c7/LICENSE), blob c7ea631c6481b7879a506062153ab5b52233f9e1 | Repository license verified; distinguish synthetic fixture from Bellinge-derived data. |
| pystorms | [Published article](https://www.sciencedirect.com/science/article/pii/S136481522300021X), [preprint](https://arxiv.org/abs/2110.12289) | Seven scenario models; common project provenance and possible overlapping underlying models; do not count source groups as independent. |
| Tecnopolo | [Data record](https://zenodo.org/records/19606749), [associated paper](https://doi.org/10.3390/su18094488) | Related drainage and infiltration-basin versions; no new bytes or hashes; one site grouping. |

## Existing Lab resources

Lab's README and UPSTREAM.md list generated synthetic drainage/open-channel hydraulics, heterogeneous drainage graphs and combined-sewer mechanisms, reservoir, watershed, distribution, treatment and agriculture fixtures. These are engineering controls for the eventual parser and compiler, **not independently sourced model lineages**. Generated variants should be indexed separately with generator commit/seed/parameter digest and not inflate source-corpus independence. Non-SWMM tools remain outside C2.

## Next gate

For development parsing, create an independently reviewed local-use decision scoped to exact source revision and model hashes. Keep missing forcing explicit. Catalog inclusion is neither authorization to redistribute nor scientific validation. No blind holdout is declared from these already inspected sources.
