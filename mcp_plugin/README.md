# 醒巡引擎 MCP 插件

独立目录包含服务端协议、醒巡引擎只读数据适配、客户端桥接和测试。服务端随醒巡引擎 Web 运行，入口为 `/api/mcp`，无需另开端口。根 Dockerfile 已包含插件目录。

## 开启与连接

1. 打开「插件管理 → MCP 插件」，开启插件，生成独立令牌。
2. 填写 AI 客户端能够访问的 API 地址，例如 `https://xingxun.example.com/api`；留空使用当前页面来源。
3. 选择Streamable HTTP远程连接，或stdio本地Python桥接。stdio需将本目录复制到客户端电脑，填写该电脑上的 `server.py` 绝对路径。
4. 复制客户端配置并保存页面，再在AI客户端导入。保存后的令牌读取时仅返回掩码，刷新页面后需重新输入自己保存的令牌或生成新令牌。

令牌可查询本醒巡引擎实例中的下列数据，不区分用户或资产组权限。关闭插件或更换令牌并保存后，下一次请求立即生效；已执行中的查询不会强制中断。普通平台 API Key 或浏览器 Cookie 不能代替 MCP 令牌。

协议名称为 xingxun-mcp，生成的客户端配置使用 xingxun 键和 XINGXUN_MCP_* 环境变量。已有 stdio 客户端需要重新复制配置及更新桥接脚本；远程 HTTP 的 /api/mcp 地址和 Bearer 令牌格式不变。

## 工具与结果范围

| 工具 | 内容 |
| --- | --- |
| list_tasks / get_task | 保留任务摘要查询 |
| list_scopes | 保留资产组查询 |
| list_assets | 扩展为14类结果分页预览 |
| list_logs | 保留指定任务日志查询 |
| list_query_tasks / get_query_task | 企业资产、ICP查询任务及统计 |
| read_result | 完整结果或指定字段的分段读取 |
| download_result | 结果JSON、截图、已保存响应体的分段下载 |

支持的结果集合：

| collection | 内容 |
| --- | --- |
| site | 站点、响应头、指纹、图标、截图引用及新任务HTTP证据 |
| domain | 域名、解析结果与来源 |
| ip | IP、端口、服务、系统与地理信息 |
| cert | SSL证书完整入库字段 |
| service | 独立服务识别明细 |
| npoc_service | Python服务识别明细 |
| fileleak | 文件泄露结果及新任务HTTP证据 |
| url | URL结果及新任务HTTP证据 |
| vuln | 漏洞结果，包括Host碰撞verify_data、verify_obj |
| nuclei_result | Nuclei结果及新任务raw_result原始引擎输出 |
| wih | WebInfoHunter提取结果 |
| cip | C段统计及IP、域名清单 |
| stat_finger | 任务指纹统计及入库明细 |
| icp_asset | 企业资产与ICP结果，包括数据源原始字段 |

既有资产组查询保留。结果查询必须指定task_id或scope_id，二选一；任务范围排除资产组副本，企业资产/ICP只接受查询任务task_id。除固定结果集合外，不开放系统设置、策略、GitHub监控、资产监控、POC管理和指纹管理数据。

列表默认20条、最多100条，返回items、page、size、has_more。长字段预览最多4000字符，列表最多100项，单条预览超过50000字节仅显示ID；预览省略路径记录在truncated_fields。read_result接受collection、record_id、任务/资产组范围、field、offset、length。field留空读取完整JSON，或传入JSON Pointer字段路径，例如 /verify_obj、/raw_result/response、/http_evidence/response。根据next_offset继续，直到has_more为false；字符分段上限65536。二进制字段使用base64表示。

下载工具支持kind=json、screenshot、response_body，返回base64字节段，单段上限65536字节。截图仅依据已授权站点记录读取，拒绝任意路径、跨任务引用与符号链接，不用占位图冒充真实截图。响应体下载保留已采集字节，capture_truncated标记采集是否触及上限。download.py可直接保存文件，不覆盖已有文件。

HTTP证据复用现有采集响应，不额外请求目标。站点采集仍限2 MiB，URL/文件泄露仍限50 KiB；达到上限会保守标记truncated。request和response是依据requests解析结果重建的可读文本，非网络抓包的逐字节原始报文；响应体base64保留解压后的已采集字节。历史任务未保存的正文、文件、Nuclei证据无法补回，缺失字段会明确报错。Nuclei保留引擎实际输出，不保证每种模板都包含request/response。

