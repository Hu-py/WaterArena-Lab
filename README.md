# WaterArena-Lab

Standalone public laboratory for reproducible water simulations and engineering diagnostics.

[![Native smoke tests](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/native-smoke.yml/badge.svg)](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/native-smoke.yml)
[![Experimental balance](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/experimental-balance.yml/badge.svg)](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/experimental-balance.yml)

## Scope / 定位

This repository is independently runnable. It contains synthetic fixtures, native solver adapters, physical checks, and a public-source model metadata catalog. It does not need credentials, private repositories, papers, restricted datasets, or external paid services. Outputs are public engineering evidence, not calibrated real-world systems or scientific acceptance.

| Experiment | Native source | Scope |
|---|---|---|
| Urban drainage and river hydraulics | EPA SWMM via PySWMM | Small drainage fixture; open-channel flow, continuity, states |
| Reservoir storage | MORL4Water | Native storage/release; single and cascade configurations |
| Distributed watershed | EF5 CREST-KW | Synthetic D8 raster, spatial forcing and soil-moisture audit |
| Water distribution | EPANET via WNTR | Pump, tank, PDD and junction continuity |
| Wastewater | BSM2 Python | Parallel complete treatment trains and effluent mixing |
| Agriculture | DSSATTools | Multiple independent fields and soil profiles |
| Watershed/reservoir exchange | airGR GR4J + MORL4Water | Aligned daily volume exchange, downstream closure |
| Experimental full storage balance | airGR GR4J + MORL4Water | Separate CI; unverified until its own test passes |

## Public model corpus

[Model source catalog](corpus/README.md) · [Manifest](corpus/sources.json) · [Schema](corpus/source_catalog.schema.json). The seed catalog has public source metadata and hash pins; raw model acquisition and redistribution review are separate work. Existing public dispatch remains synthetic-only.

## Run

Use Python 3.11 on Linux, with the dependencies installed for the specific experiment.

```bash
python -m unittest discover -s tests -v
python -m pip install -r requirements/hydraulics.txt
python -m waterlab.run --group hydraulics --out results/hydraulics
```

For native model setup, see the `scripts/` directory and the [Actions workflows](https://github.com/Hu-py/WaterArena-Lab/actions). Each successful run writes a `summary.json`, native inputs, and trace data; failed runs may contain partial outputs and error logs. Artifacts are public and retained for 14 days. Only the job outcome and actual generated diagnostics determine a pass.

## Boundaries and rights

- Executable bundled fixtures remain synthetic. The public model catalog may reference independently published real-system models by metadata only; no uncleared model bytes, observed records, manuscripts or restricted datasets are supplied.
- The wastewater modules retain the native internal plant layout; the agricultural modules represent independent fields without lateral water flow. Open-channel hydraulics are not floodplain inundation. The ordinary coupling run verifies the transfer boundary and downstream balance, not the full upstream ledger.
- The experimental full-storage balance path is deliberately evaluated separately.
- Source models are installed from their own public repositories/packages under their respective terms; no external binaries or datasets are bundled. See [upstream dependencies](UPSTREAM.md).
- Public visibility is not a license grant for this repository's own code. A project license remains to be selected by the owner.

中文：这里是公开的原生水模型实验与验证仓库。现有可执行例子仍为独立可运行的合成测试；新增公开模型来源目录只保存可公开元数据，不包含未发表论文、场景提取算法、自主模型选择逻辑或私有数据。请以 Actions 实际运行状态判断实验是否通过。

## Private World Agent integration / 私有 World Agent 接口

This public repository can execute **sanitized public synthetic fixtures** submitted by the private `Hu-py/Water-AWM` World Agent. The private planner and Scenario extraction logic remain outside this repository.

- Trigger: `workflow_dispatch` with a request ID, allowlisted tool ID and bounded JSON payload.
- Public entrypoint: `waterlab.dispatch`.
- The runner accepts only an explicit `synthetic_engineering_fixture` request with `execution_visibility=public` and a `PUBLIC-SYNTH-*` Scenario reference.
- Tool IDs and parameter sets are allowlisted in `waterlab/dispatch.py`; no arbitrary module, shell command, filesystem path, model name or parameter override is accepted.
- Each run records the exact public source commit, request digest, tool ID, native evidence and a `world-build-<request_id>` Artifact (14-day retention).
- Public runs are visible to everyone. Never send private Scenario text, unpublished paper content, personal data, credentials, private datasets or non-public forcing files.
- The public runner records engineering evidence only. It never promotes a World Registry record or asserts scientific acceptance.

The private local client uses the user's existing GitHub CLI authentication to trigger the workflow (Actions: write permission on this public repository). The public runner does not need access to the private repository or any private secret. See [the dispatch contract tests](tests/test_dispatch.py) and [the public execution workflow](.github/workflows/world-agent-public-dispatch.yml).

**Generated drainage RTC tool:** `drainage.generated_rtc` uses the bounded `GEN-SWMM-DRAINAGE-GRAPH@0.1.0` grammar (`fan_in`, `serial_trunk`, `balanced_merge`; 1–4 branches; optional storage). It generates a new synthetic SWMM INP from allowlisted parameters and exercises the native `V1.target_setting` actuator while observing `JT.depth`. See [topology matrix validation](https://github.com/Hu-py/WaterArena-Lab/actions/runs/46821354345) and [complete dispatch-to-native-run validation](https://github.com/Hu-py/WaterArena-Lab/actions/runs/46823083398). All generated forcing/parameters are synthetic and uncalibrated; successful execution is not scientific acceptance.

## Additional component experiments

- [Reservoir-to-field irrigation exchange](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/reservoir-irrigation.yml): native MORL release constrains dated DSSAT irrigation schedules, with a typed daily water-volume split and bypass check. This is a one-way boundary, not crop feedback or complete farm water balance.
- [Individual native ASM1 reactor chains](https://github.com/Hu-py/WaterArena-Lab/actions/workflows/reactor-chain.yml): alternative serial vessel layouts at fixed total volume. Not a complete BSM2 plant. Check each workflow's actual result before treating it as verified.
- `waterlab/physical_ports.py`: strict UTC interval, water-volume, unit and split contracts; unsupported rates and implicit time conversion are rejected.
