# Agent Router - API Schemas

## Overview

The service still routes tasks to agents, but `POST /route` now also returns a hybrid compatibility layer for frontend use:

- `task_profile`
- `complexity`
- `model_assignment`
- `decomposition`

Model assignment is advisory only. The chosen agent remains the execution truth.

---

## Endpoints

### `GET /healthz`
**Response** `200`
```json
{ "status": "alive" }
```

---

### `GET /readyz`
**Response** `200` or `503`
```json
{
  "status": "ok" | "starting" | "error",
  "components": {
    "embedding": { "provider": "mock" | "onnx_local", "status": "ok" | "starting" },
    "database":  { "backend": "sqlite+aiosqlite" | "postgresql+asyncpg", "status": "ok" | "starting" | "error" },
    "cache":     { "backend": "mem" | "redis", "status": "ok" | "starting" | "error" }
  }
}
```

---

### `POST /route`
Rate-limited.

**Request body**
```json
{
  "task": "string (1-8192 chars, required)",
  "context": {
    "user_id": "string | null",
    "session_id": "string | null",
    "metadata": "object | null",
    "tags": ["string"]
  },
  "options": {
    "top_k": 3,
    "dry_run": false
  }
}
```

**Response** `200`
```json
{
  "request_id": "uuid",
  "routing_strategy": "combined" | "semantic_only" | "bandit_only" | "rule_exclusive" | "rule_prepend" | "cache_hit",
  "cache_hit": false,
  "primary": {
    "agent_id": "string",
    "agent_name": "string",
    "confidence": 0.0,
    "reasoning": "string",
    "scores": {
      "rule": null,
      "semantic": null,
      "bandit": null,
      "combined": null
    }
  },
  "alternatives": [],
  "task_profile": {
    "family": "general" | "reasoning" | "coding",
    "signals": ["string"]
  },
  "complexity": {
    "score": 0.0,
    "tier": "simple" | "standard" | "complex" | "expert",
    "signals": ["string"]
  },
  "model_assignment": {
    "model_id": "claude-haiku-4.6" | "claude-sonnet-4.6" | "claude-opus-4.6" | "chatgpt-5.4" | "chatgpt-5.3-codex",
    "provider": "anthropic" | "openai",
    "reasoning_level": null | "low" | "medium" | "high",
    "advisory": true,
    "rationale": "string",
    "task_family": "general" | "reasoning" | "coding"
  },
  "decomposition": {
    "multi_step": false,
    "subtasks": ["string"]
  }
}
```

**Notes**
- Existing route fields are preserved for backward compatibility.
- `dry_run: true` still skips persistence and routing metrics.
- Cache-hit responses return the same hybrid fields as non-cached responses.

**Errors**
- `429` - rate limit exceeded
- `504` - routing timed out

---

### `POST /feedback`
**Request body**
```json
{
  "request_id": "uuid",
  "agent_id": "string",
  "outcome": "success" | "failure" | "escalated" | "skipped",
  "latency_ms": null,
  "quality_score": null
}
```

**Response** `200`
```json
{
  "accepted": true,
  "queued_for_processing": true,
  "request_id": "uuid"
}
```

**Errors**
- `404` - unknown `request_id`
- `410` - stale routing log entry

---

### `GET /dashboard/summary`
Frontend-friendly operational snapshot.

**Response** `200`
```json
{
  "service_status": "alive" | "starting" | "degraded",
  "liveness_status": "alive",
  "readiness_status": "ok" | "starting" | "error",
  "components": {
    "embedding": { "provider": "mock" | "onnx_local", "status": "ok" | "starting" },
    "database": { "backend": "sqlite+aiosqlite", "status": "ok" | "error" },
    "cache": { "backend": "mem", "status": "ok" | "error" }
  },
  "embed_provider": "mock" | "onnx_local",
  "throughput": {
    "routes_last_minute": 0,
    "routes_last_five_minutes": 0
  },
  "latency_ms": {
    "avg": null,
    "p95": null
  },
  "cache": {
    "route_cache_hit_rate": null,
    "route_cache_hits_total": 0,
    "route_cache_lookups_total": 0
  },
  "feedback_queue_depth": 0,
  "most_common_routing_strategy": null,
  "top_advisory_model": null,
  "last_updated": "ISO-8601 timestamp"
}
```

---

### `GET /dashboard/activity`
Query param: `limit` in `1..50`, default `10`.

