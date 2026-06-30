import os
import sys
from typing import List, Literal, Optional
from pydantic import BaseModel, Field
from dotenv import load_dotenv

load_dotenv()

class SlackConfig(BaseModel):
    bot_token: str = Field(alias="SLACK_BOT_TOKEN")
    app_token: str = Field(alias="SLACK_APP_TOKEN")
    user_token: Optional[str] = Field(default=None, alias="SLACK_USER_TOKEN")
    signing_secret: Optional[str] = Field(default=None, alias="SLACK_SIGNING_SECRET")

class AIConfig(BaseModel):
    anthropic_api_key: Optional[str] = Field(default=None, alias="ANTHROPIC_API_KEY")
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    default_model: str = Field(default="claude-sonnet-4-20250514", alias="DEFAULT_MODEL")

class RAGConfig(BaseModel):
    enabled: bool = Field(default=True)
    embedding_model: str = Field(default="text-embedding-3-small")
    vector_db_path: str = Field(default="./data/chroma")
    index_interval_hours: int = Field(default=1)
    max_results: int = Field(default=10)
    min_similarity: float = Field(default=0.5)

class MemoryConfig(BaseModel):
    enabled: bool = Field(default=True)
    extraction_model: str = Field(default="gpt-4o-mini")

class AppConfig(BaseModel):
    log_level: Literal["debug", "info", "warn", "error"] = Field(default="info")
    database_path: str = Field(default="./data/assistant.db")
    max_history_messages: int = Field(default=50)
    session_timeout_minutes: int = Field(default=60)

class SecurityConfig(BaseModel):
    dm_policy: Literal["open", "pairing", "allowlist"] = Field(default="pairing")
    allowed_users: List[str] = Field(default=["*"])
    allowed_channels: List[str] = Field(default=["*"])

class FeatureConfig(BaseModel):
    thread_summary: bool = Field(default=True)
    task_scheduler: bool = Field(default=True)
    reactions: bool = Field(default=True)
    typing_indicator: bool = Field(default=True)

class Config(BaseModel):
    slack: SlackConfig
    ai: AIConfig
    rag: RAGConfig
    memory: MemoryConfig
    app: AppConfig
    security: SecurityConfig
    features: FeatureConfig

    class Config:
        populate_by_name = True

def parse_array_from_env(val: Optional[str]) -> List[str]:
    if not val:
        return ["*"]
    return [s.strip() for s in val.split(",") if s.strip()]

def load_config() -> Config:
    raw = {
        "slack": {
            "SLACK_BOT_TOKEN": os.getenv("SLACK_BOT_TOKEN", ""),
            "SLACK_APP_TOKEN": os.getenv("SLACK_APP_TOKEN", ""),
            "SLACK_USER_TOKEN": os.getenv("SLACK_USER_TOKEN"),
            "SLACK_SIGNING_SECRET": os.getenv("SLACK_SIGNING_SECRET"),
        },
        "ai": {
            "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY"),
            "OPENAI_API_KEY": os.getenv("OPENAI_API_KEY"),
            "DEFAULT_MODEL": os.getenv("DEFAULT_MODEL", "claude-sonnet-4-20250514"),
        },
        "rag": {
            "enabled": os.getenv("RAG_ENABLED", "true").lower() != "false",
            "embedding_model": os.getenv("RAG_EMBEDDING_MODEL", "text-embedding-3-small"),
            "vector_db_path": os.getenv("RAG_VECTOR_DB_PATH", "./data/chroma"),
            "index_interval_hours": int(os.getenv("RAG_INDEX_INTERVAL_HOURS", "1")),
            "max_results": int(os.getenv("RAG_MAX_RESULTS", "10")),
            "min_similarity": float(os.getenv("RAG_MIN_SIMILARITY", "0.5")),
        },
        "memory": {
            "enabled": os.getenv("MEMORY_ENABLED", "true").lower() != "false",
            "extraction_model": os.getenv("MEMORY_EXTRACTION_MODEL", "gpt-4o-mini"),
        },
        "app": {
            "log_level": os.getenv("LOG_LEVEL", "info").lower(),
            "database_path": os.getenv("DATABASE_PATH", "./data/assistant.db"),
            "max_history_messages": int(os.getenv("MAX_HISTORY_MESSAGES", "50")),
            "session_timeout_minutes": int(os.getenv("SESSION_TIMEOUT_MINUTES", "60")),
        },
        "security": {
            "dm_policy": os.getenv("DM_POLICY", "pairing").lower(),
            "allowed_users": parse_array_from_env(os.getenv("ALLOWED_USERS")),
            "allowed_channels": parse_array_from_env(os.getenv("ALLOWED_CHANNELS")),
        },
        "features": {
            "thread_summary": os.getenv("ENABLE_THREAD_SUMMARY", "true").lower() != "false",
            "task_scheduler": os.getenv("ENABLE_TASK_SCHEDULER", "true").lower() != "false",
            "reactions": os.getenv("ENABLE_REACTIONS", "true").lower() != "false",
            "typing_indicator": os.getenv("ENABLE_TYPING_INDICATOR", "true").lower() != "false",
        }
    }
    
    try:
        config_obj = Config(**raw)
        
        if not config_obj.slack.bot_token:
            print("Configuration validation failed: SLACK_BOT_TOKEN is required", file=sys.stderr)
            sys.exit(1)
        if not config_obj.slack.app_token:
            print("Configuration validation failed: SLACK_APP_TOKEN is required", file=sys.stderr)
            sys.exit(1)
        if not config_obj.ai.anthropic_api_key and not config_obj.ai.openai_api_key:
            print("Configuration validation failed: At least one AI provider (Anthropic or OpenAI) must be configured", file=sys.stderr)
            sys.exit(1)
            
        return config_obj
    except Exception as e:
        print(f"Configuration validation failed:\n{e}", file=sys.stderr)
        sys.exit(1)

config = load_config()
