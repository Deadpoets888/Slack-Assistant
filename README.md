# 🤖 Slack AI Assistant v2 (Python Edition)

> **A production-ready, highly modular Slack bot written in Python, featuring Retrieval-Augmented Generation (RAG), personalized long-term memory (mem0), and Model Context Protocol (MCP) tool orchestration.**

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Slack](https://img.shields.io/badge/Slack-Bolt--Python-purple.svg)](https://slack.dev/bolt-python/)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![OpenAI](https://img.shields.io/badge/OpenAI-API-green.svg)](https://openai.com/)

---

## 📋 Table of Contents

- [Overview](#-overview)
- [Features](#-features)
- [Architecture](#-architecture)
  - [High-Level Architecture](#high-level-architecture)
  - [Component Deep Dive](#component-deep-dive)
  - [Tool Execution Flow](#tool-execution-flow)
- [How It Works](#-how-it-works)
  - [Message Processing Flow](#message-processing-flow)
- [Subsystem Breakdowns](#-subsystem-breakdowns)
  - [1. RAG (Retrieval-Augmented Generation)](#1-rag-retrieval-augmented-generation)
  - [2. Memory System (mem0)](#2-memory-system-mem0)
  - [3. MCP (Model Context Protocol)](#3-mcp-model-context-protocol)
- [Installation & Setup](#-installation--setup)
- [Configuration](#-configuration)
- [Usage Examples](#-usage-examples)
- [Available Tools](#-available-tools)
- [Project Structure](#-project-structure)
- [Troubleshooting](#-troubleshooting)
- [License](#-license)

---

## 🌟 Overview

The Slack AI Assistant v2 is an advanced companion for your workspace. It integrates historical context, user preferences, and developer tools directly into your chat interface. 

| Subsystem | Core Purpose | Underlying Technology |
| :--- | :--- | :--- |
| **RAG** | Search & retrieve Slack history semantically | OpenAI Embeddings + Local Cosine Store |
| **Memory** | Remember user preferences & context across DMs | mem0.ai SDK & direct HTTP fallback |
| **MCP** | Interact with external toolkits (GitHub, Notion) | JSON-RPC stdio subprocess runner |

### How does it compare?

```text
Traditional Bot:  User ──▶ LLM ──▶ Response (no history, no memory, no tools)

This Bot:         User ──▶ Memory Recall ──▶ RAG Context ──▶ LLM + 59 Tools ──▶ Action ──▶ Memory Save
                             │                │                  │
                       "User is..."     "On Oct 5, we..."   "Created GitHub Issue #42"
```

---

## ✨ Features

### 🔍 RAG (Retrieval Augmented Generation)
*   **Lightweight Semantic Search**: Compares query vector representations against indexed channel logs using mathematical cosine similarity.
*   **Background Indexing**: Automatic hourly syncs that fetch new Slack channel histories, preprocess contents, and build embeddings.
*   **Filtering Heuristics**: Parses users, channels (`#name`), and timestamps dynamically from conversations to apply vector filters.

### 🧠 Long-Term Memory
*   **Automated Profiles**: Extracts and stores user contexts (e.g. usernames, programming preferences, timezone) in the background.
*   **Transparent Fallback**: Connects using the native `mem0` library, defaulting to structured REST API requests if SDK modules are absent.
*   **Granular Commands**: Allows users to explicitly fetch, write, edit, or wipe their memories in real-time.

### 🔌 MCP (Model Context Protocol)
*   **Subprocess Standard I/O Standard**: Spawns servers as background child processes using Python's `asyncio.subprocess` (with platform-specific execution paths for Windows shells).
*   **Pre-Built Toolsets**: Integrates **GitHub** (26 tools for repos, issues, pull requests, files) and **Notion** (21 tools for pages, workspaces, databases).

### 💬 Rich Slack Experience
*   **DM Security pairing**: Dual-factor pairing codes for new users in private chats.
*   **Thread Summarization**: TL;DR generators that summarize complex channel threads with `/summarize`.
*   **Task Scheduling**: Runs background timers and handles cron schedules (`croniter`) to trigger scheduled notifications.

---

## 🏗 Architecture

### High-Level Architecture

```text
┌─────────────────────────────────────────────────────────────────────────────────┐
│                                 SLACK WORKSPACE                                 │
│    ┌───────────┐      ┌───────────┐       ┌───────────┐      ┌───────────┐      │
│    │ #general  │      │ #dev-team │       │    DMs    │      │ @mentions │      │
│    └─────┬─────┘      └─────┬─────┘       └─────┬─────┘      └─────┬─────┘      │
└──────────┼──────────────────┼───────────────────┼──────────────────┼────────────┘
           │                  │                   │                  │
           └──────────────────┴─────────┬─────────┴──────────────────┘
                                        │
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           SLACK BOLT (Socket Mode)                              │
│                      app/channels/slack.py Event Layer                          │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
                                        ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│                        AI AGENT - app/agents/agent.py                           │
│  ┌───────────────────────────────────────────────────────────────────────────┐  │
│  │                            CONTEXT ASSEMBLY                               │  │
│  │  ┌────────────────┐      ┌────────────────┐      ┌────────────────┐      │  │
│  │  │ MEMORY CONTEXT │      │  RAG CONTEXT   │      │ SESSION HISTORY│      │  │
│  │  │ "User prefers  │      │ "On Oct 5, the │      │  Last 10 chat  │      │  │
│  │  │  Python code"  │      │  team said..." │      │  replies       │      │  │
│  │  └────────────────┘      └────────────────┘      └────────────────┘      │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                       │                                         │
│                                       ▼                                         │
│  ┌───────────────────────────────────────────────────────────────────────────┐  │
│  │                       59 DYNAMICALLY EXPOSED TOOLS                       │  │
│  │  ┌────────────────┐      ┌────────────────┐      ┌────────────────┐      │  │
│  │  │  SLACK TOOLS   │      │  GITHUB TOOLS  │      │  NOTION TOOLS  │      │  │
│  │  │   (12 tools)   │      │   (26 tools)   │      │   (21 tools)   │      │  │
│  │  │ • search_kb    │      │ • create_issue │      │ • search       │      │  │
│  │  │ • send_message │      │ • list_repos   │      │ • get_page     │      │  │
│  │  │ • scheduler... │      │ • get_file     │      │ • query_db     │      │  │
│  │  └────────────────┘      └────────────────┘      └────────────────┘      │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────────┘
       │                                │                                │
       ▼                                ▼                                ▼
┌──────────────┐                ┌──────────────┐                ┌──────────────┐
│  LOCAL DISK  │                │  MEM0 CLOUD  │                │ MCP SERVERS  │
│ (vectors.json│                │  API Storage │                │ (Subprocess  │
│ assistant.db)│                │              │                │ GitHub/Notion│
└──────────────┘                └──────────────┘                └──────────────┘
```

---

### Component Deep Dive

#### 1. Slack Interface (`app/channels/slack.py`)
Handles Socket connections, registers callbacks, and implements filtering policies:

```text
┌──────────────────────────────────────────────────────────────────┐
│                   SLACK SOCKET EVENT ROUTING                     │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│ INCOMING EVENT TRIGGERS:                                         │
│  ├── message (DM)        ──▶ Check DM Security Pairing ──▶ Run   │
│  ├── message (channel)   ──▶ Filter Bot Mention ──▶ Run          │
│  ├── app_mention         ──▶ Direct Execution Flow               │
│  ├── reaction_added      ──▶ Debug Logging                       │
│  └── Slash commands      ──▶ /approve, /assistant-status         │
│                                                                  │
│ INLINE TEXT MATCHERS:                                            │
│  ├── "help"              ──▶ Show Help Screen                    │
│  ├── "summarize"/"tldr"  ──▶ Run thread summarization            │
│  ├── "my tasks"          ──▶ Get scheduler lists                 │
│  ├── "cancel task [id]"  ──▶ Remove scheduler chron              │
│  └── "/reset"            ──▶ Wipe SQLite message cache           │
│                                                                  │
│ EXECUTOR PIPELINE:                                               │
│  └── Generic text        ──▶ process_message() in agent.py       │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

#### 2. Agent Core (`app/agents/agent.py`)
Asynchronous orchestration engine utilizing OpenAI completions and parallel tool dispatch:

```text
┌──────────────────────────────────────────────────────────────────┐
│                           AI AGENT RUN                           │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│ process_message(user_message, context)                           │
│  │                                                               │
│  ├── 1. Memory Query (Asynchronous)                              │
│  │   └── search_memory(message, user_id) ──▶ memory_context      │
│  │                                                               │
│  ├── 2. RAG Pre-Evaluation                                       │
│  │   └── should_use_rag(query) ──▶ retrieve() ──▶ rag_context    │
│  │                                                               │
│  ├── 3. Context Construction                                     │
│  │   ├── SYSTEM_PROMPT (GitHub/Notion formatting guidelines)     │
│  │   ├── User Memory context                                     │
│  │   ├── Retrieved Slack RAG context                             │
│  │   ├── Active session history (past 10 lines from SQLite)      │
│  │   └── Current query payload                                   │
│  │                                                               │
│  ├── 4. Tool Registry Assembly                                   │
│  │   ├── Slack Native built-ins                                  │
│  │   └── Active MCP processes (GitHub + Notion)                  │
│  │                                                               │
│  ├── 5. Chat Completion Loop (parallel tool dispatching)         │
│  │   └── While LLM outputs tool_calls:                           │
│  │       ├── Execute Tool Action (Built-in or MCP JSON-RPC)      │
│  │       ├── Append result to prompt history                     │
│  │       └── Call LLM again                                      │
│  │                                                               │
│  ├── 6. Memory Extraction (Background Thread)                    │
│  │   └── add_memory() ──▶ Extract and update preferences        │
│  │                                                               │
│  └── 7. Formulate and Return Response Payload                    │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

---

### Tool Execution Flow

```text
┌──────────────────────────────────────────────────────────────────┐
│                       TOOL EXECUTION ROUTE                       │
├──────────────────────────────────────────────────────────────────┤
│                                                                  │
│ execute_tool(name, args, context)                                │
│  │                                                               │
│  ├── BUILT-IN SLACK TOOLS (Executed in-process):                 │
│  │   ├── search_knowledge_base   ──▶ RAG retrieve()              │
│  │   ├── send_message            ──▶ slack WebClient             │
│  │   ├── get_channel_history     ──▶ slack WebClient             │
│  │   ├── schedule_message        ──▶ slack WebClient / Database  │
│  │   ├── set_reminder            ──▶ slack WebClient             │
│  │   ├── list_channels           ──▶ slack WebClient             │
│  │   ├── list_users              ──▶ slack WebClient             │
│  │   └── Memory CRUD ops         ──▶ mem_client mapping          │
│  │                                                               │
│  └── MCP EXTERNAL TOOLS (Routed to JSON-RPC processes):          │
│      ├── parse_tool_name("github_create_issue")                  │
│      │   └── { server: "github", tool: "create_issue" }          │
│      └── execute_mcp_tool(server, tool, args)                     │
│          └── Send stdin message ──▶ Subprocess ──▶ Read stdout   │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

---

## 🔄 How It Works

### Message Processing Flow

Here is a step-by-step example of how the bot processes a multi-stage user request:

```text
User: "Search Slack for bugs we discussed, then create GitHub issues for them"
 │
 ▼
Step 1: Slack Socket Event Received
 ├── slack_bolt receives event
 ├── Validates pairing status (approved user)
 ├── Injects eyes (👀) reaction on trigger message
 └── Fetches session ID from assistant.db (e.g. "dm:U050Y4SNQF3")
 │
 ▼
Step 2: Memory Retrieval
 ├── Queries mem0 Cloud for user profile preferences
 └── Found fact: "User's GitHub organization is VizuaraAI"
 │
 ▼
Step 3: RAG Pre-Evaluation
 ├── should_use_rag() parses keywords ("discussed")
 ├── Calls retriever.py to run cosine similarity against vectors.json
 └── Retrieves 5 matching threads detailing login timeouts
 │
 ▼
Step 4: LLM Context Compilation
 └── Builds message context: System prompt + Memory facts + RAG history + User message
 │
 ▼
Step 5: Decision & Parallel Tool Invocation Loop
 ├── LLM calls search_knowledge_base(query="login bugs")
 ├── RAG tool returns matches to LLM
 ├── LLM calls github_create_issue(owner="VizuaraAI", repo="nano-kimi", title="Fix login timeout bug")
 └── MCP client routes request to node-github child process stdio
 │
 ▼
Step 6: Background Memory Extraction
 └── Spawns background task to upload memory: "User manages issues on nano-kimi repo"
 │
 ▼
Step 7: Respond to Slack
 ├── Removes eyes (👀) reaction
 ├── Sends confirmation: "I found the bug details and created GitHub Issue #42."
 └── Updates SQLite messages database
```

---

## 🔌 Subsystem Breakdowns

### 1. RAG (Retrieval-Augmented Generation)

To avoid compiling heavy vector databases (such as ChromaDB or FAISS) that require native binaries, the python-bot implements a simple, file-serialized vector store (`app/rag/vectorstore.py`).

```text
   INDEXING PHASE (Background Loop)
   ┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
   │    Slack     │     │ Message Prep │     │  Embeddings  │     │ JSON Storage │
   │   Channels   │───▶ │ • Strip links│───▶ │ OpenAI API   │───▶ │ vectors.json │
   │ (#dev-team)  │     │ • Clear bots │     │ text-embed-3 │     │  (1536 dims) │
   └──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘

   RETRIEVAL PHASE (Query Execution)
   ┌──────────────┐     ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
   │  User Query  │     │ Query Vector │     │ Mathematical │     │ Top Matches  │
   │ "What did we │───▶ │ OpenAI API   │───▶ │    Cosine    │───▶ │ Sorted list  │
   │   decide?"   │     │ text-embed-3 │     │  Similarity  │     │  by score    │
   └──────────────┘     └──────────────┘     └──────────────┘     └──────────────┘
```

*   **Custom Vector Store**: Vectors are serialized to disk under `./data/chroma/vectors.json`.
*   **Cosine Similarity Formula**:
    $$\text{similarity} = \frac{\mathbf{A} \cdot \mathbf{B}}{\|\mathbf{A}\| \|\mathbf{B}\|}$$

---

### 2. Memory System (mem0)

Long-term user contextual memory utilizes `mem0ai`. The integration incorporates automatic SDK-to-HTTP fallback protection:

```python
# app/memory_ai/mem0_client.py
try:
    from mem0 import MemoryClient
    _memory_client = MemoryClient(api_key=_api_key)
    logger.info("mem0 python client initialized via SDK")
except ImportError:
    _use_fallback_http = True
    logger.info("mem0 python client initialized via direct HTTP fallback")
```
*   If `mem0ai` is not in virtual environment, queries route directly to `https://api.mem0.ai/v1/memories/` using the standard `requests` module.

---

### 3. MCP (Model Context Protocol)

The Model Context Protocol allows the assistant to execute operations outside its sandbox by running standalone JSON-RPC servers:

*   **Subprocess Launcher**: Uses Python's `asyncio.create_subprocess_exec` (Linux/macOS) and `asyncio.create_subprocess_shell` (Windows).
*   **Dynamic Tool Mapping**: Tool input schemas are fetched from the server and translated into OpenAI's tool format structure at runtime via `tool_converter.py`.

```text
┌──────────────┐  JSON-RPC stdio  ┌────────────────┐   External APIs   ┌──────────────┐
│  AI Agent    │ ◀──────────────▶ │  MCP Server    │ ◀───────────────▶ │ GitHub /     │
│ (python-bot) │                  │ (Node/npx Sub) │                   │ Notion APIs  │
└──────────────┘                  └────────────────┘                   └──────────────┘
```

---

## 🚀 Installation & Setup

### 1. Configure the Environment
Ensure your Python environment is ready.

```bash
# Clone the repository
cd python-bot

# Create virtual environment
python -m venv venv

# Activate (Windows PowerShell)
.\venv\Scripts\Activate.ps1
# Activate (Linux / macOS)
source venv/bin/activate

# Install required packages
pip install -r requirements.txt
```

### 2. Configure Environment variables
Create a `.env` file in the root directory (see [Configuration](#-configuration) details below).

### 3. Setup SQLite DB Layout
Run the setup database utility script to create the local tables:
```bash
python scripts/setup_db.py
```
If a database exists, the script asks for confirmation before resetting schemas.

### 4. Execute the Application
```bash
python -m app.main
```

### Expected Startup Logs:
```text
2026-06-30 11:10:00 [INFO] [main]: Initializing database...
2026-06-30 11:10:01 [INFO] [database]: Database ready
2026-06-30 11:10:01 [INFO] [main]: ✅ Database initialized
2026-06-30 11:10:01 [INFO] [main]: Initializing RAG system...
2026-06-30 11:10:01 [INFO] [vectorstore]: Vector store initialized. Collection has 254 documents.
2026-06-30 11:10:01 [INFO] [main]: ✅ Vector store initialized (254 documents)
2026-06-30 11:10:01 [INFO] [indexer]: Indexer scheduled to run every 60 minutes
2026-06-30 11:10:01 [INFO] [main]: ✅ Background indexer started
2026-06-30 11:10:02 [INFO] [mem0-client]: mem0 python client initialized via direct HTTP fallback
2026-06-30 11:10:02 [INFO] [main]: ✅ Memory system initialized
2026-06-30 11:10:02 [INFO] [main]: Initializing MCP servers...
2026-06-30 11:10:03 [INFO] [mcp-client]: MCP server github connected with 26 tools
2026-06-30 11:10:04 [INFO] [mcp-client]: MCP server notion connected with 21 tools
2026-06-30 11:10:04 [INFO] [main]: ✅ MCP initialized: github, notion
2026-06-30 11:10:04 [INFO] [slack]: Slack app started! Bot user ID: U050Y4SNQF3
2026-06-30 11:10:04 [INFO] [slack]: Task scheduler started
2026-06-30 11:10:04 [INFO] [main]: ✅ Slack app started
2026-06-30 11:10:04 [INFO] [main]: 🚀 Slack AI Assistant v2 is running!
```

---

## ⚙️ Configuration

### Environment Variables

Configure these settings inside the `.env` file:

| Variable Name | Required | Default | Purpose |
| :--- | :--- | :--- | :--- |
| `SLACK_BOT_TOKEN` | **Yes** | - | OAuth Token (starts with `xoxb-`) |
| `SLACK_APP_TOKEN` | **Yes** | - | App Token (starts with `xapp-`) |
| `SLACK_USER_TOKEN` | No | - | User token (`xoxp-`) for native reminders |
| `SLACK_SIGNING_SECRET`| No | - | Bolt verification key |
| `OPENAI_API_KEY` | **Yes** | - | OpenAI model key |
| `ANTHROPIC_API_KEY` | No | - | Anthropic key for agent execution |
| `DEFAULT_MODEL` | No | `claude-sonnet-4-20250514` | Default orchestrator model |
| `MEM0_API_KEY` | No | - | Cloud memory backend authorization key |
| `DM_POLICY` | No | `pairing` | Verification style: `open`, `pairing`, `allowlist` |
| `ALLOWED_USERS` | No | `*` | List of allowed users |
| `ALLOWED_CHANNELS` | No | `*` | List of allowed channels |
| `RAG_ENABLED` | No | `true` | Toggle semantic retrieval |

---

## 💡 Usage Examples

### 1. RAG Search History
```text
User: "What did the team say about our production build failures last week?"
Bot:  Based on Slack history, here are the relevant discussions:

      1. [Oct 20 in #dev-team] @john: "Production build is failing due to a missing dependency." (relevance: 92%)
      2. [Oct 20 in #dev-team] @jane: "Fixed. I've updated the requirements.txt file." (relevance: 88%)

      Summary: The build failed due to missing dependencies, which @jane resolved by updating the requirements configuration.
```

### 2. Long-Term Memory
```text
User: "Remember that my GitHub organization is VizuaraAI"
Bot:  ✅ Got it! I've saved that: "User's GitHub organization is VizuaraAI".

... (Later Session) ...

User: "List my repositories"
Bot:  Using organization 'VizuaraAI', here are your repositories:
      • nano-kimi - Implementation of nano-kimi from scratch.
      • Mixture_of_Experts - MoE implementations in PyTorch.
```

### 3. Task Automation
```text
User: "Schedule a recurring message to #general: 'Weekly Standup time!' every monday at 9am"
Bot:  ✅ Recurring message scheduled!
      📍 Channel: #general
      🔄 Schedule: every monday at 9am
      ⏰ Cron expression: `0 9 * * 1`
      🆔 Task #14
```

---

## 🔧 Available Tools

When executing commands, the LLM has access to a toolkit of 59 operations:

### Slack & Memory Operations (12 Tools)
*   `search_knowledge_base`: Semantic search over indexed channel messages.
*   `send_message`: Sends a message to a channel or user.
*   `get_channel_history`: Fetches live history from a channel.
*   `schedule_message`: Schedules a one-time message.
*   `schedule_recurring_message`: Schedules a task using cron patterns.
*   `set_reminder`: Creates a reminder.
*   `get_my_memories`: Returns stored user memories.
*   `remember_this`: Commits a fact to long-term memory.
*   `forget_about` / `forget_everything`: Deletes memories.

### GitHub Toolset via MCP (26 Tools)
*   `github_search_repositories`: Queries repositories.
*   `github_create_issue`: Registers a new issue.
*   `github_create_pull_request`: Submits a PR.
*   `github_get_file_contents`: Reads repository files.
*   `github_search_code`: Searches codebases.

### Notion Toolset via MCP (21 Tools)
*   `notion_search`: Searches Notion spaces.
*   `notion_get_page`: Fetches page content.
*   `notion_create_page`: Adds a page.
*   `notion_query_database`: Queries databases.

---

## 📁 Project Structure

```text
python-bot/
├── app/
│   ├── main.py              # System entry point
│   ├── config.py            # Pydantic validation schemas
│   ├── agents/
│   │   └── agent.py         # AI orchestrator & completion loops
│   ├── channels/
│   │   └── slack.py         # Slack Socket mode & Command handlers
│   ├── mcp/
│   │   ├── client.py        # Subprocess manager
│   │   ├── config.py        # Env & mcp-config JSON loader
│   │   └── tool_converter.py# Translates MCP format to OpenAI tools
│   ├── memory/
│   │   └── database.py      # SQLite connection layer (sessions, schedules)
│   ├── memory_ai/
│   │   └── mem0_client.py   # API and SDK memory wrapper
│   ├── rag/
│   │   ├── embeddings.py    # OpenAI embedding call & Cosine calculation
│   │   ├── indexer.py       # Background sync loop
│   │   ├── retriever.py     # Filter parsing & keyword extraction
│   │   └── vectorstore.py   # JSON storage backend
│   └── tools/
│       ├── scheduler.py     # Cron scheduling
│       └── slack_actions.py # Slack API wrappers
└── scripts/
    ├── setup_db.py          # Database setup
    ├── run_indexer.py       # Immediate RAG sync execution
    └── test_rag.py          # Vector test utility
```

---

## 🐛 Troubleshooting

### 1. "MCP server not connected"
Ensure your tokens are configured in the `.env` file:
```bash
# Verify tokens are set in environment
echo $GITHUB_PERSONAL_ACCESS_TOKEN
echo $NOTION_API_TOKEN
```
Make sure `node` and `npx` are installed and globally accessible on your host machine.

### 2. "RAG returns 0 results"
*   Ensure the bot is a member of the channels you want to index. Run `/invite @BotName` inside the channel in Slack.
*   Check that background indexing has run, or run it manually:
    ```bash
    python scripts/run_indexer.py
    ```

### 3. "SQLite Database is Locked"
The database uses **WAL (Write-Ahead Logging)** mode to handle concurrent operations. If locks occur, ensure no other python processes are holding handles on `data/assistant.db`.

---

## 📄 License

Licensed under the MIT License. See `LICENSE` for details.

