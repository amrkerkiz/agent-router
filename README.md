# agent-router

This repository currently contains the **phase-by-phase build plan** for the Agent Router service.

## Contents

- `START-HERE.md` — entry point for the workflow
- `P00-skeleton.md` … `P15-eval.md` — ordered implementation phases
- `AGENT-ROUTER-PROGRESS-TEMPLATE.md` — progress/state template used during execution

## Current repo state

The repository is currently **documentation-first**. The service code, Docker assets, and infrastructure files described in the phase docs may need to be **created if missing** rather than updated in place.

## Execution notes

- Follow the phase docs in order.
- Unless a phase explicitly says otherwise, shell snippets are shown in **bash-style syntax**. On Windows/PowerShell, use the equivalent commands or run them in a POSIX-compatible shell.
- The eval harness described in `P15` lives under `./eval/` so it can be committed with the rest of the work while remaining isolated from the main service package.

## Start

Open [./START-HERE.md](./START-HERE.md).
