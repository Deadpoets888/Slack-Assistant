import asyncio
import time
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from slack_sdk import WebClient
from app.config import config
from app.utils.logger import create_module_logger
from .embeddings import create_embedding, create_embeddings, preprocess_text
from .vectorstore import add_documents, document_exists, get_document_count, initialize_vector_store

logger = create_module_logger("indexer")

# Slack client
slack_client = WebClient(token=config.slack.bot_token)

BATCH_SIZE = 50
INDEX_INTERVAL_SECONDS = 60 * 60  # 1 hour
MESSAGES_PER_CHANNEL = 200

last_indexed_timestamps: Dict[str, str] = {}
_is_running = False
_indexer_task: Optional[asyncio.Task] = None

def get_slack_helpers():
    from app.tools.slack_actions import list_channels, get_user_info
    return list_channels, get_user_info

async def run_index() -> Dict[str, int]:
    logger.info("Starting indexing run...")
    start_time = time.time()
    
    total_indexed = 0
    total_errors = 0

    try:
        initialize_vector_store()
        list_channels, _ = get_slack_helpers()
        
        channels = await list_channels()
        member_channels = [c for c in channels if c.get("isMember")]
        
        logger.info(f"Found {len(member_channels)} channels to index")
        
        for channel in member_channels:
            try:
                result = await index_channel(channel["id"], channel["name"])
                total_indexed += result["indexed"]
                total_errors += result["errors"]
            except Exception as e:
                logger.error(f"Failed to index channel {channel['name']}: {e}")
                total_errors += 1
                
        duration = time.time() - start_time
        doc_count = get_document_count()
        logger.info(f"Indexing complete in {duration:.2f}s. Indexed: {total_indexed}, Errors: {total_errors}, Total docs: {doc_count}")
        return {"indexed": total_indexed, "errors": total_errors}
    except Exception as e:
        logger.error(f"Indexing run failed: {e}")
        raise e

async def index_channel(channel_id: str, channel_name: str) -> Dict[str, int]:
    logger.debug(f"Indexing channel: {channel_name} ({channel_id})")
    
    indexed = 0
    errors = 0
    
    try:
        oldest = last_indexed_timestamps.get(channel_id)
        
        loop = asyncio.get_running_loop()
        params = {
            "channel": channel_id,
            "limit": MESSAGES_PER_CHANNEL
        }
        if oldest:
            params["oldest"] = oldest
            
        result = await loop.run_in_executor(
            None,
            lambda: slack_client.conversations_history(**params)
        )
        
        messages = result.get("messages", [])
        if not messages:
            logger.debug(f"No new messages in {channel_name}")
            return {"indexed": 0, "errors": 0}
            
        logger.debug(f"Found {len(messages)} messages in {channel_name}")
        
        documents_to_index = []
        for msg in messages:
            if msg.get("subtype"):
                continue
            if msg.get("bot_id"):
                continue
            text = msg.get("text")
            if not text:
                continue
                
            processed_text = preprocess_text(text)
            if len(processed_text) < 10:
                continue
                
            doc_id = f"{channel_id}:{msg['ts']}"
            if document_exists(doc_id):
                continue
                
            documents_to_index.append({"message": msg, "processed_text": processed_text})
            
        if not documents_to_index:
            logger.debug(f"No new messages to index in {channel_name}")
            if messages:
                last_indexed_timestamps[channel_id] = messages[0]["ts"]
            return {"indexed": 0, "errors": 0}
            
        _, get_user_info = get_slack_helpers()
        
        for i in range(0, len(documents_to_index), BATCH_SIZE):
            batch = documents_to_index[i : i + BATCH_SIZE]
            
            try:
                texts = [d["processed_text"] for d in batch]
                embeddings = create_embeddings(texts)
                
                documents = []
                for j, item in enumerate(batch):
                    msg = item["message"]
                    processed_text = item["processed_text"]
                    embedding = embeddings[j]
                    
                    user_id = msg.get("user", "unknown")
                    user_name = "unknown"
                    if user_id != "unknown":
                        user_info = await get_user_info(user_id)
                        if user_info:
                            user_name = user_info.get("realName") or user_info.get("name") or "unknown"
                            
                    doc_id = f"{channel_id}:{msg['ts']}"
                    thread_ts = msg.get("thread_ts")
                    is_thread = thread_ts is not None and thread_ts != msg["ts"]
                    
                    timestamp = datetime.fromtimestamp(float(msg["ts"]), tz=timezone.utc).isoformat()
                    
                    metadata = {
                        "channelId": channel_id,
                        "channelName": channel_name,
                        "userId": user_id,
                        "userName": user_name,
                        "timestamp": timestamp,
                        "messageTs": msg["ts"],
                        "threadTs": thread_ts,
                        "isThread": is_thread,
                        "indexedAt": datetime.now(timezone.utc).isoformat()
                    }
                    
                    documents.append({
                        "id": doc_id,
                        "text": processed_text,
                        "embedding": embedding,
                        "metadata": metadata
                    })
                    
                add_documents(documents)
                indexed += len(documents)
                logger.debug(f"Indexed batch of {len(documents)} messages from {channel_name}")
            except Exception as e:
                logger.error(f"Failed to index batch from {channel_name}: {e}")
                errors += 1
                
        if messages:
            last_indexed_timestamps[channel_id] = messages[0]["ts"]
            
        logger.info(f"Indexed {indexed} messages from {channel_name}")
        return {"indexed": indexed, "errors": errors}
    except Exception as e:
        logger.error(f"Error indexing channel {channel_name}: {e}")
        return {"indexed": 0, "errors": 1}

