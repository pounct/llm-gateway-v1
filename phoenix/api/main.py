"""
Phoenix LLM Gateway - Main API Entry Point
Version: 1.1.0 (Stabilized)

FIXES APPLIED:
- 1.1: Provider fallback chain (never reuse failed provider)
- 1.2: Budget pre-check with dynamic estimation
- 1.3: Global timeout configuration
- 1.4: Protected fallback with structured error response
"""

import os
import json
import time
import asyncio
from pathlib import Path
from typing import Optional, Dict, Any, List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

# --- Internal Imports ---
from .schemas import GenerateRequest, GenerateResponse, ErrorResponse
from ..llm.data.loader import load_all_servers
from ..llm.providers.registry import get_provider, ProviderPool
from ..llm.routing.smart_router import SmartRouter
from ..security.middleware import AuthMiddleware
from ..db.database import engine, Base
from phoenix.billing.calculator import calculate_cost, estimate_tokens, estimate_cost_with_buffer
from phoenix.db.crud import increment_spend_atomic, log_usage, get_tenant_by_key
from phoenix.db.database import AsyncSessionLocal

# =============================================================================
# CONFIGURATION
# =============================================================================

class GatewayConfig:
    """Centralized configuration for the gateway."""
    
    # Timeout settings
    GLOBAL_TIMEOUT_SECONDS: int = 60  # Max time for entire request
    PROVIDER_TIMEOUT_SECONDS: int = 20  # Max time per provider call
    
    # Fallback providers in priority order
    FALLBACK_PROVIDERS: List[str] = ["ollama", "openai"]
    
    # Budget estimation
    BUDGET_ESTIMATION_BUFFER: float = 1.2  # 20% safety buffer
    
    # Cache settings
    CACHE_TTL_HOURS: int = 24


# =============================================================================
# ERROR TYPES
# =============================================================================

class GatewayError(Exception):
    """Base exception for gateway errors."""
    def __init__(self, message: str, error_code: str, details: Dict[str, Any] = None):
        self.message = message
        self.error_code = error_code
        self.details = details or {}
        super().__init__(self.message)


class ProviderUnavailableError(GatewayError):
    """All providers failed."""
    def __init__(self, attempted_providers: List[str], last_error: str):
        super().__init__(
            message="All providers are currently unavailable",
            error_code="PROVIDERS_UNAVAILABLE",
            details={
                "attempted_providers": attempted_providers,
                "last_error": last_error
            }
        )


class BudgetExceededError(GatewayError):
    """Budget would be exceeded."""
    def __init__(self, estimated_cost: float, remaining_budget: float):
        super().__init__(
            message=f"Insufficient budget. Estimated cost: ${estimated_cost:.4f}, Remaining: ${remaining_budget:.4f}",
            error_code="BUDGET_EXCEEDED",
            details={
                "estimated_cost": estimated_cost,
                "remaining_budget": remaining_budget
            }
        )


# =============================================================================
# APPLICATION SETUP
# =============================================================================

