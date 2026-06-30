import os
import sys
import asyncio

# Resolve paths
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.rag.vectorstore import initialize_vector_store, get_document_count, search
from app.rag.embeddings import create_embedding

async def main():
    print("Initializing vector store...")
    initialize_vector_store()
    
    count = get_document_count()
    print(f"Total documents: {count}")
    
    if count == 0:
        print("No documents indexed!")
        return

    # Test search without channel filter
    print('\n--- Test 1: Search "SOP LOR" without channel filter ---')
    embedding1 = create_embedding('SOP LOR')
    results1 = search(embedding1, limit=5)
    print(f"Found {len(results1)} results:")
    for i, r in enumerate(results1):
        print(f"{i+1}. [{r['metadata'].get('channelName')}] {r['text'][:100]}... (score: {r['score']:.3f})")

    # Test search with channel filter
    print('\n--- Test 2: Search "SOP LOR" in saurav-ltm ---')
    results2 = search(embedding1, limit=5, channel_name='saurav-ltm')
    print(f"Found {len(results2)} results:")
    for i, r in enumerate(results2):
        print(f"{i+1}. [{r['metadata'].get('channelName')}] {r['text'][:100]}... (score: {r['score']:.3f})")

    # Test generic search
    print('\n--- Test 3: Generic search for ANY content ---')
    embedding3 = create_embedding('discussion conversation')
    results3 = search(embedding3, limit=5)
    print(f"Found {len(results3)} results:")
    for i, r in enumerate(results3):
        print(f"{i+1}. [{r['metadata'].get('channelName')}] {r['text'][:100]}... (score: {r['score']:.3f})")

    # List unique channels in the store
    print('\n--- Test 4: Sample documents from vector store ---')
    embedding_hello = create_embedding('hello')
    all_results = search(embedding_hello, limit=20)
    channels = set(r['metadata'].get('channelName') for r in all_results if r['metadata'].get('channelName'))
    print('Channels in vector store:', ', '.join(channels))

if __name__ == "__main__":
    asyncio.run(main())
