"""官方 MCP Python 客户端兼容性验证（测试依赖见 requirements-test.txt）。"""
import asyncio
import json
import os
from pathlib import Path
import sys
import threading
import unittest

import httpx2
from flask import Flask
from werkzeug.serving import make_server
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp_plugin.transport import create_blueprint


class SDKTest(unittest.TestCase):
    def test_http_and_stdio(self):
        config = {'enable': True, 'api_token': 'test' * 16}
        app = Flask(__name__)
        app.register_blueprint(create_blueprint(lambda: config, lambda name, args: {'items': [{'name': 'test'}]}))
        server = make_server('127.0.0.1', 0, app)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = 'http://127.0.0.1:{}/api/mcp'.format(server.server_port)

        async def verify(session):
            result = await session.initialize()
            self.assertEqual(result.server_info.name, 'xingxun-mcp')
            self.assertEqual(result.protocol_version, '2025-06-18')
            result = await session.list_tools()
            self.assertEqual(len(result.tools), 9)
            result = await session.call_tool('list_tasks', {'size': 1})
            self.assertFalse(result.is_error)
            self.assertEqual(json.loads(result.content[0].text)['items'][0]['name'], 'test')

        async def check():
            async with httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + config['api_token']}, trust_env=False) as client:
                async with streamable_http_client(url, http_client=client) as streams:
                    async with ClientSession(streams[0], streams[1]) as session:
                        await verify(session)
            env = dict(os.environ, XINGXUN_MCP_URL=url, XINGXUN_MCP_TOKEN=config['api_token'], PYTHONDONTWRITEBYTECODE='1')
            params = StdioServerParameters(command=sys.executable,
                args=[str(Path(__file__).resolve().parent / 'server.py')], env=env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await verify(session)
        try:
            asyncio.run(check())
        finally:
            server.shutdown()
            thread.join(timeout=5)
            server.server_close()


if __name__ == '__main__':
    unittest.main()
