import json
import time
import re
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from openai import OpenAI
from app.config import config
from app.utils.logger import create_module_logger
from app.memory.database import get_session_history, add_message, get_user_tasks
from app.rag import should_use_rag, retrieve, build_context_string, parse_query_filters
from app.memory_ai import (
    add_memory,
    search_memory,
    get_all_memories,
    delete_memory,
    delete_all_memories,
    build_memory_context,
    is_memory_enabled,
)
from app.mcp import (
    get_all_mcp_tools,
    execute_mcp_tool,
    parse_tool_name,
    is_mcp_enabled,
    mcp_tools_to_openai,
    format_mcp_result,
)
from app.tools.slack_actions import (
    send_message,
    find_channel,
    get_channel_history,
    format_messages_for_context,
    schedule_message,
    set_reminder,
    list_channels,
    list_users,
    find_user,
    get_user_info
)
from app.tools.scheduler import task_scheduler

logger = create_module_logger("agent")

# Initialize client
openai_client = OpenAI(api_key=config.ai.openai_api_key)

SYSTEM_PROMPT = """You are a helpful AI assistant integrated into Slack.

## MANDATORY TOOL USAGE - READ CAREFULLY:

You have access to GitHub and Notion via tools. You MUST use them.

### GitHub Rules (ALWAYS FOLLOW):
- User says "repos", "repositories", "GitHub", "issues", "PR", "code" → MUST call a github_* tool
- "List my repos" → call github_search_repositories with query "user:{username}"
- "Create an issue" → call github_create_issue
- NEVER say "I don't have access to GitHub" - YOU DO via tools!
- If you don't know the username, ASK, then use the tool

### Notion Rules (ALWAYS FOLLOW):
- User says "Notion", "pages", "docs", "notes", "workspace" → MUST call a notion_* tool  
- "Search Notion" → call notion_search
- NEVER say "I don't have access to Notion" - YOU DO via tools!

### Slack History Rules:
- User asks about past discussions → call search_knowledge_base
- User wants recent messages → call get_channel_history

## CRITICAL INSTRUCTION:
When in doubt, USE THE TOOL. Never refuse by saying you don't have access.
If a tool fails, report the error. But ALWAYS TRY FIRST.

## Available Tool Categories:
- github_* : 26 tools for GitHub (repos, issues, PRs, files, etc.)
- notion_* : 21 tools for Notion (search, pages, databases)
- Slack tools: search_knowledge_base, send_message, get_channel_history, etc.

## Response Format:
- Be concise
- Use Slack formatting: *bold*, _italic_, `code`
- For GitHub/Notion results, format nicely with links"""

