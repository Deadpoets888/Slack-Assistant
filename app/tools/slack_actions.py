import time
import asyncio
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from slack_sdk import WebClient
from app.config import config
from app.utils.logger import create_module_logger

logger = create_module_logger("slack-actions")

# Initialize clients
web_client = WebClient(token=config.slack.bot_token)
user_client = WebClient(token=config.slack.user_token) if config.slack.user_token else None

logger.info(f"Slack client initialized with token: {config.slack.bot_token[:10]}...")
if user_client:
    logger.info(f"User client initialized for reminders: {config.slack.user_token[:10]}...")
else:
    logger.warning("No SLACK_USER_TOKEN configured - reminders will use scheduled DMs instead")

# ============================================
# User Operations
# ============================================

async def get_user_info(user_id: str) -> Optional[Dict[str, Any]]:
    try:
        # Running synchronous Slack calls in executor is a good practice
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.users_info(user=user_id)
        )
        user = result.get("user")
        if not user:
            return None

        return {
            "id": user["id"],
            "name": user.get("name", "unknown"),
            "realName": user.get("real_name") or user.get("name") or "unknown",
            "email": user.get("profile", {}).get("email")
        }
    except Exception as e:
        logger.error(f"Failed to get user info for {user_id}: {e}")
        return None

async def find_user(query: str) -> Optional[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.users_list()
        )
        members = result.get("members", [])
        
        query_lower = query.lower().replace("@", "").strip()
        
        for u in members:
            # Match name, real_name, display_name, email
            profile = u.get("profile", {})
            name = u.get("name", "").lower()
            real_name = u.get("real_name", "").lower()
            display_name = profile.get("display_name", "").lower()
            email = profile.get("email", "").lower()
            
            if (name == query_lower or
                query_lower in real_name or
                display_name == query_lower or
                email == query_lower):
                return {
                    "id": u["id"],
                    "name": u.get("name", "unknown"),
                    "realName": u.get("real_name") or u.get("name") or "unknown",
                    "email": email or None
                }
        return None
    except Exception as e:
        logger.error(f"Failed to find user {query}: {e}")
        return None

async def list_users() -> List[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.users_list()
        )
        members = result.get("members", [])
        users = []
        for u in members:
            if not u.get("is_bot") and not u.get("deleted") and u["id"] != "USLACKBOT":
                users.append({
                    "id": u["id"],
                    "name": u.get("name", "unknown"),
                    "realName": u.get("real_name") or u.get("name") or "unknown",
                    "email": u.get("profile", {}).get("email")
                })
        return users
    except Exception as e:
        logger.error(f"Failed to list users: {e}")
        return []

# ============================================
# Channel Operations
# ============================================

async def list_channels() -> List[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.conversations_list(
                types="public_channel,private_channel",
                exclude_archived=True,
                limit=200
            )
        )
        raw_channels = result.get("channels", [])
        channels = []
        for c in raw_channels:
            channels.append({
                "id": c["id"],
                "name": c.get("name", "unknown"),
                "isPrivate": c.get("is_private", False),
                "isMember": c.get("is_member", False)
            })
        logger.info(f"Found {len(channels)} channels, {len([c for c in channels if c['isMember']])} where bot is member")
        return channels
    except Exception as e:
        logger.error(f"Failed to list channels: {e}")
        return []

async def find_channel(name_or_id: str) -> Optional[Dict[str, Any]]:
    channels = await list_channels()
    search_term = name_or_id.lower().replace("#", "").strip()
    
    logger.info(f"Searching for channel: \"{search_term}\" among {len(channels)} channels")
    
    # Try name first
    for c in channels:
        if c["name"].lower() == search_term:
            logger.info(f"Found channel: {c['name']} (ID: {c['id']}, isMember: {c['isMember']})")
            return c
            
    # Try ID
    for c in channels:
        if c["id"].lower() == search_term:
            logger.info(f"Found channel: {c['name']} (ID: {c['id']}, isMember: {c['isMember']})")
            return c
            
    logger.warning(f"Channel not found: \"{search_term}\". Available: {', '.join([c['name'] for c in channels])}")
    return None

