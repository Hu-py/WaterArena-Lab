# W8 · Physically defensible World generation pilot

This is a public development experiment only. No private Scenario, paper, credentials, source model or forcing data is accepted. New native generation uses the actual SWMManywhere 0.2.4 package (published source digest pinned in workflow), isolated from the existing numpy 1.26.4 native runtime. The Bellinge example uses the upstream documented publicly available subnetwork and data-access path. The software and references retain their own licenses. Raw datasets/model files are ephemeral; artifacts contain aggregate diagnostics only.

- W8.1: SI-normalized INP profile of hydraulic node/link types, reachability, degree, cycle rank, shortest outlet hops, catchment and pipe distributions, true link-offset slope and circular full-flow capacity. Bellinge Small pinned reference; full Bellinge and geographically independent references are future inputs.
- W8.2: separate hard structural rejects from engineering review flags. Geometry length/chord check only for verified metric coordinate semantics. Manning plus rational load screening only on a pure gravity tree; no universal slope, size or design-rain bounds asserted.
- W8.3: actual upstream Bellinge demo API with source package SHA pin. It may fail on external geodata/downloads. Record actual completion, not fallback to old fixtures.
- W8.4: upstream closure selection plan only; crossing links block extraction. Controls, forcing, native materialization and boundary hydraulic equivalence remain open.
- W8.5: independent structural/profile module; not a complete native physical validator. Multi-event native response, mass balance, boundary and joint parameter checks still required.
- W8.6: same-site descriptive structural comparison and upstream metric return if available. KS distances are descriptive, not admission thresholds. Independent holdout and comparable forcing/observations still required.
- W8.7: reports intentionally block formal World admission. A failed run, a structural pass or same-site fit is not approval.

Sources: https://doi.org/10.1016/j.envsoft.2025.106358 ; https://doi.org/10.5194/essd-13-4779-2021 ; https://imperialcollegelondon.github.io/SWMManywhere/notebooks/validation_demo/ ; https://pypi.org/project/swmmanywhere/0.2.4/. Bellinge real model is not calibrated ground truth. Bellinge Small and Full are from the same system.

The legacy generated network is evaluated with schematic coordinates and, separately, a hypothetical metre-coordinate interpretation. Only the latter can reject pipes shorter than their endpoint chord. Do not misrepresent schematic geometry as surveyed geometry.

## Attempt 1 and bounded retry

Public run 46888541769: structure job passed (8 tests and pinned Bellinge profile). SWMManywhere 0.2.4 installed from SHA-verified sdist; elevation and building download completed; default Overpass street download failed with HTTP 502 (service capacity/timeout), before new INP generation. Failure artifact 15606793088. One retry switches to the public Private.coffee endpoint (https://overpass.private.coffee/api/; documented usage policy) and records endpoint and downloaded-file hashes. No unbounded retries or replacement by synthetic fixture.

The independent native-reference job uses publicly available pinned reference files with no redistribution, and explicitly limited dry/low/medium/high rainfall stress on SI models with simple fixed boundaries and no other active forcing/control dependencies. It rejects unsupported dependencies, preserves the fixed graph and original model, and exports aggregate receipt only. The MatSWMM source is a separate repository structural candidate; geographic provenance remains unresolved, not a scientific held-out case. A native stress pass does not make the schematic world valid.

## W8 follow-up: offline geodata and native reference component extraction

Two bounded public spatial fixtures are provided by the exact SWMManywhere upstream source tests (Andorra quickstart cache and London demo; upstream commit edefb8a0c45209dff798e423eb55bd471461c7b6). Acquire each of four spatial datasets plus storm and WhiteboxTools binary independently, verify upstream Git blob and SHA256, then call the unmodified 0.2.4 generation pipeline with copied local address overrides. No live Overpass query during generation; Python network guard, not a claim of OS-wide sandboxing. A successful native original-forcing run is separate from structural validity. Neither fixture has an independently audited same-site reference sewer model in this experiment.

Reference extraction selects an entire weak hydraulic component with original outfalls, not a directed subgraph cut. Preserve retained native rows and all permitted global sections; reject active unreviewed coupling, externally referenced forcing, unsupported outfalls, and accidental whole-world selection. The RedChicoSur public model is a structural/provenance candidate, not a verified real catchment. Test original forcing and four controlled rain variants in parent and child, comparing same-ID sampled depth, flow, flooding and runoff in SI units. Report numerical differences and failures, no universal threshold or scientific approval. Raw reference model and derived INP remain ephemeral; only aggregate evidence retained.
