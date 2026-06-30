import asyncio
import os
import time
import json
import sys
import re
from datetime import datetime
from typing import Dict, Any, List, Optional

_start_time = time.time()
from slack_bolt.async_app import AsyncApp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from slack_sdk import WebClient
from app.config import config
from app.utils.logger import create_module_logger
from app.memory.database import (
    get_or_create_session,
    is_user_approved,
    generate_pairing_code,
    approve_pairing,
    clear_session_history
)
from app.agents.agent import process_message, summarize_thread
from app.tools.scheduler import task_scheduler

logger = create_module_logger("slack")

# Initialize Bolt Async App
app = AsyncApp(
    token=config.slack.bot_token,
    signing_secret=config.slack.signing_secret
)

# WebClient for standalone requests
web_client = WebClient(token=config.slack.bot_token)

bot_user_id: Optional[str] = None
_socket_handler: Optional[AsyncSocketModeHandler] = None

async def get_bot_user_id() -> str:
    global bot_user_id
    if bot_user_id:
        return bot_user_id

    loop = asyncio.get_running_loop()
    auth_result = await loop.run_in_executor(
        None,
        lambda: web_client.auth_test()
    )
    bot_user_id = auth_result["user_id"]
    return bot_user_id

async def add_reaction_helper(channel: str, timestamp: str, emoji: str):
    if not config.features.reactions:
        return
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: web_client.reactions_add(channel=channel, timestamp=timestamp, name=emoji)
        )
    except Exception as e:
        logger.debug(f"Failed to add reaction {emoji}: {e}")

async def remove_reaction_helper(channel: str, timestamp: str, emoji: str):
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: web_client.reactions_remove(channel=channel, timestamp=timestamp, name=emoji)
        )
    except Exception as e:
        logger.debug(f"Failed to remove reaction {emoji}: {e}")

# ============================================
# Bolt Event Handlers
# ============================================

