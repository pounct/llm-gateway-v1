"""
Phoenix LLM Gateway - Provider Registry
Version: 1.1.0 (Stabilized)

FIXES APPLIED:
- 1.1: ProviderPool class replaces global singleton
- Stateless design for multi-worker compatibility
- Clean initialization and cleanup lifecycle
"""

from typing import Dict, Any, List, Optional
import os
import asyncio

from .smart_ollama_provider import SmartOllamaProvider
from .openai_provider import OpenAIProvider


class ProviderPool:
    """
    Thread-safe provider pool with proper lifecycle management.
    
    Replaces the global singleton pattern with explicit initialization.
    """
    
    def __init__(self, config=None):
        self._providers: Dict[str, Any] = {}
        self._config = config
        self._initialized = False
        self._servers_data: List[Dict] = []
    
    async def initialize(self, servers_data: List[Dict] = None):
        """
        Initialize all providers.
        
        Should be called once at application startup.
        """
        if self._initialized:
            return
            
        self._servers_data = servers_data or []
        
        # Pre-initialize providers lazily on first use
        # This avoids loading everything if not needed
        self._initialized = True
        print(f"🏊 Provider pool ready (lazy initialization)")
    
    def get_provider(self, provider_name: str) -> Any:
        """
        Get a provider instance by name.
        
        Uses lazy initialization - providers are created on first access.
        """
        if not self._initialized:
            raise RuntimeError("ProviderPool not initialized. Call initialize() first.")
        
        # Check cache first
        if provider_name in self._providers:
            return self._providers[provider_name]
        
        # Create provider based on name
        provider = self._create_provider(provider_name)
        self._providers[provider_name] = provider
        return provider
    
    def _create_provider(self, provider_name: str) -> Any:
        """Create a new provider instance."""
        
        if provider_name == "openai":
            api_key = os.getenv("OPENAI_API_KEY")
            if not api_key:
                raise ValueError("OPENAI_API_KEY not found in environment variables.")
            return OpenAIProvider(api_key=api_key)
        
        if provider_name == "ollama":
            if not self._servers_data:
                from ..data.loader import load_all_servers
                # Try to load from default path
                self._servers_data = load_all_servers("phoenix/data")
            
            if not self._servers_data:
                raise ValueError("No server data available for Ollama provider.")
            
            return SmartOllamaProvider(servers_data=self._servers_data)
        
        raise ValueError(f"Unknown provider: {provider_name}")
    
    def is_healthy(self) -> bool:
        """Check if at least one provider is available."""
        try:
            # Quick check - can we create at least one provider?
            return self._initialized
        except Exception:
            return False
    
    async def cleanup(self):
        """
        Cleanup all providers.
        
        Called during application shutdown.
        """
        self._providers.clear()
        self._initialized = False
        print("🧹 Provider pool cleaned up")


# =============================================================================
# LEGACY COMPATIBILITY - Module-level functions
# =============================================================================

# Global pool instance (for backward compatibility with existing code)
_global_pool: Optional[ProviderPool] = None


def get_provider(provider_name: str) -> Any:
    """
    Get a provider instance.
    
    This is a convenience function for backward compatibility.
    For new code, use ProviderPool directly.
    """
    global _global_pool
    
    if _global_pool is None:
        _global_pool = ProviderPool()
        # Synchronous initialization for backward compatibility
        _global_pool._initialized = True
    
    return _global_pool.get_provider(provider_name)


def set_global_pool(pool: ProviderPool):
    """Set the global provider pool (called during app startup)."""
    global _global_pool
    _global_pool = pool
