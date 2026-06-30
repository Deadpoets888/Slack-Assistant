import asyncio
import json
import os
import sys
from typing import Dict, List, Any, Optional
from app.mcp.config import MCPServerConfig, load_mcp_config
from app.utils.logger import create_module_logger

logger = create_module_logger("mcp-client")

class MCPServerInstance:
    def __init__(self, name: str, config: MCPServerConfig):
        self.name = name
        self.config = config
        self.process: Optional[asyncio.subprocess.Process] = None
        self.tools: List[dict] = []
        self.request_id = 0
        self.pending_requests: Dict[int, asyncio.Future] = {}
        self.read_task: Optional[asyncio.Task] = None
        self.err_task: Optional[asyncio.Task] = None

    async def connect(self):
        logger.info(f"Connecting to MCP server: {self.name}")
        env = os.environ.copy()
        env.update(self.config.env)

        is_windows = sys.platform == "win32"
        
        if is_windows:
            cmd_line = f'{self.config.command} {" ".join(self.config.args)}'
            self.process = await asyncio.create_subprocess_shell(
                cmd_line,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
        else:
            self.process = await asyncio.create_subprocess_exec(
                self.config.command,
                *self.config.args,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
        
        self.read_task = asyncio.create_task(self._read_loop())
        self.err_task = asyncio.create_task(self._err_loop())

        # Wait for process to settle
        await asyncio.sleep(0.5)

        try:
            init_res = await self.send_request("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {
                    "name": "slack-ai-assistant",
                    "version": "2.0.0"
                }
            })
            
            await self.send_notification("notifications/initialized", {})

            tools_res = await self.send_request("tools/list", {})
            self.tools = tools_res.get("tools", []) if isinstance(tools_res, dict) else []
            
            logger.info(f"MCP server {self.name} connected with {len(self.tools)} tools")
            for tool in self.tools:
                logger.debug(f"  - {tool['name']}: {tool.get('description', '')[:50]}...")
        except Exception as e:
            logger.error(f"Failed to initialize MCP server {self.name}: {e}")
            await self.disconnect()
            raise e

    async def _read_loop(self):
        try:
            while self.process and self.process.stdout:
                line_bytes = await self.process.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8").strip()
                if not line:
                    continue
                
                try:
                    message = json.loads(line)
                    msg_id = message.get("id")
                    if msg_id is not None:
                        future = self.pending_requests.pop(msg_id, None)
                        if future and not future.done():
                            if "error" in message:
                                future.set_exception(RuntimeError(message["error"].get("message", "Unknown error")))
                            else:
                                future.set_result(message.get("result"))
                except json.JSONDecodeError:
                    logger.debug(f"[{self.name}] Non-JSON output: {line}")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"[{self.name}] Error in read loop: {e}")

    async def _err_loop(self):
        try:
            while self.process and self.process.stderr:
                line_bytes = await self.process.stderr.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8").strip()
                if line:
                    logger.debug(f"[{self.name}] {line}")
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.error(f"[{self.name}] Error in stderr loop: {e}")

    async def send_request(self, method: str, params: dict) -> Any:
        self.request_id += 1
        msg_id = self.request_id
        
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self.pending_requests[msg_id] = future
        
        request = {
            "jsonrpc": "2.0",
            "id": msg_id,
            "method": method,
            "params": params
        }
        
        message = json.dumps(request) + "\n"
        self.process.stdin.write(message.encode("utf-8"))
        await self.process.stdin.drain()
        
        try:
            return await asyncio.wait_for(future, timeout=30.0)
        except asyncio.TimeoutError:
            self.pending_requests.pop(msg_id, None)
            raise TimeoutError(f"Request timeout: {method}")

    async def send_notification(self, method: str, params: dict) -> None:
        notification = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params
        }
        message = json.dumps(notification) + "\n"
        self.process.stdin.write(message.encode("utf-8"))
        await self.process.stdin.drain()

    async def disconnect(self):
        logger.info(f"Shutting down MCP server: {self.name}")
        
        if self.read_task:
            self.read_task.cancel()
            self.read_task = None
            
        if self.err_task:
            self.err_task.cancel()
            self.err_task = None

        if self.process:
            try:
                self.process.kill()
                await self.process.wait()
            except Exception:
                pass
            self.process = None

        for future in list(self.pending_requests.values()):
            if not future.done():
                future.cancel()
        self.pending_requests.clear()

# Global server mapping
servers: Dict[str, MCPServerInstance] = {}

async def initialize_mcp() -> None:
    logger.info("Initializing MCP servers...")
    mcp_config = load_mcp_config()
    
    if not mcp_config.servers:
        logger.warning("No MCP servers configured")
        return

    for server_config in mcp_config.servers:
        try:
            instance = MCPServerInstance(server_config.name, server_config)
            await instance.connect()
            servers[server_config.name] = instance
        except Exception as e:
            logger.error(f"Failed to connect to MCP server {server_config.name}: {e}")
            
    logger.info(f"MCP initialized: {len(servers)}/{len(mcp_config.servers)} servers connected")

async def shutdown_mcp() -> None:
    logger.info("Shutting down MCP servers...")
    for name, instance in list(servers.items()):
        try:
            await instance.disconnect()
            logger.debug(f"Stopped MCP server: {name}")
        except Exception as e:
            logger.error(f"Error stopping MCP server {name}: {e}")
    servers.clear()
    logger.info("MCP servers shutdown complete")

def get_all_mcp_tools() -> List[dict]:
    all_tools = []
    for server_name, server in servers.items():
        for tool in server.tools:
            tool_copy = tool.copy()
            tool_copy["serverName"] = server_name
            tool_copy["name"] = f"{server_name}_{tool['name']}"
            all_tools.append(tool_copy)
    return all_tools

async def execute_mcp_tool(server_name: str, tool_name: str, args: dict) -> Any:
    server = servers.get(server_name)
    if not server:
        raise ValueError(f"MCP server not connected: {server_name}")
        
    logger.info(f"Executing MCP tool: {server_name}/{tool_name}")
    logger.debug(f"Arguments: {args}")
    
    try:
        result = await server.send_request("tools/call", {
            "name": tool_name,
            "arguments": args
        })
        logger.debug(f"Tool result: {result}")
        return result
    except Exception as e:
        logger.error(f"MCP tool execution failed: {e}")
        raise e

def parse_tool_name(prefixed_name: str) -> Optional[dict]:
    for server_name in servers.keys():
        if prefixed_name.startswith(f"{server_name}_"):
            return {
                "serverName": server_name,
                "toolName": prefixed_name[len(server_name) + 1:]
            }
    return None

def is_mcp_enabled() -> bool:
    return len(servers) > 0

def get_connected_servers() -> List[str]:
    return list(servers.keys())
