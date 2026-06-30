import time
import re
import math
from typing import List
from openai import OpenAI
from app.config import config
from app.utils.logger import create_module_logger

logger = create_module_logger("embeddings")

# Initialize OpenAI client
openai_client = OpenAI(api_key=config.ai.openai_api_key)

EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIMENSIONS = 1536
MAX_BATCH_SIZE = 100
RATE_LIMIT_DELAY_MS = 100

def create_embedding(text: str) -> List[float]:
    if not text or not text.strip():
        logger.warning("Attempted to embed empty text")
        return [0.0] * EMBEDDING_DIMENSIONS

    try:
        response = openai_client.embeddings.create(
            model=EMBEDDING_MODEL,
            input=text
        )
        embedding = response.data[0].embedding
        logger.debug(f"Created embedding for text ({len(text)} chars)")
        return embedding
    except Exception as e:
        logger.error(f"Failed to create embedding: {e}")
        raise RuntimeError(f"Embedding failed: {e}") from e

def create_embeddings(texts: List[str]) -> List[List[float]]:
    if not texts:
        return []

    valid_texts = []
    for index, text in enumerate(texts):
        if text and text.strip():
            valid_texts.append({"index": index, "text": text})

    if not valid_texts:
        return [[0.0] * EMBEDDING_DIMENSIONS for _ in texts]

    results = [None] * len(texts)

    for i in range(0, len(valid_texts), MAX_BATCH_SIZE):
        batch = valid_texts[i : i + MAX_BATCH_SIZE]
        
        try:
            logger.info(f"Processing embedding batch {math.floor(i / MAX_BATCH_SIZE) + 1}/{math.ceil(len(valid_texts) / MAX_BATCH_SIZE)}")
            
            response = openai_client.embeddings.create(
                model=EMBEDDING_MODEL,
                input=[b["text"] for b in batch]
            )
            
            for batch_idx, item in enumerate(response.data):
                original_index = batch[batch_idx]["index"]
                results[original_index] = item.embedding
                
            if i + MAX_BATCH_SIZE < len(valid_texts):
                time.sleep(RATE_LIMIT_DELAY_MS / 1000.0)
                
        except Exception as e:
            logger.error(f"Batch embedding failed: {e}")
            raise RuntimeError(f"Batch embedding failed: {e}") from e

    for idx in range(len(results)):
        if results[idx] is None:
            results[idx] = [0.0] * EMBEDDING_DIMENSIONS

    logger.info(f"Created {len(valid_texts)} embeddings")
    return results

def cosine_similarity(a: List[float], b: List[float]) -> float:
    if len(a) != len(b):
        raise ValueError("Vectors must have the same length")

    dot_product = 0.0
    norm_a = 0.0
    norm_b = 0.0

    for val_a, val_b in zip(a, b):
        dot_product += val_a * val_b
        norm_a += val_a * val_a
        norm_b += val_b * val_b

    magnitude = math.sqrt(norm_a) * math.sqrt(norm_b)
    if magnitude == 0.0:
        return 0.0

    return dot_product / magnitude

def preprocess_text(text: str) -> str:
    if not text:
        return ""
        
    processed = text

    # Remove Slack user mentions (<@U123ABC>) and replace with placeholder
    processed = re.sub(r"<@[A-Z0-9]+>", "@user", processed)

    # Remove Slack channel mentions (<#C123ABC|channel-name>)
    processed = re.sub(r"<#[A-Z0-9]+\|([^>]+)>", r"#\1", processed)
    processed = re.sub(r"<#[A-Z0-9]+>", "#channel", processed)

    # Remove URLs but keep a marker
    processed = re.sub(r"<https?://[^>]+>", "[link]", processed)
    processed = re.sub(r"https?://\S+", "[link]", processed)

    # Remove emoji codes :emoji_name:
    processed = re.sub(r":[a-z0-9_+-]+:", "", processed)

    # Normalize whitespace
    processed = re.sub(r"\s+", " ", processed).strip()

    if len(processed) < 10:
        return ""

    return processed

def get_embedding_config() -> dict:
    return {
        "model": EMBEDDING_MODEL,
        "dimensions": EMBEDDING_DIMENSIONS,
        "maxBatchSize": MAX_BATCH_SIZE
    }