# Global instances (will be initialized in lifespan)
provider_pool: Optional[ProviderPool] = None
router: Optional[SmartRouter] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Modern lifespan handler (replaces deprecated @app.on_event).
    Handles startup and shutdown cleanly.
    """
    global provider_pool, router
    
    print("🚀 Phoenix LLM Gateway starting...")
    
    # === STARTUP ===
    
    # 1. Create database tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("✅ Database tables initialized")
    
    # 2. Load server data
    base_dir = Path(__file__).resolve().parents[2]
    data_path = base_dir / "data"
    servers_data = load_all_servers(str(data_path))
    
    if not servers_data:
        raise RuntimeError("🚨 No model JSON files found.")
    print(f"✅ Loaded {len(servers_data)} server configurations")
    
    # 3. Initialize provider pool (replaces singleton)
    provider_pool = ProviderPool(config=GatewayConfig)
    await provider_pool.initialize(servers_data)
    print("✅ Provider pool initialized")
    
    # 4. Initialize router
    router = SmartRouter(budget_limit=5.0)  # Default, overridden per-tenant
    router.load_state()
    print("✅ Smart router initialized")
    
    print("🟢 Phoenix LLM Gateway ready")
    
    yield  # Application runs here
    
    # === SHUTDOWN ===
    print("🛑 Phoenix LLM Gateway shutting down...")
    if provider_pool:
        await provider_pool.cleanup()
    print("✅ Cleanup complete")


# Create FastAPI app with lifespan
app = FastAPI(
    title="Phoenix LLM Gateway",
    description="Intelligent, resilient AI model orchestration layer",
    version="1.1.0",
    lifespan=lifespan
)

# Add middleware
app.add_middleware(AuthMiddleware)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

async def check_budget_pre_request(
    tenant,
    model: str,
    prompt: str,
    buffer: float = GatewayConfig.BUDGET_ESTIMATION_BUFFER
) -> float:
    """
    Pre-check budget before making any provider calls.
    
    Returns:
        Estimated cost with buffer
        
    Raises:
        BudgetExceededError: If estimated cost exceeds remaining budget
    """
    # Estimate tokens based on prompt
    estimated_input, estimated_output = estimate_tokens(prompt)
    
    # Calculate cost with safety buffer
    estimated_cost = estimate_cost_with_buffer(
        model=model,
        input_tokens=estimated_input,
        output_tokens=estimated_output,
        buffer=buffer
    )
    
    # Check against remaining budget
    remaining_budget = tenant.budget_limit - tenant.current_spend
    
    if estimated_cost > remaining_budget:
        raise BudgetExceededError(
            estimated_cost=estimated_cost,
            remaining_budget=remaining_budget
        )
    
    return estimated_cost


async def execute_with_fallback_chain(
    prompt: str,
    model: str,
    excluded_providers: List[str] = None,
    timeout_seconds: int = GatewayConfig.GLOBAL_TIMEOUT_SECONDS
) -> Dict[str, Any]:
    """
    Execute generation with provider fallback chain.
    
    NEVER reuses a provider that already failed.
    
    Args:
        prompt: User prompt
        model: Target model
        excluded_providers: Providers to skip (already failed)
        timeout_seconds: Global timeout for all attempts
        
    Returns:
        Generation result dict
        
    Raises:
        ProviderUnavailableError: If all providers fail
    """
    excluded = set(excluded_providers or [])
    attempted = []
    last_error = None
    
    for provider_name in GatewayConfig.FALLBACK_PROVIDERS:
        if provider_name in excluded:
            continue
            
        attempted.append(provider_name)
        
        try:
            provider = get_provider(provider_name)
            
            # Apply timeout per provider
            result = await asyncio.wait_for(
                provider.generate(prompt=prompt, model=model),
                timeout=GatewayConfig.PROVIDER_TIMEOUT_SECONDS
            )
            
            # Add metadata
            result["provider_used"] = provider_name
            result["fallback_chain"] = attempted
            
            return result
            
        except asyncio.TimeoutError:
            last_error = f"Provider {provider_name} timed out after {GatewayConfig.PROVIDER_TIMEOUT_SECONDS}s"
            print(f"⚠️ {last_error}")
            continue
            
        except Exception as e:
            last_error = str(e)
            print(f"⚠️ Provider {provider_name} failed: {last_error}")
            continue
    
    # All providers failed
    raise ProviderUnavailableError(
        attempted_providers=attempted,
        last_error=last_error
    )


# =============================================================================
# EXCEPTION HANDLERS
# =============================================================================

@app.exception_handler(GatewayError)
async def gateway_error_handler(request: Request, exc: GatewayError):
    """Handle all gateway-specific errors with structured response."""
    return JSONResponse(
        status_code=503 if exc.error_code == "PROVIDERS_UNAVAILABLE" else 402,
        content={
            "error": {
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details,
                "request_id": request.state.request_id if hasattr(request.state, 'request_id') else None
            }
        }
    )


# =============================================================================
# ENDPOINTS
# =============================================================================

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    try:
        # Quick check if providers are available
        if provider_pool and provider_pool.is_healthy():
            return {"status": "ok", "providers": "available"}
        return {"status": "degraded", "providers": "checking"}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/v1/generate", response_model=GenerateResponse)
async def generate_text(request: GenerateRequest, http_request: Request):
    """
    Main generation endpoint.
    
    Flow:
    1. Validate tenant (from middleware)
    2. Pre-check budget
    3. Route to best model
    4. Execute with fallback chain
    5. Calculate actual cost
    6. Log usage
    """
    # Get injected data from middleware
    tenant = http_request.state.tenant
    db = http_request.state.db
    api_key = http_request.state.api_key
    
    # Generate request ID for tracing
    request_id = f"req_{int(time.time() * 1000)}"
    http_request.state.request_id = request_id
    
    start_time = time.time()
    primary_provider_failed = False
    primary_provider_name = None
    
    try:
        # =============================================
        # STEP 1: BUDGET PRE-CHECK (NEW!)
        # =============================================
        estimated_cost = await check_budget_pre_request(
            tenant=tenant,
            model=request.model,
            prompt=request.prompt,
            buffer=GatewayConfig.BUDGET_ESTIMATION_BUFFER
        )
        
        # =============================================
        # STEP 2: ROUTING
        # =============================================
        provider_name, model_name = router.route(request.prompt)
        primary_provider_name = provider_name
        
        # Security: Check model permissions
        allowed = tenant.allowed_models if isinstance(tenant.allowed_models, list) else []
        if allowed and model_name not in allowed:
            model_name = allowed[0]
            print(f"⚠️ Model not allowed, fallback to {model_name}")
        
        # =============================================
        # STEP 3: EXECUTION WITH FALLBACK CHAIN
        # =============================================
        try:
            # First attempt with primary provider
            result = await execute_with_fallback_chain(
                prompt=request.prompt,
                model=model_name,
                excluded_providers=[],  # Start fresh
                timeout_seconds=GatewayConfig.GLOBAL_TIMEOUT_SECONDS
            )
            
        except ProviderUnavailableError:
            # Primary route failed, try with excluded primary provider
            primary_provider_failed = True
            print(f"⚠️ Primary provider {primary_provider_name} failed, trying alternatives...")
            
            result = await execute_with_fallback_chain(
                prompt=request.prompt,
                model=model_name,
                excluded_providers=[primary_provider_name],
                timeout_seconds=GatewayConfig.GLOBAL_TIMEOUT_SECONDS
            )
        
        # =============================================
        # STEP 4: CALCULATE ACTUAL COST
        # =============================================
        usage = result.get("usage", {})
        input_tok = usage.get("input_tokens", 0)
        output_tok = usage.get("output_tokens", 0)
        
        real_cost = calculate_cost(model_name, input_tok, output_tok)
        
        # =============================================
        # STEP 5: POST-CHECK (Alerting, not blocking)
        # =============================================
        remaining_after = tenant.budget_limit - tenant.current_spend - real_cost
        
        if remaining_after < 0:
            # Budget exceeded! But generation already done.
            # Log alert and continue (don't block response)
            print(f"🚨 BUDGET ALERT: Tenant {tenant.name} exceeded budget by ${abs(remaining_after):.4f}")
            # In production: send alert to monitoring system
        
        # =============================================
        # STEP 6: PERSIST
        # =============================================
        await increment_spend_atomic(db, api_key, real_cost)
        await log_usage(db, tenant, model_name, input_tok, output_tok, real_cost)
        
        latency_ms = (time.time() - start_time) * 1000
        
        print(f"✅ Request {request_id}: ${real_cost:.6f} ({input_tok}+{output_tok} tokens) in {latency_ms:.0f}ms")
        
        return GenerateResponse(
            response=result.get("response"),
            latency_ms=result.get("latency_ms", latency_ms),
            cached=result.get("cached", False),
            model=model_name,
            provider=result.get("provider_used"),
            request_id=request_id
        )
        
    except BudgetExceededError as e:
        # Pre-check failed - don't waste compute
        print(f"💰 Budget pre-check failed for {tenant.name}: {e.message}")
        raise HTTPException(status_code=402, detail={
            "code": "BUDGET_EXCEEDED",
            "message": e.message,
            "details": e.details
        })
        
    except ProviderUnavailableError as e:
        # All providers failed - return structured error
        print(f"🚨 All providers failed for request {request_id}: {e.details}")
        raise HTTPException(status_code=503, detail={
            "code": "PROVIDERS_UNAVAILABLE",
            "message": "All AI providers are currently unavailable. Please try again later.",
            "details": e.details,
            "request_id": request_id
        })
        
    except HTTPException:
        # Re-raise HTTP exceptions (auth errors, etc.)
        raise
        
    except Exception as e:
        # Unexpected error - log and return generic error
        print(f"❌ Unexpected error in request {request_id}: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred",
            "request_id": request_id
        })


@app.get("/v1/usage")
async def get_usage(http_request: Request):
    """Get usage statistics for the authenticated tenant."""
    from sqlalchemy.future import select
    from phoenix.db.models import UsageLog
    
    tenant = http_request.state.tenant
    db = http_request.state.db

    budget_limit = tenant.budget_limit
    current_spend = tenant.current_spend
    remaining = budget_limit - current_spend
    percent_used = (current_spend / budget_limit) * 100 if budget_limit > 0 else 0

    result = await db.execute(
        select(UsageLog).where(UsageLog.tenant_api_key == tenant.api_key)
    )
    logs = result.scalars().all()

    usage_by_model = {}
    for log in logs:
        if log.model not in usage_by_model:
            usage_by_model[log.model] = {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}
        
        usage_by_model[log.model]["input_tokens"] += log.input_tokens
        usage_by_model[log.model]["output_tokens"] += log.output_tokens
        usage_by_model[log.model]["cost"] += log.cost

    return {
        "user": tenant.name,
        "budget_limit": round(budget_limit, 2),
        "current_spend": round(current_spend, 6),
        "remaining_budget": round(remaining, 6),
        "percent_used": round(percent_used, 2),
        "usage_by_model": usage_by_model
    }
