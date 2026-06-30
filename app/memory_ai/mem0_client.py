import os
import requests
from typing import List, Dict, Any, Optional
from app.config import config
from app.utils.logger import create_module_logger

logger = create_module_logger("mem0-client")

_is_initialized = False
_api_key = None
_use_fallback_http = False
_memory_client = None

def initialize_memory() -> None:
    global _is_initialized, _api_key, _use_fallback_http, _memory_client
    if _is_initialized:
        return

    _api_key = os.getenv("MEM0_API_KEY")
    if not _api_key:
        logger.warning("MEM0_API_KEY not found in environment variables. Memory features will be disabled.")
        _is_initialized = False
        return

    try:
        try:
            from mem0 import MemoryClient
            _memory_client = MemoryClient(api_key=_api_key)
            logger.info("mem0 python client initialized via SDK")
        except ImportError:
            _use_fallback_http = True
            logger.info("mem0 python client initialized via direct HTTP fallback")
        
        _is_initialized = True
    except Exception as e:
        logger.error(f"Failed to initialize mem0: {e}")
        _is_initialized = False

def is_memory_enabled() -> bool:
    return _is_initialized

def get_memory_status() -> Dict[str, bool]:
    return {
        "enabled": config.memory.enabled,
        "initialized": _is_initialized
    }

def add_memory(
    messages: List[Dict[str, str]],
    user_id: str,
    metadata: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    if not _is_initialized:
        logger.warning("Memory not initialized, skipping add")
        return []

    meta = {"source": "slack"}
    if metadata:
        meta.update(metadata)

    try:
        logger.debug(f"Adding memories for user {user_id}")
        
        if not _use_fallback_http and _memory_client:
            res = _memory_client.add(messages, user_id=user_id, metadata=meta)
            if isinstance(res, dict) and "results" in res:
                results = res["results"]
            elif isinstance(res, dict):
                results = res.get("results", []) or res.get("memories", [])
            else:
                results = res
            return results
        else:
            headers = {
                "Authorization": f"Token {_api_key}",
                "Content-Type": "application/json"
            }
            payload = {
                "messages": messages,
                "user_id": user_id,
                "metadata": meta
            }
            resp = requests.post("https://api.mem0.ai/v1/memories/", json=payload, headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict):
                return data.get("results", []) or data.get("memories", []) or [data]
            return data
    except Exception as e:
        logger.error(f"Failed to add memory: {e}")
        return []

def search_memory(
    query: str,
    user_id: str,
    limit: int = 5
) -> List[Dict[str, Any]]:
    if not _is_initialized:
        logger.warning("Memory not initialized, skipping search")
        return []

    try:
        logger.debug(f"Searching memories for user {user_id}: {query[:50]}...")
        if not _use_fallback_http and _memory_client:
            res = _memory_client.search(query, user_id=user_id, limit=limit)
            if isinstance(res, dict) and "results" in res:
                return res["results"]
            return res
        else:
            headers = {
                "Authorization": f"Token {_api_key}",
                "Content-Type": "application/json"
            }
            payload = {
                "query": query,
                "user_id": user_id,
                "limit": limit
            }
            resp = requests.post("https://api.mem0.ai/v1/memories/search/", json=payload, headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict):
                return data.get("results", [])
            return data
    except Exception as e:
        logger.error(f"Failed to search memory: {e}")
        return []

def get_all_memories(user_id: str) -> List[Dict[str, Any]]:
    if not _is_initialized:
        logger.warning("Memory not initialized, skipping get_all")
        return []

    try:
        logger.debug(f"Getting all memories for user {user_id}")
        if not _use_fallback_http and _memory_client:
            res = _memory_client.get_all(user_id=user_id)
            if isinstance(res, dict) and "results" in res:
                return res["results"]
            return res
        else:
            headers = {
                "Authorization": f"Token {_api_key}"
            }
            resp = requests.get(f"https://api.mem0.ai/v1/memories/?user_id={user_id}", headers=headers, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict):
                return data.get("results", [])
            return data
    except Exception as e:
        logger.error(f"Failed to get memories: {e}")
        return []

def delete_memory(memory_id: str) -> bool:
    if not _is_initialized:
        logger.warning("Memory not initialized, skipping delete")
        return False

    try:
        logger.debug(f"Deleting memory: {memory_id}")
        if not _use_fallback_http and _memory_client:
            _memory_client.delete(memory_id)
            return True
        else:
            headers = {
                "Authorization": f"Token {_api_key}"
            }
            resp = requests.delete(f"https://api.mem0.ai/v1/memories/{memory_id}/", headers=headers, timeout=10)
            resp.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Failed to delete memory: {e}")
        return False

def delete_all_memories(user_id: str) -> bool:
    if not _is_initialized:
        logger.warning("Memory not initialized, skipping delete_all")
        return False

    try:
        logger.debug(f"Deleting all memories for user {user_id}")
        if not _use_fallback_http and _memory_client:
            _memory_client.delete_all(user_id=user_id)
            return True
        else:
            headers = {
                "Authorization": f"Token {_api_key}"
            }
            resp = requests.delete(f"https://api.mem0.ai/v1/memories/?user_id={user_id}", headers=headers, timeout=10)
            resp.raise_for_status()
            return True
    except Exception as e:
        logger.error(f"Failed to delete all memories: {e}")
        return False

def build_memory_context(memories: List[Dict[str, Any]]) -> str:
    if not memories:
        return ""

    header = "## What I Remember About You\n\n"
    items = []
    for i, m in enumerate(memories):
        text = m.get("memory") or m.get("text") or ""
        if text:
            items.append(f"{i + 1}. {text}")
    
    if not items:
        return ""
        
    footer = "\n\nUse this context to personalize your responses."
    return header + "\n".join(items) + footer
