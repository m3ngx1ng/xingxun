"""加载项目根目录的独立 MCP 插件，兼容源码及 Docker 部署。"""
import sys
from pathlib import Path

# 01：固定从源码根目录加载，不使用客户端提供的脚本路径。
project_root = str(Path(__file__).resolve().parents[2])
if project_root not in sys.path:
    sys.path.append(project_root)

from mcp_plugin.settings import normalize_settings
from mcp_plugin.transport import create_blueprint
