# agent-router

This repository currently contains the **root prompt set and build plan** for the Agent Router service.

## Contents

- `START-HERE.md` — entry point for the workflow
- `P00-skeleton.md` … `P15-eval.md` — dependency-ordered root prompts that can be split across branches
- `AGENT-ROUTER-PROGRESS-TEMPLATE.md` — progress/state template used during execution

## Current repo state

The repository is currently **documentation-first**. The service code, Docker assets, and infrastructure files described in the phase docs may need to be **created if missing** rather than updated in place.

## Execution notes

- Treat the root prompt files as a dependency graph, not a one-file-at-a-time queue.
- Recommended branch plan:
- Shared base branch: `P00 -> P01 -> P02 -> P03`
- Stream 1, foundation-serving branch: `P09 -> P10` after Streams 2 and 3 are merged into it
- Stream 2, routing-intelligence branch: `P04 -> P06 -> P08`
- Stream 3, rules-delivery branch: `P05 -> P07`, then `P11 -> P12 -> P13 -> P14 -> P15` after Stream 1 lands
- Do not wait for a single branch to finish all 16 prompts before merging. Later prompts depend on intermediate integration points.
- Unless a phase explicitly says otherwise, shell snippets are shown in **bash-style syntax**. On Windows/PowerShell, use the equivalent commands or run them in a POSIX-compatible shell.
- The eval harness described in `P15` lives under `./eval/` so it can be committed with the rest of the work while remaining isolated from the main service package.

## Start

Open [./START-HERE.md](./START-HERE.md).
