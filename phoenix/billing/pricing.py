"""
Phoenix LLM Gateway - Pricing Data
Version: 1.1.0

Pricing in USD per 1K tokens.
Last updated: 2024
"""

# Pricing data (USD per 1K tokens)
# Format: {model_name: {"input": price, "output": price}}

PRICING = {
    # OpenAI Models
    "gpt-4": {"input": 0.03, "output": 0.06},
    "gpt-4-turbo": {"input": 0.01, "output": 0.03},
    "gpt-4o": {"input": 0.005, "output": 0.015},
    "gpt-4o-mini": {"input": 0.00015, "output": 0.0006},
    "gpt-3.5-turbo": {"input": 0.0005, "output": 0.0015},
    
    # Anthropic Models
    "claude-3-opus": {"input": 0.015, "output": 0.075},
    "claude-3-sonnet": {"input": 0.003, "output": 0.015},
    "claude-3-haiku": {"input": 0.00025, "output": 0.00125},
    
    # Mistral Models
    "mistral-large": {"input": 0.004, "output": 0.012},
    "mistral-medium": {"input": 0.0027, "output": 0.0081},
    "mistral-small": {"input": 0.0002, "output": 0.0006},
    
    # Local/Free Models (Ollama)
    "llama3:latest": {"input": 0.0, "output": 0.0},
    "llama3:8b": {"input": 0.0, "output": 0.0},
    "llama3:70b": {"input": 0.0, "output": 0.0},
    "llama3.2:latest": {"input": 0.0, "output": 0.0},
    "llama3.1:8b": {"input": 0.0, "output": 0.0},
    "mistral:7b": {"input": 0.0, "output": 0.0},
    "codestral": {"input": 0.0, "output": 0.0},
    "deepseek-coder": {"input": 0.0, "output": 0.0},
    
    # DeepSeek
    "deepseek-chat": {"input": 0.00014, "output": 0.00028},
    "deepseek-coder:latest": {"input": 0.00014, "output": 0.00028},
    
    # Default fallback
    "default": {"input": 0.0, "output": 0.0}
}


def get_pricing(model: str) -> dict:
    """
    Get pricing for a model.
    
    Args:
        model: Model name (may include :latest suffix)
        
    Returns:
        Dict with "input" and "output" pricing per 1K tokens
    """
    # Normalize model name (remove :latest suffix)
    normalized = model.replace(":latest", "")
    
    # Try exact match first
    if model in PRICING:
        return PRICING[model]
    
    # Try normalized match
    if normalized in PRICING:
        return PRICING[normalized]
    
    # Try partial match (model family)
    for key in PRICING:
        if normalized in key or key in normalized:
            return PRICING[key]
    
    # Return default
    return PRICING["default"]


def estimate_monthly_cost(
    model: str,
    daily_requests: int,
    avg_input_tokens: int,
    avg_output_tokens: int
) -> dict:
    """
    Estimate monthly cost for a usage pattern.
    
    Returns:
        Dict with daily, weekly, monthly costs
    """
    per_request = get_pricing(model)
    cost_per_request = (
        (avg_input_tokens / 1000) * per_request["input"] +
        (avg_output_tokens / 1000) * per_request["output"]
    )
    
    daily_cost = cost_per_request * daily_requests
    
    return {
        "cost_per_request": cost_per_request,
        "daily": daily_cost,
        "weekly": daily_cost * 7,
        "monthly": daily_cost * 30
    }