# ============================================
# Message Sending
# ============================================

async def send_direct_message(user_id: str, message: str) -> Dict[str, Any]:
    try:
        logger.info(f"Opening DM channel with user: {user_id}")
        loop = asyncio.get_running_loop()
        
        dm_result = await loop.run_in_executor(
            None,
            lambda: web_client.conversations_open(users=user_id)
        )
        channel_id = dm_result.get("channel", {}).get("id")
        if not channel_id:
            logger.error(f"Could not open DM channel with {user_id}")
            return {"success": False, "error": "Could not open DM channel with this user"}
            
        logger.info(f"DM channel opened: {channel_id}, sending message...")
        
        msg_result = await loop.run_in_executor(
            None,
            lambda: web_client.chat_postMessage(channel=channel_id, text=message)
        )
        logger.info(f"DM sent successfully to {user_id}, ts: {msg_result.get('ts')}")
        return {"success": True, "ts": msg_result.get("ts")}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to send DM to {user_id}: {slack_error}")
        return {"success": False, "error": f"Failed to send DM: {slack_error}"}

async def send_channel_message(channel_id: str, message: str, thread_ts: Optional[str] = None) -> Dict[str, Any]:
    try:
        logger.info(f"Attempting to post message to channel: {channel_id}")
        loop = asyncio.get_running_loop()
        
        result = await loop.run_in_executor(
            None,
            lambda: web_client.chat_postMessage(
                channel=channel_id,
                text=message,
                thread_ts=thread_ts
            )
        )
        logger.info(f"Message sent successfully to {channel_id}, ts: {result.get('ts')}")
        return {"success": True, "ts": result.get("ts")}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to send message to {channel_id}: {slack_error}")
        return {"success": False, "error": f"Slack API error: {slack_error}"}

async def send_message(target: str, message: str) -> Dict[str, Any]:
    logger.info(f"send_message called with target: \"{target}\"")
    
    if target.startswith("#") or target.startswith("C"):
        channel_name = target.replace("#", "").strip()
        channel = await find_channel(channel_name)
        if not channel:
            return {"success": False, "error": f"Channel not found: {target}. Use \"list channels\" to see available channels."}
            
        if not channel["isMember"]:
            return {"success": False, "error": f"I'm not a member of #{channel['name']}. Please invite me with: /invite @AI Assistant"}
            
        return await send_channel_message(channel["id"], message)
        
    # Treat as user
    user = await find_user(target)
    if not user and target.startswith("U"):
        user = await get_user_info(target)
        
    if not user:
        return {"success": False, "error": f"User not found: {target}. Use \"list users\" to see available users."}
        
    return await send_direct_message(user["id"], message)

# ============================================
# Conversation History Retrieval
# ============================================

