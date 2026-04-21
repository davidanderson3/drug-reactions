# Pipelines

This repo is now surfaced around the two active workflows:

- `glp1_onsides/`: current GLP-1 OnSIDES label-evidence pipeline
- `glp1_offsides/`: current GLP-1 OFFSIDES reporting-signal pipeline
- `glp1_faers/`: canonical GLP-1 FAERS mapping/report pipeline

Each pipeline folder groups:

- `inputs/`: key reference inputs
- `scripts/`: entry points and core build steps
- `outputs/`: current artifacts you are likely to inspect

Older cross-cutting or legacy outputs have been moved under `outputs/archive/`.
