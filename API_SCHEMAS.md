# Agent Router — API Schemas

## Endpoints

### `GET /healthz`
**Response** `200`
```json
{ "status": "alive" }
```

---

### `GET /readyz`
**Response** `200` (ready) or `503` (starting)
```json
{
  "status": "ok" | "starting",
  "components": {
    "embedding": { "provider": "mock" | "onnx_local", "status": "ok" },
    "database":  { "status": "ok" }
  }
}
```

---

### `POST /route`
Rate-limited (configurable RPS).

**Request body**
```json
{
  "task": "string (1–8192 chars, required)",
  "context": {
    "user_id":    "string | null",
    "session_id": "string | null",
    "metadata":   "object | null",
    "tags":       ["string"]
  },
  "options": {
    "top_k":   3,
    "dry_run": false
  }
}
```

**Response** `200`
```json
{
  "request_id":       "uuid",
  "routing_strategy": "combined" | "semantic_only" | "bandit_only" | "rule_exclusive" | "rule_prepend" | "cache_hit",
  "cache_hit":        false,
  "primary": {
    "agent_id":   "string",
    "agent_name": "string",
    "confidence": 0.0,
    "reasoning":  "string",
    "scores": {
      "rule":     null,
      "semantic": null,
      "bandit":   null,
      "combined": null
    }
  },
  "alternatives": []
}
```

`alternatives` contains up to `top_k - 1` entries with the same shape as `primary`.

**Errors**
- `429` — rate limit exceeded
- `504` — routing pipeline timed out

---

### `POST /feedback`
**Request body**
```json
{
  "request_id":    "uuid (from /route response)",
  "agent_id":      "string",
  "outcome":       "success" | "failure" | "escalated" | "skipped",
  "latency_ms":    null,
  "quality_score": null
}
```

`quality_score` must be `null` or a float in `[0.0, 1.0]`.

**Response** `200`
```json
{
  "accepted":              true,
  "queued_for_processing": true,
  "request_id":            "uuid"
}
```

**Errors**
- `404` — unknown `request_id`
- `410` — routing log entry is too old (staleness window is server-configured)

---

### `GET /agents`
**Response** `200`
```json
[
  {
    "agent_id":       "string",
    "name":           "string",
    "description":    "string",
    "tags":           ["string"],
    "anchor_phrases": ["string"]
  }
]
```

---

### `GET /agents/{agent_id}`
**Response** `200` — same shape as a single element from `GET /agents`.

**Errors**
- `404` — agent not found

---

### `PUT /agents/{agent_id}`
Creates if not exists; updates if exists. Triggers background anchor re-embedding.

**Request body**
```json
{
  "name":           "string",
  "description":    "string",
  "tags":           ["string"],
  "anchor_phrases": ["string"]
}
```

**Response** `200`
```json
{ "agent_id": "string" }
```

---

### `DELETE /agents/{agent_id}`
Removes agent from DB, bandit state, rule set, and in-memory routing state.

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
    "id":        "uuid",
    "rule_type": "keyword_match" | "regex_match" | "metadata_equals" | "tag_any" | "always",
    "effect":    "exclusive" | "prepend",
    "agent_id":  "string",
    "pattern":   "string | null",
    "priority":  10
  }
]
```

---

### `PUT /agents/rules`
**Request body**
```json
{
  "rule_type": "keyword_match" | "regex_match" | "metadata_equals" | "tag_any" | "always",
  "effect":    "exclusive" | "prepend",
  "agent_id":  "string",
  "pattern":   "string | null",
  "priority":  10
}
```

`pattern` is required (and validated as a valid regex) when `rule_type` is `regex_match`.

**Response** `200`
```json
{ "id": "uuid" }
```

**Errors**
- `422` — `regex_match` rule with missing or invalid pattern

---

### `GET /metrics`
Prometheus text format (`text/plain; version=0.0.4`). Not intended for frontend consumption.

---

## Enums

| Enum | Values |
|---|---|
| `RoutingStrategy` | `combined`, `semantic_only`, `bandit_only`, `rule_exclusive`, `rule_prepend`, `cache_hit` |
| `RuleType` | `keyword_match`, `regex_match`, `metadata_equals`, `tag_any`, `always` |
| `RuleEffect` | `exclusive`, `prepend` |
| `OutcomeEnum` | `success`, `failure`, `escalated`, `skipped` |

---

## Notes

- **No authentication** is enforced on any endpoint.
- `dry_run: true` on `POST /route` runs scoring but skips DB write and metric emission — useful for UI preview flows.
- `top_k` (range `1–10`, default `3`) controls how many alternatives are returned alongside the primary recommendation.
- `context.metadata` (free-form key-value object) and `context.tags` (string array) influence routing when `metadata_equals` or `tag_any` rules are configured on the server.
- `GET /agents/rules` flattens multi-agent rules to a single `agent_id` (the first entry). The DB supports multiple agent IDs per rule but the API currently surfaces only one.
