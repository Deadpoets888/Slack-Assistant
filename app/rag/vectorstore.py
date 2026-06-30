import os
import json
import threading
from typing import Dict, List, Any, Optional
from app.config import config
from app.utils.logger import create_module_logger
from .embeddings import cosine_similarity

logger = create_module_logger("vectorstore")

class SimpleVectorStore:
    def __init__(self, persist_path: str):
        self.persist_path = persist_path
        self.documents: Dict[str, dict] = {}
        self.initialized = False
        self.lock = threading.Lock()

    def initialize(self) -> None:
        with self.lock:
            if self.initialized:
                return

            dir_name = os.path.dirname(self.persist_path)
            if dir_name and not os.path.exists(dir_name):
                os.makedirs(dir_name, exist_ok=True)

            if os.path.exists(self.persist_path):
                try:
                    with open(self.persist_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        self.documents = data
                        logger.info(f"Loaded {len(self.documents)} documents from disk")
                except Exception as e:
                    logger.warning(f"Could not load existing data: {e}")
                    self.documents = {}
            else:
                self.documents = {}
            
            self.initialized = True

    def _persist(self) -> None:
        try:
            with open(self.persist_path, "w", encoding="utf-8") as f:
                json.dump(self.documents, f, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to persist data: {e}")

    def add(self, docs: List[dict]) -> None:
        with self.lock:
            for doc in docs:
                self.documents[doc["id"]] = doc
            self._persist()

    def update(self, docs: List[dict]) -> None:
        with self.lock:
            for doc in docs:
                if doc["id"] in self.documents:
                    self.documents[doc["id"]] = doc
            self._persist()

    def delete(self, ids: List[str]) -> None:
        with self.lock:
            for doc_id in ids:
                self.documents.pop(doc_id, None)
            self._persist()

    def search(
        self,
        query_embedding: List[float],
        limit: int = 10,
        channel_id: Optional[str] = None,
        channel_name: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> List[dict]:
        results = []
        with self.lock:
            docs = list(self.documents.values())

        for doc in docs:
            metadata = doc.get("metadata", {})
            if channel_id and metadata.get("channelId") != channel_id:
                continue
            if channel_name and metadata.get("channelName", "").lower() != channel_name.lower():
                continue
            if user_id and metadata.get("userId") != user_id:
                continue

            score = cosine_similarity(query_embedding, doc["embedding"])
            results.append({
                "id": doc["id"],
                "text": doc["text"],
                "score": score,
                "metadata": metadata
            })

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]

    def get(self, ids: List[str]) -> List[dict]:
        results = []
        with self.lock:
            for doc_id in ids:
                if doc_id in self.documents:
                    results.append(self.documents[doc_id])
        return results

    def exists(self, doc_id: str) -> bool:
        with self.lock:
            return doc_id in self.documents

    def count(self) -> int:
        with self.lock:
            return len(self.documents)

    def clear(self) -> None:
        with self.lock:
            self.documents.clear()
            self._persist()

# Store instance singleton
_store: Optional[SimpleVectorStore] = None

def initialize_vector_store() -> None:
    global _store
    if _store:
        logger.debug("Vector store already initialized")
        return

    try:
        logger.info("Initializing vector store...")
        persist_path = os.path.join(config.rag.vector_db_path, "vectors.json")
        _store = SimpleVectorStore(persist_path)
        _store.initialize()
        logger.info(f"Vector store initialized. Collection has {_store.count()} documents.")
    except Exception as e:
        logger.error(f"Failed to initialize vector store: {e}")
        raise RuntimeError(f"Vector store initialization failed: {e}") from e

def add_documents(documents: List[dict]) -> None:
    global _store
    if not _store:
        initialize_vector_store()
    if not documents:
        logger.debug("No documents to add")
        return
    _store.add(documents)
    logger.info(f"Added {len(documents)} documents to vector store")

def update_documents(documents: List[dict]) -> None:
    global _store
    if not _store:
        initialize_vector_store()
    if not documents:
        return
    _store.update(documents)
    logger.info(f"Updated {len(documents)} documents")

def delete_documents(ids: List[str]) -> None:
    global _store
    if not _store:
        initialize_vector_store()
    if not ids:
        return
    _store.delete(ids)
    logger.info(f"Deleted {len(ids)} documents")

def search(
    query_embedding: List[float],
    limit: int = 10,
    channel_id: Optional[str] = None,
    channel_name: Optional[str] = None,
    user_id: Optional[str] = None
) -> List[dict]:
    global _store
    if not _store:
        initialize_vector_store()
    results = _store.search(
        query_embedding,
        limit=limit,
        channel_id=channel_id,
        channel_name=channel_name,
        user_id=user_id
    )
    logger.debug(f"Search returned {len(results)} results")
    return results

def get_document_count() -> int:
    global _store
    if not _store:
        initialize_vector_store()
    return _store.count()

def document_exists(doc_id: str) -> bool:
    global _store
    if not _store:
        initialize_vector_store()
    return _store.exists(doc_id)

def get_documents(ids: List[str]) -> List[dict]:
    global _store
    if not _store:
        initialize_vector_store()
    if not ids:
        return []
    docs = _store.get(ids)
    return [{
        "id": doc["id"],
        "text": doc["text"],
        "score": 1.0,
        "metadata": doc["metadata"]
    } for doc in docs]

def clear_all() -> None:
    global _store
    if not _store:
        initialize_vector_store()
    _store.clear()
    logger.warning("Cleared all documents from vector store")
