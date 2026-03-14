# Frontend Reconciliation Guide

## Purpose

This document describes the hybrid routing layer added on top of the existing agent router.

The backend still selects an agent as the execution target. In parallel, it now exposes:

- task family
- complexity score and tier
- advisory model assignment
- optional decomposition
- frontend-friendly dashboard summary endpoints

This lets the frontend reconcile the original agent-routing UI with the newer complexity-and-model-routing narrative without changing the backend's execution model.

---

## Scope and Backward Compatibility

- `POST /route` is still the primary route endpoint.
- Existing fields such as `primary`, `alternatives`, `routing_strategy`, and `cache_hit` are unchanged.
- New route metadata is additive.
- Advisory model assignment does not invoke Anthropic or OpenAI.
- Existing clients can continue reading the old fields only.

---

## Advisory Model Registry

| Task Family | Complexity Tier | Model ID | Provider | Reasoning Level |
|---|---|---|---|---|
| `coding` | `simple` | `claude-haiku-4.6` | `anthropic` | `null` |
| `coding` | `standard` | `chatgpt-5.3-codex` | `openai` | `low` |
| `coding` | `complex` | `chatgpt-5.3-codex` | `openai` | `medium` |
| `coding` | `expert` | `chatgpt-5.3-codex` | `openai` | `high` |
| `reasoning` | `simple` | `claude-sonnet-4.6` | `anthropic` | `null` |
| `reasoning` | `standard` | `chatgpt-5.4` | `openai` | `low` |
| `reasoning` | `complex` | `chatgpt-5.4` | `openai` | `medium` |
| `reasoning` | `expert` | `chatgpt-5.4` | `openai` | `high` |
| `general` | `simple` | `claude-haiku-4.6` | `anthropic` | `null` |
| `general` | `standard` | `claude-sonnet-4.6` | `anthropic` | `null` |
| `general` | `complex` | `claude-sonnet-4.6` | `anthropic` | `null` |
| `general` | `expert` | `claude-opus-4.6` | `anthropic` | `null` |

---

## Task Profiling Rules

### Task family

- `coding`
  - code fences, filenames, stack traces, or strong coding/debug/test/schema/build cues
- `reasoning`
  - planning, comparison, tradeoff, research, explanation, and multi-step analytical prompts without hard code-only signals
- `general`
  - everything else

### Complexity

- Score range: `0.0` to `1.0`
- Tiers:
  - `simple`: `0.00-0.24`
  - `standard`: `0.25-0.49`
  - `complex`: `0.50-0.74`
  - `expert`: `0.75-1.00`
- Score inputs:
  - prompt length
  - multi-step structure
  - analytical language
  - technical language

### Decomposition

- Returned when the task is sufficiently complex or clearly multi-step
- `subtasks` is capped at 5 items
- `multi_step=false` means the frontend should hide or collapse the decomposition view

---

## Enriched `POST /route`

### Example response

```json
{
  "request_id": "7d61dca8-f807-44e8-91f5-70ed55b8a8b7",
  "routing_strategy": "combined",
  "cache_hit": false,
  "primary": {
    "agent_id": "code-reviewer",
    "agent_name": "Code Reviewer",
    "confidence": 0.86,
    "reasoning": "Combined semantic + bandit score.",
    "scores": {
      "rule": null,
      "semantic": 0.82,
      "bandit": 0.91,
      "combined": 0.86
    }
  },
  "alternatives": [
    {
      "agent_id": "planner",
      "agent_name": "Planner",
      "confidence": 0.53,
      "reasoning": "Combined semantic + bandit score.",
      "scores": {
        "rule": null,
        "semantic": 0.48,
        "bandit": 0.57,
        "combined": 0.53
      }
    }
  ],
  "task_profile": {
    "family": "coding",
    "signals": ["filename", "coding_keywords", "multi_step_markers"]
  },
  "complexity": {
    "score": 0.67,
    "tier": "complex",
    "signals": ["filename", "coding_keywords", "multi_step", "technical"]
  },
  "model_assignment": {
    "model_id": "chatgpt-5.3-codex",
    "provider": "openai",
    "reasoning_level": "medium",
    "advisory": true,
    "rationale": "coding task with complex complexity.",
    "task_family": "coding"
  },
  "decomposition": {
    "multi_step": true,
    "subtasks": [
      "Inspect the failing API route",
      "Update the schema assumptions",
      "Add or fix the tests",
      "Explain the rollout risks"
    ]
  }
}
```

