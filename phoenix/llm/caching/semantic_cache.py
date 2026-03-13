"""
Phoenix LLM Gateway - Semantic Cache
Version: 1.1.0 (Stabilized)

FIXES APPLIED:
- Best-match retrieval (not first-match)
- TTL-based expiration (24h default)
- Model-change invalidation
- Embedding versioning
- LRU eviction policy
"""

import numpy as np
import json
import os
import time
from typing import List, Optional, Dict, Any, Tuple
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta


@dataclass
class CacheEntry:
    """Represents a single cache entry."""
    
    embedding: List[float]
    response: str
    model: str  # Model used for generation
    created_at: float  # Unix timestamp
    embedding_version: str  # Version of embedding model
    hit_count: int = 0  # For LRU tracking
    last_accessed: float = 0.0
    
    def is_expired(self, ttl_hours: int = 24) -> bool:
        """Check if entry has exceeded TTL."""
        age_hours = (time.time() - self.created_at) / 3600
        return age_hours > ttl_hours
    
    def access(self):
        """Record an access (for LRU tracking)."""
        self.hit_count += 1
        self.last_accessed = time.time()


class SemanticCache:
    """
    Semantic cache with best-match retrieval, TTL, and model invalidation.
    
    Key improvements over original:
    1. Returns BEST match, not first match above threshold
    2. TTL-based expiration (default 24 hours)
    3. Model-change invalidation
    4. Embedding version tracking
    5. LRU eviction when max size reached
    """
    
    def __init__(
        self,
        storage_path: str = "phoenix/runtime/semantic_cache.json",
        threshold: float = 0.85,
        ttl_hours: int = 24,
        max_entries: int = 1000,
        embedding_version: str = "all-MiniLM-L6-v2-v1"
    ):
        self.storage_path = storage_path
        self.threshold = threshold
        self.ttl_hours = ttl_hours
        self.max_entries = max_entries
        self.embedding_version = embedding_version
        
        self.entries: List[CacheEntry] = []
        self._load()
    
    # =========================================================================
    # CORE OPERATIONS
    # =========================================================================
    
    def get(
        self,
        query_embedding: List[float],
        model: Optional[str] = None,
        check_ttl: bool = True
    ) -> Optional[str]:
        """
        Find the BEST matching cached response.
        
        Args:
            query_embedding: Embedding of the query
            model: If provided, only match entries from this model
            check_ttl: Whether to check TTL expiration
            
        Returns:
            Best matching response, or None if no valid match found
        """
        best_match: Optional[CacheEntry] = None
        best_similarity = self.threshold
        
        # Clean expired entries first
        if check_ttl:
            self._clean_expired()
        
        for entry in self.entries:
            # Check model filter
            if model and entry.model != model:
                continue
            
            # Check TTL
            if check_ttl and entry.is_expired(self.ttl_hours):
                continue
            
            # Check embedding version compatibility
            if entry.embedding_version != self.embedding_version:
                continue
            
            # Calculate similarity
            similarity = self._cosine_similarity(query_embedding, entry.embedding)
            
            # Track best match (not just first above threshold!)
            if similarity > best_similarity:
                best_similarity = similarity
                best_match = entry
        
        if best_match:
            best_match.access()
            self._save()  # Persist access stats
            print(f"⚡ Cache hit (similarity: {best_similarity:.3f}, model: {best_match.model})")
            return best_match.response
        
        return None
    
    def set(
        self,
        embedding: List[float],
        response: str,
        model: str
    ) -> bool:
        """
        Add a new entry to the cache.
        
        Args:
            embedding: Query embedding
            response: Generated response
            model: Model used for generation
            
        Returns:
            True if added successfully
        """
        # Check if similar entry already exists
        existing = self._find_similar_entry(embedding, model)
        if existing:
            # Update existing entry instead of adding duplicate
            existing.response = response
            existing.created_at = time.time()
            existing.embedding_version = self.embedding_version
            self._save()
            return True
        
        # Create new entry
        entry = CacheEntry(
            embedding=embedding,
            response=response,
            model=model,
            created_at=time.time(),
            embedding_version=self.embedding_version,
            hit_count=0,
            last_accessed=time.time()
        )
        
        self.entries.append(entry)
        
        # Enforce max size with LRU eviction
        if len(self.entries) > self.max_entries:
            self._evict_lru()
        
        self._save()
        return True
    
    def invalidate_model(self, model: str) -> int:
        """
        Invalidate all cache entries for a specific model.
        
        Called when a model is updated or its behavior changes.
        
        Args:
            model: Model name to invalidate
            
        Returns:
            Number of entries removed
        """
        before = len(self.entries)
        self.entries = [e for e in self.entries if e.model != model]
        removed = before - len(self.entries)
        
        if removed > 0:
            print(f"🗑️ Invalidated {removed} cache entries for model: {model}")
            self._save()
        
        return removed
    
    def clear(self) -> int:
        """
        Clear all cache entries.
        
        Returns:
            Number of entries removed
        """
        count = len(self.entries)
        self.entries = []
        self._save()
        return count
    
    # =========================================================================
    # INTERNAL METHODS
    # =========================================================================
    
    def _cosine_similarity(self, vec_a: List[float], vec_b: List[float]) -> float:
        """Calculate cosine similarity between two vectors."""
        a = np.array(vec_a)
        b = np.array(vec_b)
        
        norm_a = np.linalg.norm(a)
        norm_b = np.linalg.norm(b)
        
        if norm_a == 0 or norm_b == 0:
            return 0.0
        
        return float(np.dot(a, b) / (norm_a * norm_b))
    
    def _find_similar_entry(
        self,
        embedding: List[float],
        model: str,
        threshold: float = 0.98
    ) -> Optional[CacheEntry]:
        """Find an entry with very high similarity (near-duplicate)."""
        for entry in self.entries:
            if entry.model != model:
                continue
            
            similarity = self._cosine_similarity(embedding, entry.embedding)
            if similarity >= threshold:
                return entry
        
        return None
    
    def _clean_expired(self) -> int:
        """Remove expired entries."""
        before = len(self.entries)
        self.entries = [e for e in self.entries if not e.is_expired(self.ttl_hours)]
        removed = before - len(self.entries)
        
        if removed > 0:
            print(f"🧹 Cleaned {removed} expired cache entries")
        
        return removed
    
    def _evict_lru(self) -> int:
        """Evict least recently used entries to make room."""
        if len(self.entries) <= self.max_entries:
            return 0
        
        # Sort by last accessed time (oldest first)
        self.entries.sort(key=lambda e: e.last_accessed)
        
        # Remove oldest entries
        to_remove = len(self.entries) - self.max_entries
        self.entries = self.entries[to_remove:]
        
        print(f"🗑️ Evicted {to_remove} LRU cache entries")
        return to_remove
    
    # =========================================================================
    # PERSISTENCE
    # =========================================================================
    
    def _save(self):
        """Persist cache to disk."""
        try:
            os.makedirs(os.path.dirname(self.storage_path), exist_ok=True)
            
            # Convert to serializable format
            data = {
                "version": "1.1",
                "embedding_version": self.embedding_version,
                "entries": [asdict(e) for e in self.entries]
            }
            
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                
        except Exception as e:
            print(f"⚠️ Error saving cache: {e}")
    
    def _load(self):
        """Load cache from disk."""
        if not os.path.exists(self.storage_path):
            return
        
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            
            # Check version compatibility
            if data.get("embedding_version") != self.embedding_version:
                print("⚠️ Embedding version mismatch, cache will be rebuilt")
                return
            
            # Load entries
            for entry_data in data.get("entries", []):
                entry = CacheEntry(
                    embedding=entry_data["embedding"],
                    response=entry_data["response"],
                    model=entry_data.get("model", "unknown"),
                    created_at=entry_data.get("created_at", time.time()),
                    embedding_version=entry_data.get("embedding_version", self.embedding_version),
                    hit_count=entry_data.get("hit_count", 0),
                    last_accessed=entry_data.get("last_accessed", time.time())
                )
                self.entries.append(entry)
            
            print(f"📂 Loaded {len(self.entries)} cache entries")
            
        except Exception as e:
            print(f"⚠️ Error loading cache: {e}")
    
    # =========================================================================
    # STATISTICS
    # =========================================================================
    
    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        if not self.entries:
            return {
                "total_entries": 0,
                "total_hits": 0,
                "models": {},
                "oldest_entry": None,
                "newest_entry": None
            }
        
        model_counts = {}
        total_hits = 0
        oldest = time.time()
        newest = 0
        
        for entry in self.entries:
            model_counts[entry.model] = model_counts.get(entry.model, 0) + 1
            total_hits += entry.hit_count
            oldest = min(oldest, entry.created_at)
            newest = max(newest, entry.created_at)
        
        return {
            "total_entries": len(self.entries),
            "total_hits": total_hits,
            "models": model_counts,
            "oldest_entry": datetime.fromtimestamp(oldest).isoformat() if oldest < time.time() else None,
            "newest_entry": datetime.fromtimestamp(newest).isoformat() if newest > 0 else None,
            "ttl_hours": self.ttl_hours,
            "embedding_version": self.embedding_version
        }