async def index_channel_manually(channel_id: str, channel_name: str) -> Dict[str, int]:
    initialize_vector_store()
    return await index_channel(channel_id, channel_name)

async def index_single_message(
    message: dict,
    channel_id: str,
    channel_name: str
) -> bool:
    try:
        initialize_vector_store()
        text = message.get("text", "")
        processed_text = preprocess_text(text)
        if len(processed_text) < 10:
            return False
            
        doc_id = f"{channel_id}:{message['ts']}"
        if document_exists(doc_id):
            return False
            
        embedding = create_embedding(processed_text)
        
        user_id = message.get("user", "unknown")
        user_name = "unknown"
        if user_id != "unknown":
            _, get_user_info = get_slack_helpers()
            user_info = await get_user_info(user_id)
            if user_info:
                user_name = user_info.get("realName") or user_info.get("name") or "unknown"
                
        thread_ts = message.get("thread_ts")
        is_thread = thread_ts is not None and thread_ts != message["ts"]
        timestamp = datetime.fromtimestamp(float(message["ts"]), tz=timezone.utc).isoformat()
        
        metadata = {
            "channelId": channel_id,
            "channelName": channel_name,
            "userId": user_id,
            "userName": user_name,
            "timestamp": timestamp,
            "messageTs": message["ts"],
            "threadTs": thread_ts,
            "isThread": is_thread,
            "indexedAt": datetime.now(timezone.utc).isoformat()
        }
        
        add_documents([{
            "id": doc_id,
            "text": processed_text,
            "embedding": embedding,
            "metadata": metadata
        }])
        logger.debug(f"Indexed single message: {doc_id}")
        return True
    except Exception as e:
        logger.error(f"Failed to index single message: {e}")
        return False

def start_indexer() -> None:
    global _is_running, _indexer_task
    if _is_running:
        logger.warn("Indexer already running")
        return
        
    _is_running = True
    logger.info("Starting RAG indexer background task")
    
    async def indexer_loop():
        # Wait for system to settle
        await asyncio.sleep(5)
        while _is_running:
            try:
                await run_index()
            except Exception as e:
                logger.error(f"Scheduled index run failed: {e}")
            await asyncio.sleep(INDEX_INTERVAL_SECONDS)
            
    _indexer_task = asyncio.create_task(indexer_loop())
    logger.info(f"Indexer scheduled to run every {INDEX_INTERVAL_SECONDS // 60} minutes")

def stop_indexer() -> None:
    global _is_running, _indexer_task
    _is_running = False
    if _indexer_task:
        _indexer_task.cancel()
        _indexer_task = None
    logger.info("Indexer stopped")

def get_indexer_status() -> dict:
    return {
        "isRunning": _is_running,
        "channelsIndexed": len(last_indexed_timestamps),
        "lastIndexedTimestamps": last_indexed_timestamps.copy()
    }