async def get_channel_history(channel_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    try:
        logger.info(f"Fetching conversation history for channel: {channel_id}, limit: {limit}")
        loop = asyncio.get_running_loop()
        
        result = await loop.run_in_executor(
            None,
            lambda: web_client.conversations_history(channel=channel_id, limit=limit)
        )
        
        messages = []
        for msg in result.get("messages", []):
            if not msg.get("text") or msg.get("subtype"):
                continue
                
            user_id = msg.get("user", "unknown")
            user_name = "unknown"
            if user_id != "unknown":
                user_info = await get_user_info(user_id)
                if user_info:
                    user_name = user_info.get("realName") or user_info.get("name") or "unknown"
                    
            reactions = []
            for r in msg.get("reactions", []):
                reactions.append({"name": r["name"], "count": r["count"]})
                
            messages.append({
                "ts": msg["ts"],
                "user": user_id,
                "userName": user_name,
                "text": msg["text"],
                "threadTs": msg.get("thread_ts"),
                "timestamp": datetime.fromtimestamp(float(msg["ts"]), tz=timezone.utc),
                "reactions": reactions
            })
            
        messages.reverse()  # Oldest first
        return messages
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to get history for {channel_id}: {slack_error}")
        raise RuntimeError(slack_error) from e

async def get_dm_history(user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        dm_result = await loop.run_in_executor(
            None,
            lambda: web_client.conversations_open(users=user_id)
        )
        channel_id = dm_result.get("channel", {}).get("id")
        if not channel_id:
            return []
        return await get_channel_history(channel_id, limit)
    except Exception as e:
        logger.error(f"Failed to get DM history with {user_id}: {e}")
        return []

async def get_conversation_with(user_name: str, limit: int = 50) -> Dict[str, Any]:
    user = await find_user(user_name)
    if not user:
        return {"user": None, "messages": []}
    messages = await get_dm_history(user["id"], limit)
    return {"user": user, "messages": messages}

async def get_thread_replies(channel_id: str, thread_ts: str, limit: int = 100) -> List[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.conversations_replies(channel=channel_id, ts=thread_ts, limit=limit)
        )
        
        messages = []
        for msg in result.get("messages", []):
            if not msg.get("text"):
                continue
                
            user_id = msg.get("user", "unknown")
            user_name = "unknown"
            if user_id != "unknown":
                user_info = await get_user_info(user_id)
                if user_info:
                    user_name = user_info.get("realName") or user_info.get("name") or "unknown"
                    
            messages.append({
                "ts": msg["ts"],
                "user": user_id,
                "userName": user_name,
                "text": msg["text"],
                "threadTs": msg.get("thread_ts"),
                "timestamp": datetime.fromtimestamp(float(msg["ts"]), tz=timezone.utc)
            })
        return messages
    except Exception as e:
        logger.error(f"Failed to get thread replies: {e}")
        return []

# ============================================
# Search
# ============================================

async def search_messages(query: str, channel_id: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    try:
        query_lower = query.lower()
        
        if channel_id:
            history = await get_channel_history(channel_id, 200)
            return [m for m in history if query_lower in m["text"].lower()][:limit]
            
        channels = await list_channels()
        member_channels = [c for c in channels if c["isMember"]]
        
        results = []
        for channel in member_channels[:10]:
            history = await get_channel_history(channel["id"], 100)
            matches = [m for m in history if query_lower in m["text"].lower()]
            results.extend(matches)
            if len(results) >= limit:
                break
                
        return results[:limit]
    except Exception as e:
        logger.error(f"Failed to search messages for query {query}: {e}")
        return []

# ============================================
# Message Formatting Helpers
# ============================================

def format_messages_for_context(messages: List[Dict[str, Any]]) -> str:
    lines = []
    for msg in messages:
        time_str = msg["timestamp"].strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"[{time_str}] {msg['userName']}: {msg['text']}")
    return "\n".join(lines)

async def get_message_permalink(channel_id: str, message_ts: str) -> Optional[str]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.chat_getPermalink(channel=channel_id, message_ts=message_ts)
        )
        return result.get("permalink")
    except Exception as e:
        logger.error(f"Failed to get permalink: {e}")
        return None

# ============================================
# Scheduled Messages
# ============================================

async def schedule_message(target: str, message: str, send_at: datetime) -> Dict[str, Any]:
    try:
        post_at = int(send_at.timestamp())
        now = int(time.time())
        
        logger.info(f"schedule_message called:")
        logger.info(f"  Target: {target}")
        logger.info(f"  Message: {message}")
        logger.info(f"  Send at: {send_at.isoformat()} (Unix: {post_at})")
        logger.info(f"  Now: {datetime.now().isoformat()} (Unix: {now})")
        logger.info(f"  Difference: {post_at - now} seconds")
        
        if post_at <= now + 60:
            logger.error(f"Time too soon: post_at={post_at}, now+60={now+60}")
            return {"success": False, "error": f"Scheduled time must be at least 1 minute in the future. You specified {send_at.isoformat()} but current time is {datetime.now().isoformat()}"}
            
        clean_target = target.replace("#", "").strip()
        
        if clean_target.startswith("C") and len(clean_target) > 8:
            channel_id = clean_target
        elif target.startswith("@") or target.startswith("U"):
            user_target = target.replace("@", "")
            user = await find_user(user_target)
            if not user:
                return {"success": False, "error": f"User not found: {target}"}
            loop = asyncio.get_running_loop()
            dm_result = await loop.run_in_executor(
                None,
                lambda: web_client.conversations_open(users=user["id"])
            )
            channel_id = dm_result.get("channel", {}).get("id")
            if not channel_id:
                return {"success": False, "error": "Could not open DM channel"}
        else:
            channel = await find_channel(clean_target)
            if not channel:
                return {"success": False, "error": f"Channel not found: {target}"}
            if not channel["isMember"]:
                return {"success": False, "error": f"I'm not a member of #{channel['name']}. Please invite me first."}
            channel_id = channel["id"]

        logger.info(f"Calling Slack chat.scheduleMessage API with channel: {channel_id}")
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.chat_scheduleMessage(
                channel=channel_id,
                text=message,
                post_at=post_at
            )
        )
        logger.info(f"Message scheduled successfully, ID: {result.get('scheduled_message_id')}")
        return {"success": True, "scheduledMessageId": result.get("scheduled_message_id")}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to schedule message: {slack_error}")
        return {"success": False, "error": slack_error}

