import asyncio
import signal
import sys
import time
from app.config import config
from app.utils.logger import create_module_logger, setup_logger
from app.memory.database import initialize_database, close_database
from app.rag import initialize_vector_store, start_indexer, stop_indexer, get_document_count
from app.memory_ai import initialize_memory, is_memory_enabled
from app.mcp import initialize_mcp, shutdown_mcp, is_mcp_enabled, get_connected_servers
from app.tools.scheduler import task_scheduler
from app.channels.slack import start_slack_app, stop_slack_app

logger = create_module_logger("main")

async def main():
    logger.info("=" * 50)
    logger.info("Starting Slack AI Assistant v2 (Python)")
    logger.info("=" * 50)

    try:
        # 1. Initialize SQLite database
        logger.info("Initializing database...")
        initialize_database()
        logger.info("✅ Database initialized")

        # 2. Initialize RAG if enabled
        if config.rag.enabled:
            logger.info("Initializing RAG system...")
            initialize_vector_store()
            doc_count = get_document_count()
            logger.info(f"✅ Vector store initialized ({doc_count} documents)")
            
            # Start background indexer
            start_indexer()
            logger.info("✅ Background indexer started")
        else:
            logger.info("⏭️  RAG system disabled")

        # 3. Initialize memory
        if config.memory.enabled:
            logger.info("Initializing memory system (mem0)...")
            initialize_memory()
            if is_memory_enabled():
                logger.info("✅ Memory system initialized")
            else:
                logger.warning("⚠️  Memory system failed to initialize (will continue without memory)")
        else:
            logger.info("⏭️  Memory system disabled")

        # 4. Initialize MCP
        logger.info("Initializing MCP servers...")
        await initialize_mcp()
        if is_mcp_enabled():
            logger.info(f"✅ MCP initialized: {', '.join(get_connected_servers())}")
        else:
            logger.info("⏭️  No MCP servers connected (set GITHUB_PERSONAL_ACCESS_TOKEN or NOTION_API_TOKEN)")

        # 5. Start Slack app
        logger.info("Starting Slack app...")
        await start_slack_app()
        logger.info("✅ Slack app started")

        logger.info("=" * 50)
        logger.info("🚀 Slack AI Assistant v2 is running!")
        logger.info("=" * 50)
        logger.info("Features enabled:")
        logger.info(f"  • RAG (Semantic Search): {'✅' if config.rag.enabled else '❌'}")
        logger.info(f"  • Long-Term Memory: {'✅' if config.memory.enabled and is_memory_enabled() else '❌'}")
        logger.info(f"  • MCP (GitHub/Notion): {f'✅ {', '.join(get_connected_servers())}' if is_mcp_enabled() else '❌'}")
        logger.info("  • Task Scheduler: ✅")
        logger.info(f"  • AI Model: {config.ai.default_model}")
        logger.info("=" * 50)
        logger.info("Press Ctrl+C to stop")

        while True:
            await asyncio.sleep(3600)

    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    except Exception as e:
        logger.critical(f"Failed to start application: {e}", exc_info=True)
        sys.exit(1)

async def shutdown():
    logger.info("\nShutting down gracefully...")
    
    try:
        logger.info("Stopping Slack app...")
        await stop_slack_app()
    except Exception as e:
        logger.error(f"Error stopping Slack app: {e}")

    try:
        logger.info("Stopping MCP servers...")
        await shutdown_mcp()
    except Exception as e:
        logger.error(f"Error stopping MCP servers: {e}")

    if config.rag.enabled:
        try:
            logger.info("Stopping indexer...")
            stop_indexer()
        except Exception as e:
            logger.error(f"Error stopping indexer: {e}")

    try:
        logger.info("Closing database...")
        close_database()
    except Exception as e:
        logger.error(f"Error closing database: {e}")

    logger.info("✅ Shutdown complete")

async def shutdown_and_exit():
    await shutdown()
    sys.exit(0)

if __name__ == "__main__":
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    if sys.platform != "win32":
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda: asyncio.create_task(shutdown_and_exit()))
            except Exception:
                pass
                
    try:
        loop.run_until_complete(main())
    except KeyboardInterrupt:
        loop.run_until_complete(shutdown_and_exit())
