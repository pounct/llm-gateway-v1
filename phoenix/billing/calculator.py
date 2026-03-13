"""
Phoenix LLM Gateway - Billing Calculator
Version: 1.1.0 (Stabilized)

ADDITIONS:
- estimate_tokens(): Token estimation from prompt
- estimate_cost_with_buffer(): Cost estimation with safety buffer
- Pre-check support for budget validation
"""

from typing import Tuple
from .pricing import get_pricing


# =============================================================================
# TOKEN ESTIMATION
# =============================================================================

def estimate_tokens(prompt: str, chars_per_token: float = 4.0) -> Tuple[int, int]:
    """
    Estimate token count from prompt text.
    
    Uses character-based estimation (roughly 4 chars per token for English).
    
    Args:
        prompt: Input text
        chars_per_token: Average characters per token (default 4 for English)
        
    Returns:
        Tuple of (estimated_input_tokens, estimated_output_tokens)
    """
    # Input tokens: actual prompt length
    input_tokens = int(len(prompt) / chars_per_token)
    
    # Output tokens: estimate based on prompt complexity
    # Longer prompts typically get shorter responses
    # Short prompts may get longer explanations
    prompt_length = len(prompt)
    
    if prompt_length < 100:
        # Short prompt → potentially long response
        output_multiplier = 3.0
    elif prompt_length < 500:
        # Medium prompt → medium response
        output_multiplier = 2.0
    else:
        # Long prompt → focused response
        output_multiplier = 1.0
    
    output_tokens = int(input_tokens * output_multiplier)
    
    # Minimums
    input_tokens = max(input_tokens, 10)
    output_tokens = max(output_tokens, 50)
    
    return input_tokens, output_tokens


# =============================================================================
# COST CALCULATION
# =============================================================================

def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """
    Calculate the actual cost for a generation.
    
    Args:
        model: Model name
        input_tokens: Number of input tokens used
        output_tokens: Number of output tokens generated
        
    Returns:
        Cost in USD
    """
    rates = get_pricing(model)
    
    cost_input = (input_tokens / 1000) * rates["input"]
    cost_output = (output_tokens / 1000) * rates["output"]
    
    return cost_input + cost_output


def estimate_cost_with_buffer(
    model: str,
    input_tokens: int,
    output_tokens: int,
    buffer: float = 1.2
) -> float:
    """
    Estimate cost with safety buffer for pre-check.
    
    Args:
        model: Model name
        input_tokens: Estimated input tokens
        output_tokens: Estimated output tokens
        buffer: Safety multiplier (default 1.2 = 20% buffer)
        
    Returns:
        Estimated cost with buffer in USD
    """
    base_cost = calculate_cost(model, input_tokens, output_tokens)
    return base_cost * buffer


# =============================================================================
# COST TRACKING (for CostEngine)
# =============================================================================

class CostEngine:
    """
    Cost tracking engine with persistence.
    
    Used by SmartRouter for cost-aware routing decisions.
    """
    
    def __init__(self, storage_path: str = "phoenix/runtime/costs.json"):
        self.storage_path = storage_path
        self.current_spend = self._load()

    def estimate_cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        """Estimate cost for routing decisions."""
        return calculate_cost(model, input_tokens, output_tokens)

    def record_cost(self, model: str, tokens: int):
        """Record a cost event."""
        cost = self.estimate_cost(model, tokens, tokens)
        self.current_spend["total"] = self.current_spend.get("total", 0) + cost
        self._save()

    def check_budget(self, max_budget: float = 10.0) -> bool:
        """Check if budget is still available."""
        return self.current_spend.get("total", 0) < max_budget
    
    def get_remaining_budget(self, max_budget: float) -> float:
        """Get remaining budget."""
        return max_budget - self.current_spend.get("total", 0)

    def _save(self):
        """Persist cost data."""
        import json
        import os
        
        os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
        with open(self.storage_path, "w") as f:
            json.dump(self.current_spend, f)

    def _load(self) -> dict:
        """Load persisted cost data."""
        import json
        import os
        
        if os.path.exists(self.storage_path):
            with open(self.storage_path, "r") as f:
                return json.load(f)
        return {"total": 0.0}