async def list_scheduled_messages(channel_id: Optional[str] = None) -> List[Dict[str, Any]]:
    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: web_client.chat_scheduledMessages_list(channel=channel_id)
        )
        
        messages = []
        for msg in result.get("scheduled_messages", []):
            messages.append({
                "id": msg["id"],
                "channelId": msg["channel_id"],
                "text": msg["text"],
                "postAt": datetime.fromtimestamp(msg["post_at"], tz=timezone.utc)
            })
        return messages
    except Exception as e:
        logger.error(f"Failed to list scheduled messages: {e}")
        return []

async def delete_scheduled_message(channel_id: str, scheduled_message_id: str) -> Dict[str, Any]:
    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: web_client.chat_deleteScheduledMessage(
                channel=channel_id,
                scheduled_message_id=scheduled_message_id
            )
        )
        return {"success": True}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to delete scheduled message: {slack_error}")
        return {"success": False, "error": slack_error}

# ============================================
# Reminders
# ============================================

async def set_reminder(user_id: str, text: str, time_param: Any) -> Dict[str, Any]:
    if not user_client:
        logger.warn("No user token available for reminders API")
        return {"success": False, "error": "NO_USER_TOKEN", "fallbackUsed": False}

    try:
        val = time_param
        if isinstance(time_param, datetime):
            val = int(time_param.timestamp())
            
        logger.info(f"Setting reminder for user {user_id}: \"{text}\" at {time_param}")
        loop = asyncio.get_running_loop()
        
        result = await loop.run_in_executor(
            None,
            lambda: user_client.reminders_add(
                user=user_id,
                text=text,
                time=val
            )
        )
        logger.info(f"Reminder set successfully, ID: {result.get('reminder', {}).get('id')}")
        return {"success": True, "reminderId": result.get("reminder", {}).get("id")}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to set reminder: {slack_error}")
        return {"success": False, "error": slack_error}

async def list_reminders() -> List[Dict[str, Any]]:
    if not user_client:
        logger.warn("No user token available for reminders API")
        return []

    try:
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: user_client.reminders_list()
        )
        
        reminders = []
        for r in result.get("reminders", []):
            reminders.append({
                "id": r["id"],
                "text": r["text"],
                "time": datetime.fromtimestamp(r["time"], tz=timezone.utc),
                "complete": r.get("complete_ts", 0) > 0
            })
        return reminders
    except Exception as e:
        logger.error(f"Failed to list reminders: {e}")
        return []

async def delete_reminder(reminder_id: str) -> Dict[str, Any]:
    if not user_client:
        return {"success": False, "error": "No user token configured for reminders"}

    try:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            None,
            lambda: user_client.reminders_delete(reminder=reminder_id)
        )
        return {"success": True}
    except Exception as e:
        slack_error = getattr(e, "response", {}).get("error", str(e))
        logger.error(f"Failed to delete reminder: {slack_error}")
        return {"success": False, "error": slack_error}