### Frontend mapping

| Backend field | Frontend usage |
|---|---|
| `primary` | Existing chosen-agent panel |
| `alternatives` | Existing alternatives UI |
| `task_profile.family` | Task family badge or chip |
| `complexity.score` | Detailed meter or tooltip |
| `complexity.tier` | Main complexity badge |
| `model_assignment.model_id` | Advisory model display |
| `model_assignment.provider` | Provider icon or text |
| `model_assignment.reasoning_level` | Reasoning badge for ChatGPT models |
| `decomposition.multi_step` | Expand/collapse affordance |
| `decomposition.subtasks` | Subtask list |

---

## Dashboard Endpoints

### `GET /dashboard/summary`

Use this for:

- hero status cards
- embed provider
- request throughput snapshot
- latency snapshot
- cache hit rate
- feedback queue depth
- most common strategy
- top advisory model

Suggested frontend hook:
- `useDashboardSummary`

Recommended refresh:
- every 15 seconds

### `GET /dashboard/activity`

Use this for:

- recent routing feed
- filtering by model, family, or strategy on the client side
- alternatives display

Suggested frontend hook:
- `useRecentRoutingActivity`

Recommended refresh:
- every 10 seconds

### `GET /dashboard/scaling`

Use this for:

- curated scaling and benchmark evidence
- stale/missing-data messaging
- simulation interpretation cards

Suggested frontend hook:
- `useScalingEvidence`

Recommended refresh:
- on page load
- manual refresh only after that

---

## Partial, Stale, and Unavailable States

### Partial backend data

- Show available cards first
- Do not block the whole dashboard if one `dashboard/*` endpoint fails
- Keep the last successful response in client state if possible

### Stale scaling data

- Treat `status="stale"` or `item.stale=true` as a warning state
- Render the artifact anyway
- Show the timestamp and a "stale evidence" message

### Missing scaling artifacts

- Treat `status="missing"` as a degraded but non-fatal state
- Keep the scaling section visible with explanatory empty-state copy

### Backend unavailable

- If `GET /dashboard/summary` fails, fall back to the existing health/readiness hooks if available
- If route requests fail, surface the transport error separately from validation errors

---

## Hook and View Reconciliation

### `useRouteTask`

Update to read and store:

- `task_profile`
- `complexity`
- `model_assignment`
- `decomposition`

Recommended UI additions:

- task family badge
- complexity tier badge
- advisory model callout
- reasoning level badge when present
- optional "task breakdown" section

### Existing health/readiness hooks

- Keep them if already in place
- Prefer `GET /dashboard/summary` for the top-level dashboard hero because it consolidates the live operational snapshot

### Agent and rule hooks

- `GET /agents` and `GET /agents/rules` stay useful for inventory panels
- Continue polling these less frequently than the live summary

---

## Persistence and Data Provenance

The backend now persists these route fields to `routing_log`:

- `complexity_score`
- `complexity_tier`
- `task_family`
- `assigned_model`
- `assigned_provider`
- `assigned_reasoning_level`

This is what powers:

- `GET /dashboard/activity`
- top advisory model in `GET /dashboard/summary`
- future frontend drill-downs without parsing raw logs

---

## Implementation Notes for the Frontend Team

- Do not infer provider or reasoning level from the model name. Read the explicit fields.
- Do not assume decomposition is always present or non-empty.
- Treat advisory model assignment as product metadata, not as proof that the backend executed that model.
- Preserve support for old route fields during rollout so the UI can be deployed incrementally.
