import asyncio
import time
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Any, Optional
from slack_sdk import WebClient
from croniter import croniter
from app.config import config
from app.utils.logger import create_module_logger
from app.memory.database import (
    create_scheduled_task,
    get_pending_tasks,
    update_task_status,
    get_user_tasks as db_get_user_tasks,
    cancel_task as db_cancel_task
)

logger = create_module_logger("scheduler")
web_client = WebClient(token=config.slack.bot_token)

class TaskScheduler:
    def __init__(self):
        self._is_running = False
        self._loop_task: Optional[asyncio.Task] = None
        self._cron_tasks: List[dict] = []

    def start(self) -> None:
        if self._is_running:
            logger.warning("Scheduler already running")
            return
            
        self._is_running = True
        logger.info("Starting task scheduler")

        self._load_cron_tasks()

        async def scheduler_loop():
            # Align with next minute boundary
            now = datetime.now()
            sleep_secs = 60 - now.second - (now.microsecond / 1000000.0)
            await asyncio.sleep(sleep_secs)
            
            while self._is_running:
                try:
                    await self._process_tasks()
                except Exception as e:
                    logger.error(f"Error processing scheduled tasks: {e}")
                await asyncio.sleep(60.0)
                
        self._loop_task = asyncio.create_task(scheduler_loop())

    def stop(self) -> None:
        self._is_running = False
        if self._loop_task:
            self._loop_task.cancel()
            self._loop_task = None
        logger.info("Task scheduler stopped")

    def _load_cron_tasks(self) -> None:
        from app.memory.database import get_connection, _db_lock
        conn = get_connection()
        with _db_lock:
            cursor = conn.execute(
                "SELECT * FROM scheduled_tasks WHERE status = 'pending' AND cron_expression IS NOT NULL"
            )
            rows = cursor.fetchall()
        
        self._cron_tasks = []
        for row in rows:
            self._cron_tasks.append({
                "id": row["id"],
                "userId": row["user_id"],
                "channelId": row["channel_id"],
                "threadTs": row["thread_ts"],
                "taskDescription": row["task_description"],
                "cronExpression": row["cron_expression"],
                "scheduledTime": row["scheduled_time"],
                "status": row["status"]
            })
        logger.debug(f"Loaded {len(self._cron_tasks)} recurring cron tasks")

    async def schedule_task(
        self,
        user_id: str,
        channel_id: str,
        description: str,
        scheduled_time: Optional[datetime] = None,
        cron_expression: Optional[str] = None,
        thread_ts: Optional[str] = None
    ) -> dict:
        logger.info(f"Scheduling task for user {user_id}: {description}")
        
        timestamp = int(scheduled_time.timestamp()) if scheduled_time else None
        
        task = create_scheduled_task(
            user_id=user_id,
            channel_id=channel_id,
            task_description=description,
            scheduled_time=timestamp,
            cron_expression=cron_expression,
            thread_ts=thread_ts
        )
        
        if cron_expression:
            self._cron_tasks.append(task)
            
        return task

    async def _process_tasks(self) -> None:
        one_time_tasks = get_pending_tasks()
        for task in one_time_tasks:
            if task.get("cronExpression"):
                continue
            await self._execute_task(task)

        self._load_cron_tasks()
        now_dt = datetime.now()
        
        for task in self._cron_tasks:
            cron_expr = task["cronExpression"]
            try:
                if croniter.match(cron_expr, now_dt):
                    await self._execute_task(task)
            except Exception as e:
                logger.error(f"Failed to match cron expression '{cron_expr}' for task {task['id']}: {e}")

    async def _execute_task(self, task: dict) -> None:
        logger.info(f"Executing task {task['id']}: {task['taskDescription']}")
        try:
            update_task_status(task["id"], "running")
            
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                None,
                lambda: web_client.chat_postMessage(
                    channel=task["channelId"],
                    text=f"⏰ *Reminder*: {task['taskDescription']}",
                    thread_ts=task.get("threadTs")
                )
            )
            
            if not task.get("cronExpression"):
                update_task_status(task["id"], "completed")
                logger.info(f"One-time task {task['id']} executed and completed")
            else:
                update_task_status(task["id"], "pending")
                logger.info(f"Recurring task {task['id']} executed and reset to pending")
                
        except Exception as e:
            logger.error(f"Failed to execute task {task['id']}: {e}")
            update_task_status(task["id"], "failed")

    def get_user_tasks(self, user_id: str) -> List[dict]:
        return db_get_user_tasks(user_id)

    def cancel_task(self, task_id: int, user_id: str) -> bool:
        self._cron_tasks = [t for t in self._cron_tasks if t["id"] != task_id]
        return db_cancel_task(task_id, user_id)

task_scheduler = TaskScheduler()

def parse_relative_time(expression: str) -> Optional[datetime]:
    now = datetime.now()
    expr = expression.lower().strip()

    relative_match = re.match(r"in\s+(\d+)\s+(minute|hour|day|week)s?", expr)
    if relative_match:
        amount = int(relative_match.group(1))
        unit = relative_match.group(2)
        if unit == "minute":
            return now + timedelta(minutes=amount)
        elif unit == "hour":
            return now + timedelta(hours=amount)
        elif unit == "day":
            return now + timedelta(days=amount)
        elif unit == "week":
            return now + timedelta(weeks=amount)

    tomorrow_match = re.match(r"tomorrow\s+at\s+(\d{1,2}):?(\d{2})?\s*(am|pm)?", expr)
    if tomorrow_match:
        hours = int(tomorrow_match.group(1))
        minutes = int(tomorrow_match.group(2) or 0)
        period = tomorrow_match.group(3)
        
        if period == "pm" and hours < 12:
            hours += 12
        if period == "am" and hours == 12:
            hours = 0
            
        tomorrow = now + timedelta(days=1)
        return tomorrow.replace(hour=hours, minute=minutes, second=0, microsecond=0)

    at_time_match = re.match(r"at\s+(\d{1,2}):?(\d{2})?\s*(am|pm)?", expr)
    if at_time_match:
        hours = int(at_time_match.group(1))
        minutes = int(at_time_match.group(2) or 0)
        period = at_time_match.group(3)
        
        if period == "pm" and hours < 12:
            hours += 12
        if period == "am" and hours == 12:
            hours = 0
            
        target = now.replace(hour=hours, minute=minutes, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target

    return None

def to_cron_expression(expression: str) -> Optional[str]:
    expr = expression.lower().strip()
    
    patterns = {
        "every minute": "* * * * *",
        "every hour": "0 * * * *",
        "every day": "0 9 * * *",
        "every morning": "0 9 * * *",
        "every evening": "0 18 * * *",
        "every monday": "0 9 * * 1",
        "every tuesday": "0 9 * * 2",
        "every wednesday": "0 9 * * 3",
        "every thursday": "0 9 * * 4",
        "every friday": "0 9 * * 5",
        "every saturday": "0 9 * * 6",
        "every sunday": "0 9 * * 0",
        "every weekday": "0 9 * * 1-5",
        "every weekend": "0 9 * * 0,6",
        "every week": "0 9 * * 1",
    }
    
    for pattern, cron in patterns.items():
        if pattern in expr:
            return cron
            
    return None
