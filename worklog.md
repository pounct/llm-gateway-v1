# Phoenix LLM Gateway - Stabilization Worklog

## Project Overview
- **Goal**: Stabilize Phoenix LLM Gateway before building Agentic System and GSTMFS
- **Approach**: Failure-scenario driven fixes, minimal refactoring
- **Priority**: Stability > Code Architecture > Scalability

---

## Architecture Summary

```
Phoenix LLM Gateway (Model Orchestration Layer)
├── api/main.py - FastAPI entry point
├── llm/
│   ├── providers/ - Provider abstraction
│   │   ├── registry.py - Provider factory (FIXED: ProviderPool class)
│   │   ├── smart_ollama_provider.py - Ollama with cache + scoring
│   │   └── openai_provider.py - OpenAI integration
│   ├── routing/
│   │   ├── smart_router.py - Intent → Model selection
│   │   └── classifier.py - Prompt classification
│   ├── strategy/
│   │   ├── scoring_engine.py - Server scoring
│   │   └── retry_manager.py - Fallback logic
│   ├── monitoring/
│   │   └── server_monitor.py - Health tracking
│   ├── caching/
│   │   └── semantic_cache.py - Vector cache (FIXED: best-match + TTL)
│   └── embeddings/
│       └── local_embedder.py - SentenceTransformer
├── security/
│   └── middleware.py - Auth + Budget check
├── billing/
│   ├── calculator.py - Cost calculation (FIXED: pre-check estimation)
│   └── pricing.py - Pricing data
└── db/
    ├── models.py - Tenant, UsageLog
    └── crud.py - DB operations
```

---

## Failure Scenarios Identified

| # | Scenario | Severity | Status |
|---|----------|----------|--------|
| 1 | Provider Fallback to SAME provider | CRITICAL | ✅ FIXED |
| 2 | Budget check post-generation (waste) | CRITICAL | ✅ FIXED |
| 3 | Timeout cascade (90s+ total) | CRITICAL | ✅ FIXED |
| 4 | Fallback unprotected (500 error) | CRITICAL | ✅ FIXED |
| 5 | Cache first-match (not best-match) | MODERATE | ✅ FIXED |
| 6 | Health check provider-level only | MAJOR | PENDING |
| 7 | No structured error responses | MODERATE | ✅ FIXED |

---

## Decisions Made

### Q1: Fallback Strategy
- ✅ List of fallback providers: `["ollama", "openai"]`
- ✅ Never reuse failed provider
- ✅ Clear error if all fail

### Q2: Budget Strategy
- ✅ Pre-check with dynamic estimation (1.2x buffer)
- ✅ Post-check for alerting (not blocking)

### Q3: Timeout
- ✅ Global: 60s per client request
- ✅ Provider: 20s per server call
- ✅ Cancellation token support

### Q4: Cache
- ✅ TTL: 24h
- ✅ Model-change invalidation
- ✅ Best-match retrieval
- ✅ Embedding versioning

---

## Correction Log

### Phase 1: Critical Stability Fixes

#### Task 1.1: Provider Fallback Chain ✅
- **File**: `api/main.py`, `llm/providers/registry.py`
- **Change**: Implemented ProviderPool class with fallback chain
- **Details**:
  - `execute_with_fallback_chain()` function never reuses failed provider
  - `ProviderPool` class replaces global singleton
  - Excluded providers list tracked and respected
- **Status**: COMPLETED

#### Task 1.2: Budget Pre-check ✅
- **File**: `api/main.py`, `billing/calculator.py`
- **Change**: Added pre-check with token estimation
- **Details**:
  - `estimate_tokens()` function for dynamic token estimation
  - `estimate_cost_with_buffer()` with 1.2x safety factor
  - `check_budget_pre_request()` validates before any provider call
  - Post-check remains for alerting only
- **Status**: COMPLETED

#### Task 1.3: Timeout Configuration ✅
- **File**: `api/main.py`
- **Change**: Global timeout + provider timeout
- **Details**:
  - `GatewayConfig.GLOBAL_TIMEOUT_SECONDS = 60`
  - `GatewayConfig.PROVIDER_TIMEOUT_SECONDS = 20`
  - `asyncio.wait_for()` wraps provider calls
- **Status**: COMPLETED

#### Task 1.4: Fallback Protection ✅
- **File**: `api/main.py`
- **Change**: Protected fallback with structured error response
- **Details**:
  - `ProviderUnavailableError` exception type
  - `gateway_error_handler` for structured JSON responses
  - Request ID tracking for debugging
- **Status**: COMPLETED

### Phase 2: Moderate Fixes

#### Task 2.1: Cache Best-Match ✅
- **File**: `llm/caching/semantic_cache.py`
- **Change**: Best-match retrieval, TTL, model invalidation
- **Details**:
  - Returns BEST match above threshold, not first match
  - 24-hour TTL with automatic expiration
  - `invalidate_model()` for model-change invalidation
  - Embedding version tracking
  - LRU eviction when max size reached
  - `CacheEntry` dataclass with metadata
- **Status**: COMPLETED

#### Task 2.2: Model-Level Health Check
- **File**: `llm/routing/smart_router.py`, `llm/monitoring/server_monitor.py`
- **Change**: Track model availability per server
- **Status**: PENDING (requires additional context from user)

---

## Files Modified

| File | Changes |
|------|---------|
| `phoenix/api/main.py` | Complete rewrite with fallback chain, timeout, budget pre-check, error handling |
| `phoenix/api/schemas.py` | Added request_id, provider fields, ErrorResponse model |
| `phoenix/llm/providers/registry.py` | ProviderPool class replaces singleton, lifecycle management |
| `phoenix/llm/caching/semantic_cache.py` | Best-match, TTL, model invalidation, embedding versioning |
| `phoenix/billing/calculator.py` | Token estimation, cost with buffer |
| `phoenix/billing/pricing.py` | Complete pricing data structure |

---

## New Files Created

| File | Purpose |
|------|---------|
| `phoenix/api/main.py` | Main entry point (stabilized) |
| `phoenix/api/schemas.py` | Request/response models |
| `phoenix/llm/providers/registry.py` | Provider pool management |
| `phoenix/llm/caching/semantic_cache.py` | Improved semantic cache |
| `phoenix/billing/calculator.py` | Cost calculation with estimation |
| `phoenix/billing/pricing.py` | Pricing data |

---

## Remaining Work

### Priority: Medium
- [ ] Model-level health check (Task 2.2)
- [ ] Update `smart_ollama_provider.py` to use new cache
- [ ] Integration testing of fallback chain
- [ ] Add metrics/monitoring hooks

### Priority: Low (Future)
- [ ] Circuit breaker pattern for providers
- [ ] Distributed cache support (Redis)
- [ ] Multi-tenant isolation improvements

---