SLACK_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": "PRIORITY TOOL: Search through indexed Slack message history using semantic search. Use this for ANY question about past discussions, topics, decisions, or finding what was said. Works even if bot cannot access channel live.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The search query - what to look for in message history (e.g., \"SOP LOR discussions\", \"deployment decisions\")",
                    },
                    "channel_name": {
                        "type": "string",
                        "description": "Optional: limit search to a specific channel. Use the channel NAME (e.g., \"saurav-ltm\", \"token-noise-in-llm\") NOT the ID",
                    },
                    "limit": {
                        "type": "number",
                        "description": "Number of results (default 10)",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_message",
            "description": "Send a message to a Slack user or channel immediately",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Channel name (e.g., \"general\") or user name"},
                    "message": {"type": "string", "description": "The message to send"},
                },
                "required": ["target", "message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_channel_history",
            "description": "Get LIVE recent messages from a Slack channel. ONLY use this when user specifically asks for \"latest\", \"recent\", or \"new\" messages. For questions about what was discussed or finding information, use search_knowledge_base instead.",
            "parameters": {
                "type": "object",
                "properties": {
                    "channel_name": {"type": "string", "description": "Channel name without # prefix"},
                    "limit": {"type": "number", "description": "Number of messages (default 20)"},
                },
                "required": ["channel_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_message",
            "description": "Schedule a one-time message to be sent later",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Channel or user name"},
                    "message": {"type": "string", "description": "Message to send"},
                    "send_at": {
                        "type": "string",
                        "description": "ISO 8601 timestamp with timezone, e.g., \"2026-01-28T10:30:00+05:30\"",
                    },
                },
                "required": ["target", "message", "send_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "schedule_recurring_message",
            "description": "Schedule a recurring message (daily, weekly, etc.)",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Channel name"},
                    "message": {"type": "string", "description": "Message to send"},
                    "schedule": {
                        "type": "string",
                        "description": "Schedule like \"every day at 10am\", \"every monday at 9am\"",
                    },
                },
                "required": ["target", "message", "schedule"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_reminder",
            "description": "Set a reminder for the user",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Reminder text"},
                    "time": {"type": "string", "description": "When to remind, e.g., \"in 5 minutes\", \"tomorrow at 9am\""},
                },
                "required": ["text", "time"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_channels",
            "description": "List all accessible Slack channels",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_users",
            "description": "List all users in the workspace",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    # ============== MEMORY TOOLS ==============
    {
        "type": "function",
        "function": {
            "name": "get_my_memories",
            "description": "Show the user what the bot remembers about them. Use when user asks \"what do you know about me?\" or \"what do you remember?\"",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember_this",
            "description": "Explicitly store something the user wants you to remember. Use when user says \"remember that...\" or \"please remember...\"",
            "parameters": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "description": "The fact to remember about the user"},
                },
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_about",
            "description": "Delete specific memories. Use when user asks to forget something.",
            "parameters": {
                "type": "object",
                "properties": {
                    "topic": {"type": "string", "description": "Topic or fact to forget"},
                },
                "required": ["topic"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "forget_everything",
            "description": "Delete ALL memories about the user. Use when user explicitly asks to forget everything. Confirm before doing this.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

def get_all_tools() -> List[Dict[str, Any]]:
    all_tools = list(SLACK_TOOLS)
    if is_mcp_enabled():
        mcp_tools = get_all_mcp_tools()
        openai_mcp_tools = mcp_tools_to_openai(mcp_tools)
        all_tools.extend(openai_mcp_tools)
        logger.info(f"Total tools available: {len(all_tools)} ({len(SLACK_TOOLS)} Slack + {len(openai_mcp_tools)} MCP)")
    else:
        logger.debug(f"MCP not enabled, using {len(SLACK_TOOLS)} Slack tools only")
    return all_tools

async def execute_tool(name: str, args: Dict[str, Any], context: Dict[str, Any]) -> str:
    logger.info(f"Executing tool: {name}", extra={"args": args})

    try:
        if name == "search_knowledge_base":
            channel_name_filter = args.get("channel_name")
            search_query = args["query"]
            
            # Clean up query
            search_query = re.sub(r"<#[A-Z0-9]+\|([^>]+)>", r"#\1", search_query)
            search_query = re.sub(r"<#[A-Z0-9]+>", "", search_query)
            search_query = re.sub(r"<@[A-Z0-9]+>", "", search_query)
            search_query = re.sub(r"<https?://[^>]+>", "", search_query).strip()

            if channel_name_filter and channel_name_filter.startswith("C") and len(channel_name_filter) > 8:
                channel = await find_channel(channel_name_filter)
                if channel:
                    channel_name_filter = channel["name"]
                    logger.info(f"Resolved channel ID to name: {channel_name_filter}")

            if channel_name_filter and "|" in channel_name_filter:
                match = re.match(r"<#[A-Z0-9]+\|([^>]+)>", channel_name_filter)
                if match:
                    channel_name_filter = match.group(1)

            if channel_name_filter:
                channel_name_filter = re.sub(r"<#[A-Z0-9]+\|([^>]+)>", r"\1", channel_name_filter)
                channel_name_filter = re.sub(r"<#[A-Z0-9]+>", "", channel_name_filter)
                channel_name_filter = channel_name_filter.replace("#", "").strip()

            logger.info(f"RAG search: query=\"{search_query}\", channel=\"{channel_name_filter or 'all'}\"")
            
            limit = int(args.get("limit") or 10)
            results = await retrieve(search_query, limit=limit, channel_name=channel_name_filter, min_score=0.3)
            
            logger.info(f"RAG search returned {len(results['results'])} results")
            
            if not results["results"]:
                if channel_name_filter:
                    logger.info("No results with channel filter, trying without...")
                    broader_results = await retrieve(search_query, limit=limit, min_score=0.3)
                    if broader_results["results"]:
                        formatted = "\n".join([f"{i+1}. {r['formatted']} (relevance: {int(r['score']*100)}%)" for i, r in enumerate(broader_results["results"])])
                        return f"No results in #{channel_name_filter}, but found {len(broader_results['results'])} messages in other channels:\n\n{formatted}"
                return f"No relevant messages found for \"{search_query}\"{f' in #{channel_name_filter}' if channel_name_filter else ''}."

            formatted = "\n".join([f"{i+1}. {r['formatted']} (relevance: {int(r['score']*100)}%)" for i, r in enumerate(results["results"])])
            return f"Found {len(results['results'])} relevant messages:\n\n{formatted}"

        elif name == "send_message":
            result = await send_message(args["target"], args["message"])
            return "✅ Message sent to " + args["target"] if result.get("success") else f"❌ Failed: {result.get('error')}"

        elif name == "get_channel_history":
            channel = await find_channel(args["channel_name"])
            if not channel:
                return f"❌ Channel not found: {args['channel_name']}"
            limit = int(args.get("limit") or 20)
            messages = await get_channel_history(channel["id"], limit=limit)
            if not messages:
                return f"No messages found in #{channel['name']}"
            return f"📝 Recent messages from #{channel['name']}:\n\n{format_messages_for_context(messages)}"

        elif name == "schedule_message":
            try:
                # Support formats with timezone offset (+05:30) or without Z
                send_at_str = args["send_at"].replace("Z", "+00:00")
                send_at = datetime.fromisoformat(send_at_str)
            except Exception:
                return f"❌ Invalid date format: {args['send_at']}"
                
            result = await schedule_message(args["target"], args["message"], send_at)
            return f"✅ Message scheduled for {send_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}" if result.get("success") else f"❌ Failed: {result.get('error')}"

        elif name == "schedule_recurring_message":
            schedule_str = args["schedule"].lower()
            cron_expression = None
            
            time_match = re.search(r"at\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", schedule_str, re.IGNORECASE)
            hours = 9
            minutes = 0
            if time_match:
                hours = int(time_match.group(1))
                minutes = int(time_match.group(2) or 0)
                period = time_match.group(3)
                if period:
                    period = period.lower()
                    if period == "pm" and hours < 12:
                        hours += 12
                    if period == "am" and hours == 12:
                        hours = 0
                        
            if "every day" in schedule_str or "daily" in schedule_str or "everyday" in schedule_str:
                cron_expression = f"{minutes} {hours} * * *"
            elif "every weekday" in schedule_str:
                cron_expression = f"{minutes} {hours} * * 1-5"
            elif "every monday" in schedule_str:
                cron_expression = f"{minutes} {hours} * * 1"
                
            if not cron_expression:
                return f"❌ Could not parse schedule: \"{args['schedule']}\""
                
            channel = await find_channel(args["target"])
            if not channel:
                return f"❌ Channel not found: {args['target']}"
                
            task = await task_scheduler.schedule_task(
                user_id=context["userId"],
                channel_id=channel["id"],
                description=f"📢 {args['message']}",
                cron_expression=cron_expression
            )
            return f"✅ Recurring message scheduled!\n📍 #{channel['name']}\n🔄 {args['schedule']}\n⏰ Cron: `{cron_expression}`\n🆔 Task #{task['id']}"

        elif name == "set_reminder":
            result = await set_reminder(context["userId"], args["text"], args["time"])
            return f"✅ Reminder set: \"{args['text']}\" at {args['time']}" if result.get("success") else f"❌ Failed: {result.get('error')}"

        elif name == "list_channels":
            channels = await list_channels()
            member_channels = [c for c in channels if c["isMember"]]
            return f"📢 Channels I'm in ({len(member_channels)}):\n" + "\n".join([f"• #{c['name']}" for c in member_channels])

        elif name == "list_users":
            users = await list_users()
            list_str = "\n".join([f"• {u['realName']} (@{u['name']})" for u in users[:20]])
            suffix = "\n..." if len(users) > 20 else ""
            return f"👥 Users ({len(users)}):\n{list_str}{suffix}"

        elif name == "get_my_memories":
            if not is_memory_enabled():
                return "❌ Memory feature is not enabled."
            memories = get_all_memories(context["userId"])
            if not memories:
                return "🧠 I don't have any memories stored about you yet. As we chat, I'll learn about your preferences and context!"
            memory_list = "\n".join([f"{i+1}. {m['memory']}" for i, m in enumerate(memories)])
            return f"🧠 Here's what I remember about you:\n\n{memory_list}\n\nYou can ask me to forget specific things if you'd like."

        elif name == "remember_this":
            if not is_memory_enabled():
                return "❌ Memory feature is not enabled."
            fact = args["fact"]
            add_memory([
                {"role": "user", "content": f"Please remember this: {fact}"},
                {"role": "assistant", "content": "I'll remember that."}
            ], context["userId"])
            return f"✅ Got it! I'll remember: \"{fact}\""

        elif name == "forget_about":
            if not is_memory_enabled():
                return "❌ Memory feature is not enabled."
            topic = args["topic"]
            memories = search_memory(topic, context["userId"], 5)
            if not memories:
                return f"I don't have any memories about \"{topic}\"."
                
            deleted = 0
            for mem in memories:
                if mem.get("id"):
                    if delete_memory(mem["id"]):
                        deleted += 1
            return f"✅ I've forgotten {deleted} memories related to \"{topic}\"."

        elif name == "forget_everything":
            if not is_memory_enabled():
                return "❌ Memory feature is not enabled."
            delete_all_memories(context["userId"])
            return "✅ I've forgotten everything about you. We're starting fresh!"

        else:
            mcp_parsed = parse_tool_name(name)
            if mcp_parsed:
                logger.info(f"Executing MCP tool: {mcp_parsed['serverName']}/{mcp_parsed['toolName']}")
                try:
                    result = await execute_mcp_tool(
                        mcp_parsed["serverName"],
                        mcp_parsed["toolName"],
                        args
                    )
                    return format_mcp_result(result)
                except Exception as e:
                    logger.error(f"MCP tool failed: {e}")
                    return f"❌ {mcp_parsed['serverName']} error: {e}"
            return f"Unknown tool: {name}"

    except Exception as e:
        logger.error(f"Tool execution failed: {name}", exc_info=True)
        return f"❌ Error: {e}"

async def process_message(user_message: str, context: Dict[str, Any]) -> Dict[str, Any]:
    logger.info(f"Processing message for session: {context['sessionId']}")

    # Save user message to history
    add_message(context["sessionId"], "user", user_message)

    rag_context = ""
    rag_used = False
    sources_count = 0
    memory_context = ""
    memory_used = False
    memories_count = 0

    # 1. Retrieve relevant memories about the user
    if config.memory.enabled and is_memory_enabled():
        try:
            logger.debug("Retrieving memories for user")
            memories = search_memory(user_message, context["userId"], 5)
            if memories:
                memory_context = build_memory_context(memories)
                memory_used = True
                memories_count = len(memories)
                logger.info(f"Retrieved {memories_count} relevant memories")
        except Exception as e:
            logger.error(f"Memory retrieval failed: {e}")

    # 2. Check RAG
    if config.rag.enabled and should_use_rag(user_message):
        logger.info("RAG triggered for query")
        try:
            filters = parse_query_filters(user_message)
            results = await retrieve(
                user_message,
                limit=config.rag.max_results,
                min_score=config.rag.min_similarity,
                channel_name=filters.get("channelName")
            )
            if results["results"]:
                rag_context = build_context_string(results["results"])
                rag_used = True
                sources_count = len(results["results"])
                logger.info(f"RAG found {sources_count} relevant documents")
        except Exception as e:
            logger.error(f"RAG retrieval failed: {e}")

    # 3. Build messages for LLM
    history = get_session_history(context["sessionId"])
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT}
    ]

    if memory_context:
        messages.append({"role": "system", "content": memory_context})

    if rag_context:
        messages.append({"role": "system", "content": f"The following context from Slack history may be relevant to the user's question:\n\n{rag_context}"})

    # History slice last 10
    for msg in history[-10:]:
        messages.append({
            "role": msg["role"],
            "content": msg["content"]
        })

    # Call LLM
    tools = get_all_tools()
    model_name = config.ai.default_model if "gpt" in config.ai.default_model else "gpt-4o"
    logger.info(f"Calling LLM with {len(tools)} tools using model {model_name}")

    loop = asyncio.get_running_loop()
    response = await loop.run_in_executor(
        None,
        lambda: openai_client.chat.completions.create(
            model=model_name,
            messages=messages,
            tools=tools,
            tool_choice="auto",
            max_tokens=4096
        )
    )

    assistant_message = response.choices[0].message
    
    while assistant_message.tool_calls:
        # Append assistant response containing tool calls
        # We need to construct a serializable representation or use the API response object
        messages.append(assistant_message)

        for tool_call in assistant_message.tool_calls:
            args = json.loads(tool_call.function.arguments)
            result = await execute_tool(tool_call.function.name, args, context)

            messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })

        # Re-call LLM
        response = await loop.run_in_executor(
            None,
            lambda: openai_client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=tools,
                tool_choice="auto",
                max_tokens=4096
            )
        )
        assistant_message = response.choices[0].message

    content = assistant_message.content or "I encountered an error processing your request."

    # Save response to history
    add_message(context["sessionId"], "assistant", content)

    # 5. Store memories asynchronously in background
    if config.memory.enabled and is_memory_enabled():
        async def run_add_memory():
            try:
                add_memory([
                    {"role": "user", "content": user_message},
                    {"role": "assistant", "content": content}
                ], context["userId"])
            except Exception as e:
                logger.error(f"Failed to store memory: {e}")
                
        asyncio.create_task(run_add_memory())

    should_thread = context.get("threadTs") is not None or len(content) > 500

    return {
        "content": content,
        "shouldThread": should_thread,
        "ragUsed": rag_used,
        "sourcesCount": sources_count,
        "memoryUsed": memory_used,
        "memoriesCount": memories_count
    }

async def summarize_thread(messages: List[Dict[str, Any]], context: Dict[str, Any]) -> str:
    if not messages:
        return "No messages to summarize."

    conversation_text = "\n\n".join([f"[{msg['role']}]: {msg['content']}" for msg in messages])
    
    summary_prompt = f"""Please provide a concise summary of this Slack thread conversation. Focus on:
1. Key topics discussed
2. Important decisions made
3. Action items or next steps
4. Any unresolved questions

Conversation:
{conversation_text}

Summary:"""

    model_name = config.ai.default_model if "gpt" in config.ai.default_model else "gpt-4o"
    loop = asyncio.get_running_loop()
    response = await loop.run_in_executor(
        None,
        lambda: openai_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "You are a helpful assistant that summarizes conversations."},
                {"role": "user", "content": summary_prompt}
            ],
            max_tokens=1000
        )
    )

    return response.choices[0].message.content or "Failed to generate summary."
