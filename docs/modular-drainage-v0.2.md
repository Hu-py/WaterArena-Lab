# Modular drainage generator v0.2

This public, standalone engineering extension leaves the tested v0.1 grammar untouched. It uses synthetic catchments and rainfall; no private Scenario or planning logic.

- 2–4 drainage districts, 1–4 catchments each, 0–2 serial storage units per district, 2–4 outfalls (no more than districts), one independent orifice per district.
- Parallel, cross-connected and split/alternate-path topologies. Shared outfalls have dedicated collector junctions, respecting the one-link native SWMM outfall restriction.
- Distinct gauge time series for each district; explicit single, double, or staggered synthetic rainfall.
- Experimental mixed fixture adds one binary pump and one passive weir. Native pump readback/flow must be separately demonstrated; weir is not a controlled actuator.
- Native vector actions, structural inventory reconciliation, runoff and routing continuity, persisted exact command vectors and fresh-process replay. A separate probe uses nonidentical settings to check control wiring.
- Positive construction slopes are enforced; physical backflow may still occur under DYNWAVE. The bounded grammar does not claim arbitrary network support.
- The 216 core parameter tuples are not necessarily 216 non-isomorphic graphs; structural tests and native runs are separate evidence. The 5% continuity threshold is an engineering screening gate only.
- Native iterator can expose 239 or 240 thirty-second observations for a 7200 s simulation. Actual observation count and terminal status are recorded; no state is fabricated at a non-yielded boundary. Sampled discharge integrals are not exact native report volumes.
- No formal private Task Instance generation, LLM autonomy, scientific acceptance or calibrated real-city claims are implied.

## Run

```bash
python -m unittest discover -s tests -p 'test_modular_drainage.py' -v
python -m pip install -r requirements/hydraulics.txt
python -m waterlab.modular_drainage_native --case cross_connected --out /tmp/modular-drainage
```

The independent case jobs in the workflow retain their own success/failure and artifacts. In particular a pump/weir failure does not erase successful core-orifice runs. Verify actual workflow status before claiming native support.
