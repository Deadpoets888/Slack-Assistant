import os
import json
from typing import Dict, List, Optional
from app.utils.logger import create_module_logger

logger = create_module_logger("mcp-config")

class MCPServerConfig:
    def __init__(self, name: str, command: str, args: Optional[List[str]] = None, env: Optional[Dict[str, str]] = None):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = env or {}

class MCPConfig:
    def __init__(self, servers: List[MCPServerConfig]):
        self.servers = servers

def load_mcp_config() -> MCPConfig:
    config_path = os.path.join(os.getcwd(), "mcp-config.json")
    
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            servers = []
            for s in data.get("servers", []):
                server_env = s.get("env", {})
                for k, v in list(server_env.items()):
                    if isinstance(v, str) and v.startswith("$"):
                        env_var = v[1:]
                        server_env[k] = os.getenv(env_var, "")
                
                servers.append(MCPServerConfig(
                    name=s["name"],
                    command=s["command"],
                    args=s.get("args"),
                    env=server_env
                ))
            logger.info(f"Loaded MCP config from {config_path}")
            return MCPConfig(servers)
        except Exception as e:
            logger.error(f"Failed to load MCP config: {e}")

    logger.info("Building MCP config from environment variables")
    servers = []
    
    github_token = os.getenv("GITHUB_PERSONAL_ACCESS_TOKEN") or os.getenv("GITHUB_TOKEN")
    if github_token:
        servers.append(MCPServerConfig(
            name="github",
            command="npx",
            args=["-y", "@modelcontextprotocol/server-github"],
            env={
                "GITHUB_PERSONAL_ACCESS_TOKEN": github_token
            }
        ))
        logger.info("GitHub MCP server configured")
    else:
        logger.warning("GitHub MCP server not configured (missing GITHUB_PERSONAL_ACCESS_TOKEN)")

    notion_token = os.getenv("NOTION_API_TOKEN") or os.getenv("NOTION_TOKEN")
    if notion_token:
        servers.append(MCPServerConfig(
            name="notion",
            command="npx",
            args=["-y", "@notionhq/notion-mcp-server"],
            env={
                "OPENAPI_MCP_HEADERS": json.dumps({
                    "Authorization": f"Bearer {notion_token}",
                    "Notion-Version": "2022-06-28"
                })
            }
        ))
        logger.info("Notion MCP server configured")
    else:
        logger.warning("Notion MCP server not configured (missing NOTION_API_TOKEN)")

    return MCPConfig(servers)

def validate_mcp_config(mcp_config: MCPConfig) -> List[str]:
    errors = []
    for s in mcp_config.servers:
        if not s.name:
            errors.append("Server missing name")
        if not s.command:
            errors.append(f"Server {s.name}: missing command")
    return errors