@app.event("message")
async def handle_message(event, say, client):
    subtype = event.get("subtype")
    if subtype is not None:
        return

    text = event.get("text")
    user = event.get("user")
    channel = event.get("channel")
    ts = event.get("ts")
    thread_ts = event.get("thread_ts")

    if not text or not user:
        return

    current_bot_id = await get_bot_user_id()
    if user == current_bot_id:
        return

    logger.info(f"Message received from {user} in {channel}")
    is_dm = channel.startswith("D")

    # DM Security pairing
    if is_dm and config.security.dm_policy != "open":
        if not is_user_approved(user):
            code = generate_pairing_code(user)
            await say(
                text=f"👋 Hi! Before we chat, you need to be approved.\n\nYour pairing code is: `{code}`\n\nAsk an admin to approve you with: `/approve {code}`\n\nThis code expires in 1 hour.",
                thread_ts=ts
            )
            return

    # Channel mention filters
    if not is_dm:
        is_allowed = "*" in config.security.allowed_channels or channel in config.security.allowed_channels
        if not is_allowed:
            logger.debug(f"Channel {channel} not in allowlist, skipping")
            return

        if f"<@{current_bot_id}>" not in text:
            return

    # Clean mention
    clean_text = text if is_dm else text.replace(f"<@{current_bot_id}>", "").strip()

    # Commands matching
    if clean_text.lower() in ("help", "/help"):
        await say(
            text=(
                f"🤖 *Slack AI Assistant - Help*\n\n"
                f"*Commands:*\n"
                f"• `help` - Show this help message\n"
                f"• `summarize` or `tldr` - Summarize the current thread\n"
                f"• `remind me [task] at [time]` - Schedule a reminder\n"
                f"• `my tasks` - List your scheduled tasks\n"
                f"• `cancel task [id]` - Cancel a scheduled task\n"
                f"• `/reset` - Clear conversation history\n\n"
                f"*Features:*\n"
                f"• I remember our conversation context\n"
                f"• I can help with questions, analysis, and tasks\n"
                f"• Mention me in channels: <@{current_bot_id}>\n\n"
                f"*Tips:*\n"
                f"• Start a thread for focused conversations\n"
                f"• Use `summarize` within long threads to catch up"
            ),
            thread_ts=thread_ts or ts
        )
        return

    # Thread Summary command
    if config.features.thread_summary and (clean_text.lower() == "tldr" or "summarize" in clean_text.lower()):
        if thread_ts:
            await add_reaction_helper(channel, ts, "hourglass_flowing_sand")
            try:
                loop = asyncio.get_running_loop()
                replies_res = await loop.run_in_executor(
                    None,
                    lambda: client.conversations_replies(channel=channel, ts=thread_ts, limit=100)
                )
                raw_messages = replies_res.get("messages", [])
                thread_messages = []
                for msg in raw_messages:
                    if msg.get("user") != current_bot_id and msg.get("text"):
                        thread_messages.append({
                            "id": 0,
                            "sessionId": "",
                            "role": "user",
                            "content": msg["text"],
                            "slackTs": msg.get("ts"),
                            "threadTs": thread_ts,
                            "createdAt": int(float(msg.get("ts", 0))),
                            "metadata": None
                        })
                
                context = {
                    "sessionId": f"summary:{channel}:{thread_ts}",
                    "userId": user,
                    "channelId": channel,
                    "threadTs": thread_ts
                }
                summary = await summarize_thread(thread_messages, context)
                
                await remove_reaction_helper(channel, ts, "hourglass_flowing_sand")
                await add_reaction_helper(channel, ts, "white_check_mark")
                
                await say(text=f"📝 *Thread Summary*\n\n{summary}", thread_ts=thread_ts)
            except Exception as e:
                logger.error(f"Failed to summarize thread: {e}")
                await remove_reaction_helper(channel, ts, "hourglass_flowing_sand")
                await add_reaction_helper(channel, ts, "x")
                await say(text="Sorry, I couldn't summarize this thread. Please try again.", thread_ts=thread_ts)
            return
        else:
            await say(text="Please use 'summarize' within a thread to get a summary.", thread_ts=ts)
            return

    # Task listing
    if clean_text.lower() == "my tasks":
        tasks = task_scheduler.get_user_tasks(user)
        if not tasks:
            await say(text="You don't have any scheduled tasks.", thread_ts=thread_ts or ts)
        else:
            lines = []
            for t in tasks:
                time_str = f" ({datetime.fromtimestamp(t['scheduledTime']).strftime('%Y-%m-%d %H:%M:%S')})" if t.get("scheduledTime") else ""
                lines.append(f"• [{t['id']}] {t['taskDescription']} - {t['status']}{time_str}")
            await say(text="📋 *Your Tasks:*\n" + "\n".join(lines), thread_ts=thread_ts or ts)
        return

    # Cancel task
    cancel_match = re.match(r"cancel task (\d+)", clean_text, re.IGNORECASE)
    if cancel_match:
        task_id = int(cancel_match.group(1))
        success = task_scheduler.cancel_task(task_id, user)
        if success:
            await say(text=f"✅ Task {task_id} has been cancelled.", thread_ts=thread_ts or ts)
        else:
            await say(text=f"❌ Could not cancel task {task_id}. It may not exist or belong to you.", thread_ts=thread_ts or ts)
        return

    # Clear history /reset
    if clean_text.lower() == "/reset":
        session = get_or_create_session(user, channel, thread_ts or ts)
        clear_session_history(session["id"])
        await say(text="🔄 Conversation history has been cleared. Starting fresh!", thread_ts=thread_ts or ts)
        return

    # Regular message processing
    await add_reaction_helper(channel, ts, "eyes")
    try:
        session = get_or_create_session(user, channel, thread_ts or ts)
        
        loop = asyncio.get_running_loop()
        user_info_res = await loop.run_in_executor(None, lambda: client.users_info(user=user))
        user_name = user_info_res.get("user", {}).get("real_name") or user_info_res.get("user", {}).get("name") or "unknown"
        
        channel_name = "DM"
        if not is_dm:
            channel_info_res = await loop.run_in_executor(None, lambda: client.conversations_info(channel=channel))
            channel_name = channel_info_res.get("channel", {}).get("name") or "unknown"
            
        context = {
            "sessionId": session["id"],
            "userId": user,
            "channelId": channel,
            "threadTs": thread_ts or ts,
            "userName": user_name,
            "channelName": channel_name
        }

        response = await process_message(clean_text, context)
        await remove_reaction_helper(channel, ts, "eyes")
        
        await say(
            text=response["content"],
            thread_ts=thread_ts or ts if response["shouldThread"] else None
        )
    except Exception as e:
        logger.error(f"Failed to process message: {e}", exc_info=True)
        await remove_reaction_helper(channel, ts, "eyes")
        await add_reaction_helper(channel, ts, "warning")
        await say(text="I'm sorry, I encountered an error processing your message. Please try again.", thread_ts=thread_ts or ts)