**Response** `200`
```json
{
  "total": 1,
  "items": [
    {
      "request_id": "uuid",
      "task_preview": "string",
      "chosen_agent_id": "string",
      "chosen_agent_name": "string",
      "confidence": 0.82,
      "routing_strategy": "combined",
      "task_family": "coding",
      "complexity_tier": "complex",
      "complexity_score": 0.66,
      "assigned_model": "chatgpt-5.3-codex",
      "assigned_provider": "openai",
      "assigned_reasoning_level": "medium",
      "created_at": "ISO-8601 timestamp",
      "alternatives": [
        {
          "agent_id": "string",
          "agent_name": "string",
          "confidence": 0.51,
          "rank": 2
        }
      ]
    }
  ]
}
```

---

### `GET /dashboard/scaling`
Curated scaling evidence backed by checked-in summary artifacts.

**Response** `200`
```json
{
  "status": "ok" | "partial" | "stale" | "missing",
  "last_updated": "ISO-8601 timestamp",
  "items": [
    {
      "id": "throughput-mock",
      "title": "string",
      "status": "ok" | "stale" | "missing",
      "source_file": "load_ramp_summary.json",
      "timestamp": "ISO-8601 timestamp | null",
      "stale": false,
      "interpretation": "string",
      "summary": {}
    }
  ]
}
```

---

### `GET /agents`
**Response** `200`
```json
[
  {
    "agent_id": "string",
    "name": "string",
    "description": "string",
    "tags": ["string"],
    "anchor_phrases": ["string"]
  }
]
```

---

### `GET /agents/{agent_id}`
**Response** `200`
```json
{
  "agent_id": "string",
  "name": "string",
  "description": "string",
  "tags": ["string"],
  "anchor_phrases": ["string"]
}
```

**Errors**
- `404` - agent not found

---

### `PUT /agents/{agent_id}`
**Request body**
```json
{
  "name": "string",
  "description": "string",
  "tags": ["string"],
  "anchor_phrases": ["string"]
}
```

**Response** `200`
```json
{ "agent_id": "string" }
```

---

### `DELETE /agents/{agent_id}`
**Response** `200`
```json
{ "deleted_agent_id": "string" }
```

---

### `GET /agents/rules`
**Response** `200`
```json
[
  {
    "id": "uuid",
    "rule_type": "keyword_match" | "regex_match" | "metadata_equals" | "tag_any" | "always",
    "effect": "exclusive" | "prepend",
    "agent_id": "string",
    "pattern": "string | null",
    "priority": 10
  }
]
```

---

### `PUT /agents/rules`
**Request body**
```json
{
  "rule_type": "keyword_match" | "regex_match" | "metadata_equals" | "tag_any" | "always",
  "effect": "exclusive" | "prepend",
  "agent_id": "string",
  "pattern": "string | null",
  "priority": 10
}
```

**Response** `200`
```json
{ "id": "uuid" }
```

**Errors**
- `422` - invalid regex rule

---

### `GET /metrics`
Prometheus text format.

---

## Enums

| Enum | Values |
|---|---|
| `RoutingStrategy` | `combined`, `semantic_only`, `bandit_only`, `rule_exclusive`, `rule_prepend`, `cache_hit` |
| `TaskFamily` | `general`, `reasoning`, `coding` |
| `ComplexityTier` | `simple`, `standard`, `complex`, `expert` |
| `ReasoningLevel` | `low`, `medium`, `high` |
| `ModelProvider` | `anthropic`, `openai` |
| `RuleType` | `keyword_match`, `regex_match`, `metadata_equals`, `tag_any`, `always` |
| `RuleEffect` | `exclusive`, `prepend` |
| `OutcomeEnum` | `success`, `failure`, `escalated`, `skipped` |

---

## Advisory Model Registry

| Task Family | Complexity | Advisory Model | Reasoning Level |
|---|---|---|---|
| `coding` | `simple` | `claude-haiku-4.6` | `null` |
| `coding` | `standard` | `chatgpt-5.3-codex` | `low` |
| `coding` | `complex` | `chatgpt-5.3-codex` | `medium` |
| `coding` | `expert` | `chatgpt-5.3-codex` | `high` |
| `reasoning` | `simple` | `claude-sonnet-4.6` | `null` |
| `reasoning` | `standard` | `chatgpt-5.4` | `low` |
| `reasoning` | `complex` | `chatgpt-5.4` | `medium` |
| `reasoning` | `expert` | `chatgpt-5.4` | `high` |
| `general` | `simple` | `claude-haiku-4.6` | `null` |
| `general` | `standard` | `claude-sonnet-4.6` | `null` |
| `general` | `complex` | `claude-sonnet-4.6` | `null` |
| `general` | `expert` | `claude-opus-4.6` | `null` |

---

## Compatibility Notes

- `POST /route` remains backward compatible for clients that only read agent-routing fields.
- The advisory model fields do not trigger provider calls.
- `GET /dashboard/*` endpoints are intended for frontend consumption; `GET /metrics` remains the raw Prometheus surface.
