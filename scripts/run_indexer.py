import os
import sys
import asyncio

# Resolve paths
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.rag import initialize_vector_store, run_index, get_document_count
from app.utils.logger import create_module_logger

logger = create_module_logger("manual-indexer")

async def main():
    logger.info("Starting manual indexing...")

    try:
        # Initialize vector store
        initialize_vector_store()
        before_count = get_document_count()
        logger.info(f"Documents before indexing: {before_count}")

        # Run indexer
        result = await run_index()
        
        # Get final count
        after_count = get_document_count()
        
        logger.info("=" * 50)
        logger.info("Indexing Complete!")
        logger.info(f"  • Documents indexed: {result['indexed']}")
        logger.info(f"  • Errors: {result['errors']}")
        logger.info(f"  • Total documents: {after_count}")
        logger.info("=" * 50)

    except Exception as e:
        logger.error(f"Indexing failed: {e}", exc_info=True)
        sys.exit(1)

    sys.exit(0)

if __name__ == "__main__":
    asyncio.run(main())