# App mention event handler
@app.event("app_mention")
async def handle_app_mention(event, say, client):
    text = event.get("text")
    user = event.get("user")
    channel = event.get("channel")
    ts = event.get("ts")
    thread_ts = event.get("thread_ts")

    logger.info(f"App mentioned by {user} in {channel}")
    current_bot_id = await get_bot_user_id()
    clean_text = text.replace(f"<@{current_bot_id}>", "").strip()

    await add_reaction_helper(channel, ts, "eyes")
    try:
        session = get_or_create_session(user, channel, thread_ts or ts)
        context = {
            "sessionId": session["id"],
            "userId": user,
            "channelId": channel,
            "threadTs": thread_ts or ts
        }
        
        response = await process_message(clean_text, context)
        await remove_reaction_helper(channel, ts, "eyes")
        
        await say(
            text=response["content"],
            thread_ts=thread_ts or ts
        )
    except Exception as e:
        logger.error(f"Failed to process app mention: {e}")
        await remove_reaction_helper(channel, ts, "eyes")
        await say(text="I'm sorry, I encountered an error. Please try again.", thread_ts=thread_ts or ts)

# Slash command approve
@app.command("/approve")
async def handle_approve_command(ack, command, respond):
    await ack()
    code = command.get("text", "").strip().upper()
    if not code:
        await respond("Please provide a pairing code: `/approve CODE`")
        return
        
    success = approve_pairing(code, command["user_id"])
    if success:
        await respond(f"✅ Pairing code {code} approved! The user can now chat with me.")
    else:
        await respond(f"❌ Invalid or expired pairing code: {code}")

# Slash command status
@app.command("/assistant-status")
async def handle_status_command(ack, command, respond):
    await ack()
    mem = "unknown"
    try:
        import resource
        mem = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform != 'darwin':
            mem *= 1024
    except Exception:
        pass
        
    status = {
        "uptime": int(time.time() - _start_time),
        "memoryUsage": mem,
        "features": {
            "threadSummary": config.features.thread_summary,
            "taskScheduler": config.features.task_scheduler,
            "reactions": config.features.reactions,
            "typingIndicator": config.features.typing_indicator
        }
    }
    await respond(
        text=f"🤖 *Assistant Status*\n```json\n{json.dumps(status, indent=2)}\n```",
        response_type="ephemeral"
    )

@app.event("reaction_added")
async def handle_reaction_added(event):
    logger.debug(f"Reaction added: user={event['user']}, reaction={event['reaction']}")

# ============================================
# Startup
# ============================================

async def start_slack_app() -> None:
    global _socket_handler
    try:
        # Socket mode handler
        _socket_handler = AsyncSocketModeHandler(app, config.slack.app_token)
        
        # Start background SocketMode handler
        await _socket_handler.connect_async()
        
        bot_id = await get_bot_user_id()
        logger.info(f"Slack app started! Bot user ID: {bot_id}")
        
        task_scheduler.start()
        logger.info("Task scheduler started")
    except Exception as e:
        logger.error(f"Failed to start Slack app: {e}")
        raise e

async def stop_slack_app() -> None:
    global _socket_handler
    task_scheduler.stop()
    if _socket_handler:
        await _socket_handler.close_async()
        _socket_handler = None
    logger.info("Slack app stopped")
