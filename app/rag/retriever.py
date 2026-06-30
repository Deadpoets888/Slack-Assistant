import time
import re
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from app.config import config
from app.utils.logger import create_module_logger
from .embeddings import create_embedding, preprocess_text
from .vectorstore import search

logger = create_module_logger("retriever")

def format_for_llm(result: dict) -> str:
    metadata = result.get("metadata", {})
    timestamp_str = metadata.get("timestamp")
    
    date_str = ""
    if timestamp_str:
        try:
            dt = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
            date_str = dt.strftime("%b %d")
        except Exception:
            date_str = timestamp_str[:10]
            
    thread_indicator = " (thread reply)" if metadata.get("isThread") else ""
    channel_name = metadata.get("channelName", "unknown")
    user_name = metadata.get("userName", "unknown")
    text = result.get("text", "")
    
    return f"[{date_str} in #{channel_name}{thread_indicator}] {user_name}: {text}"

def build_context_string(docs: List[dict]) -> str:
    if not docs:
        return ""

    header = "## Relevant Slack History\n\nThe following messages from your Slack workspace may be relevant:\n\n"
    messages = []
    for i, doc in enumerate(docs):
        messages.append(f"{i + 1}. {doc['formatted']}")
        
    footer = "\n\n---\nUse this context to inform your response, citing specific messages when relevant."
    return header + "\n".join(messages) + footer

async def retrieve(
    query: str,
    limit: int = 10,
    min_score: float = 0.3,
    channel_name: Optional[str] = None,
    channel_id: Optional[str] = None,
    user_id: Optional[str] = None
) -> Dict[str, Any]:
    start_time = time.time()
    logger.info(f"Retrieving for query: \"{query[:50]}...\"{f' in #{channel_name}' if channel_name else ''}")

    try:
        processed_query = preprocess_text(query) or query
        logger.debug(f"Processed query: \"{processed_query[:50]}...\"")
        
        query_embedding = create_embedding(processed_query)
        
        # Search vector store
        search_results = search(
            query_embedding,
            limit=limit * 2,
            channel_id=channel_id,
            channel_name=channel_name,
            user_id=user_id
        )
        
        # Filter by min_score
        filtered_results = [r for r in search_results if r["score"] >= min_score]
        
        retrieved_docs = []
        for result in filtered_results[:limit]:
            metadata = result.get("metadata", {})
            retrieved_docs.append({
                "text": result["text"],
                "score": result["score"],
                "channelName": metadata.get("channelName", "unknown"),
                "userName": metadata.get("userName", "unknown"),
                "timestamp": metadata.get("timestamp", ""),
                "messageId": metadata.get("messageTs", ""),
                "isThread": metadata.get("isThread", False),
                "formatted": format_for_llm(result)
            })
            
        search_time_ms = int((time.time() - start_time) * 1000)
        logger.info(f"Retrieved {len(retrieved_docs)} documents in {search_time_ms}ms")
        
        return {
            "query": query,
            "results": retrieved_docs,
            "totalFound": len(filtered_results),
            "searchTimeMs": search_time_ms
        }
    except Exception as e:
        logger.error(f"Retrieval failed: {e}")
        raise e

async def retrieve_context(
    query: str,
    limit: int = 10,
    min_score: float = 0.3,
    channel_name: Optional[str] = None,
    channel_id: Optional[str] = None,
    user_id: Optional[str] = None
) -> str:
    results = await retrieve(
        query,
        limit=limit,
        min_score=min_score,
        channel_name=channel_name,
        channel_id=channel_id,
        user_id=user_id
    )
    return build_context_string(results["results"])

def should_use_rag(query: str) -> bool:
    lower_query = query.lower()

    rag_indicators = [
        "what did",
        "who said",
        "when did",
        "why did",
        "how did",
        "decision about",
        "discussed",
        "mentioned",
        "talked about",
        "conversation about",
        "history of",
        "remember when",
        "last time",
        "before",
        "previously",
        "what was",
        "find messages",
        "search for",
        "look up",
    ]

    no_rag_indicators = [
        "send message",
        "post to",
        "schedule",
        "remind me",
        "set reminder",
        "hello",
        "hi",
        "hey",
        "thanks",
        "help",
        "what can you do",
        "list channels",
        "list users",
    ]

    for indicator in no_rag_indicators:
        if indicator in lower_query:
            return False

    for indicator in rag_indicators:
        if indicator in lower_query:
            return True

    return (
        "?" in lower_query or
        lower_query.startswith("what ") or
        lower_query.startswith("who ") or
        lower_query.startswith("when ") or
        lower_query.startswith("where ") or
        lower_query.startswith("why ") or
        lower_query.startswith("how ")
    )

def parse_query_filters(query: str) -> Dict[str, Any]:
    filters = {}

    # Extract channel name - handle Slack formatting <#C123|name>
    slack_channel_match = re.search(r"<#[A-Z0-9]+\|([^>]+)>", query)
    if slack_channel_match:
        filters["channelName"] = slack_channel_match.group(1)
    else:
        # Try #channel format
        channel_match = re.search(r"#(\w+[-\w]*)", query)
        if channel_match:
            filters["channelName"] = channel_match.group(1)
        else:
            in_channel_match = re.search(r"(?:in|from)\s+(\w+[-\w]*)\s+channel", query, re.IGNORECASE)
            if in_channel_match:
                filters["channelName"] = in_channel_match.group(1)

    # Extract user name
    slack_user_match = re.search(r"<@([A-Z0-9]+)>", query)
    if slack_user_match:
        filters["userName"] = slack_user_match.group(1)
    else:
        user_match = re.search(r"(?:did\s+|@)(\w+)\s+say", query, re.IGNORECASE) or re.search(r"@(\w+)", query)
        if user_match:
            filters["userName"] = user_match.group(1)

    # Extract time filter
    if "today" in query.lower():
        filters["timeFilter"] = "today"
    elif "this week" in query.lower() or "past week" in query.lower():
        filters["timeFilter"] = "week"
    elif "this month" in query.lower() or "past month" in query.lower():
        filters["timeFilter"] = "month"

    return filters
