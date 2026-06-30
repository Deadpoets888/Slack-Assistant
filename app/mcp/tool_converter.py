import json
from typing import List, Dict, Any, Optional

def format_description(description: Optional[str], server_name: str) -> str:
    server_label = server_name.capitalize()
    base_desc = description or "No description available"
    return f"[{server_label}] {base_desc}"

def mcp_tool_to_openai(tool: Dict[str, Any]) -> Dict[str, Any]:
    server_name = tool.get("serverName", "")
    parameters = tool.get("inputSchema") or {
        "type": "object",
        "properties": {}
    }
    
    return {
        "type": "function",
        "function": {
            "name": tool["name"],  # Already prefixed with server name
            "description": format_description(tool.get("description"), server_name),
            "parameters": parameters
        }
    }

def mcp_tools_to_openai(tools: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [mcp_tool_to_openai(t) for t in tools]

def format_mcp_result(result: Any) -> str:
    if not result:
        return "Operation completed successfully."

    # Handle MCP content array format
    if isinstance(result, dict) and "content" in result:
        content = result["content"]
        if isinstance(content, list):
            text_items = []
            for item in content:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text"):
                    text_items.append(item["text"])
            return "\n\n".join(text_items)

    if isinstance(result, (dict, list)):
        return json.dumps(result, indent=2, ensure_ascii=False)

    return str(result)
