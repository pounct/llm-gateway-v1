"""
Phoenix LLM Gateway - API Schemas
Version: 1.1.0 (Stabilized)

ADDITIONS:
- request_id field for tracing
- provider field for transparency
- ErrorResponse model for structured errors
"""

from pydantic import BaseModel, Field
from typing import Optional, Dict, Any, List
from datetime import datetime


class GenerateRequest(BaseModel):
    """Request model for text generation."""
    
    prompt: str = Field(..., min_length=1, max_length=50000, description="User prompt")
    model: str = Field(default="llama3.2:latest", description="Target model")
    use_cache: bool = Field(default=True, description="Enable/disable cache")
    
    class Config:
        json_schema_extra = {
            "example": {
                "prompt": "Explain quantum computing in simple terms",
                "model": "llama3.2:latest",
                "use_cache": True
            }
        }


class GenerateResponse(BaseModel):
    """Response model for text generation."""
    
    response: str = Field(..., description="Generated text")
    latency_ms: float = Field(..., description="Total latency in milliseconds")
    cached: bool = Field(default=False, description="Whether response came from cache")
    model: str = Field(..., description="Model used for generation")
    provider: Optional[str] = Field(default=None, description="Provider that handled the request")
    request_id: Optional[str] = Field(default=None, description="Unique request ID for tracing")
    usage: Optional[Dict[str, int]] = Field(default=None, description="Token usage breakdown")
    
    class Config:
        json_schema_extra = {
            "example": {
                "response": "Quantum computing uses quantum bits...",
                "latency_ms": 1234.56,
                "cached": False,
                "model": "llama3.2:latest",
                "provider": "ollama",
                "request_id": "req_1234567890",
                "usage": {
                    "input_tokens": 15,
                    "output_tokens": 150
                }
            }
        }


class ErrorResponse(BaseModel):
    """Structured error response model."""
    
    error: Dict[str, Any] = Field(..., description="Error details")
    
    class Config:
        json_schema_extra = {
            "example": {
                "error": {
                    "code": "PROVIDERS_UNAVAILABLE",
                    "message": "All AI providers are currently unavailable",
                    "details": {
                        "attempted_providers": ["ollama", "openai"],
                        "last_error": "Connection timeout"
                    },
                    "request_id": "req_1234567890"
                }
            }
        }


class UsageResponse(BaseModel):
    """Response model for usage statistics."""
    
    user: str
    budget_limit: float
    current_spend: float
    remaining_budget: float
    percent_used: float
    usage_by_model: Dict[str, Dict[str, Any]]
    
    class Config:
        json_schema_extra = {
            "example": {
                "user": "Enterprise Corp",
                "budget_limit": 50.0,
                "current_spend": 12.345,
                "remaining_budget": 37.655,
                "percent_used": 24.69,
                "usage_by_model": {
                    "llama3:8b": {
                        "input_tokens": 5000,
                        "output_tokens": 15000,
                        "cost": 0.0
                    },
                    "gpt-4": {
                        "input_tokens": 1000,
                        "output_tokens": 3000,
                        "cost": 12.345
                    }
                }
            }
        }


class HealthResponse(BaseModel):
    """Response model for health check."""
    
    status: str = Field(..., description="Service status: ok, degraded, or error")
    providers: Optional[str] = Field(default=None, description="Provider availability")
    message: Optional[str] = Field(default=None, description="Error message if status is error")
    
    class Config:
        json_schema_extra = {
            "example": {
                "status": "ok",
                "providers": "available"
            }
        }