任务统计读取已保存值，运行中可能滞后。结果证据包括目标返回的头、Cookie、提取内容等；管理端系统凭证不通过结果工具开放。日志继续使用项目原有敏感值过滤规则。

## 客户端配置

支持通用mcpServers结构及HTTP自定义请求头的客户端：

```json
{
  "mcpServers": {
    "xingxun": {
      "url": "https://xingxun.example.com/api/mcp",
      "headers": {"Authorization": "Bearer 替换为独立MCP令牌"}
    }
  }
}
```

stdio桥接只需Python 3.8及以上，无第三方依赖：

```json
{
  "mcpServers": {
    "xingxun": {
      "command": "python3",
      "args": ["/home/user/xingxun/mcp_plugin/server.py"],
      "env": {
        "XINGXUN_MCP_URL": "https://xingxun.example.com/api/mcp",
        "XINGXUN_MCP_TOKEN": "替换为独立MCP令牌",
        "XINGXUN_MCP_TIMEOUT": "30"
      }
    }
  }
}
```

Windows可将命令改为 `python`，路径改为 `C:/xingxun/mcp_plugin/server.py`。具体配置位置和格式以客户端说明为准。不支持远程Bearer请求头的客户端可使用stdio。

## Linux连接自检

在项目根目录运行，输入实际地址和令牌：

```bash
read -r -p 'MCP地址（以 /api/mcp 结尾）: ' XINGXUN_MCP_URL
read -r -s -p 'MCP令牌: ' XINGXUN_MCP_TOKEN
printf '\n'
export XINGXUN_MCP_URL XINGXUN_MCP_TOKEN
python3 mcp_plugin/server.py --check
unset XINGXUN_MCP_TOKEN
```

成功输出连接成功及9个工具名。401表示令牌无效，403表示禁用或来源不允许，404表示接口未部署或地址错误。项目现有Nginx `/api/` 代理可直接转发；自建代理应保留Authorization、Accept、Content-Type、MCP-Protocol-Version请求头。不要使用返回首页HTML的地址。

## 协议与测试

支持无状态Streamable HTTP（POST返回JSON）和stdio桥接，协商版本为2025-06-18、2025-03-26。通知返回202，GET返回405。不提供旧版HTTP+SSE、OAuth自动授权、服务器主动通知或异步任务。远程鉴权使用独立静态Bearer令牌。[MCP传输规范](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)。

开发测试建议Python 3.10及以上，不修改生产依赖：

```bash
python3 -m venv .mcp-test-venv
.mcp-test-venv/bin/python -m pip install -r mcp_plugin/requirements-test.txt
PYTHONDONTWRITEBYTECODE=1 .mcp-test-venv/bin/python -m unittest mcp_plugin.test_plugin mcp_plugin.test_adapter mcp_plugin.test_evidence mcp_plugin.test_sdk -v
```

覆盖开关、令牌更换、Origin校验、非法参数、数据范围、配置保存，以及官方MCP Python客户端通过HTTP和stdio初始化、列出工具、调用工具。数据库使用内存替身；部署后需使用实际任务验收。

## 文件与接入

- `protocol.py`：协议、工具及参数校验。
- `transport.py`：HTTP入口、独立鉴权及请求限制。
- `xingxun_adapter.py`：数据库只读查询。
- `settings.py`：配置校验。
- `server.py`：可独立复制的客户端桥接脚本。
- `test_*.py`、`requirements-test.txt`：测试。

主项目接入文件：`backend/app/mcp.py`、`backend/app/main.py`、`backend/app/config.py`、`backend/app/routes/system_config.py`、`frontend/src/views/SystemSettings.vue`、根Dockerfile。独立目录依赖这些接入修改，单独复制目录到旧版服务器不会自动注册接口。

## 证据保存与部署

新增results.py处理完整结果的预览和分段，download.py配合server.py在客户端保存下载文件。

采集端同步修改了backend/app/utils/http_evidence.py、backend/app/services/fetchSite.py、backend/app/services/fileLeak.py、backend/app/services/nuclei_scan.py。部署时Web与Worker均需更新；只有Web更新时新任务仍不会保存新增证据。保存正文会增加数据库占用，资产同步副本也包含已保存证据。

下载时先设置XINGXUN_MCP_URL和XINGXUN_MCP_TOKEN环境变量，运行以下命令查看完整参数：

    python3 mcp_plugin/download.py --help

必须提供--collection、--record-id、--task-id或--scope-id、--kind、--output。kind选择json、screenshot或response_body，output填写客户端新文件路径。只下载已有结果，不重新访问发现的URL。
