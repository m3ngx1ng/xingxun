"""平台依赖工具清单。

只描述“装什么、装到哪、怎么校验”，不包含任何安装动作。
新增工具：在 TOOL_ENTRIES 追加一条即可，安装、解析、就绪校验会自动生效。

artifacts 字段说明：
    url      https 下载地址（域名需在 XINGXUN_TOOLBOX_ALLOWED_HOSTS 白名单内）
    mode     archive（压缩包，解压到 target 目录）| file（直接落盘为 target 文件）
    strip    解压时剥离的顶层目录层数，默认 0
    include  只提取的路径白名单；以 / 结尾表示目录前缀，否则为精确文件名
    target   相对工具安装目录的落盘位置
    arch     限定 CPU 架构，缺省表示通用
"""

GH_PROXY = "https://gh-proxy.com/"

NMAP_VERSION = "7.95"

TOOL_ENTRIES = [
    {
        "name": "nmap",
        "display_name": "Nmap",
        "version": NMAP_VERSION,
        "category": "资产发现",
        "required": True,
        "install_mode": "archive",
        "summary": "端口扫描与服务/操作系统识别，IP、域名、风险巡航与 FOFA 任务的必选依赖。",
        "manual_hint": "默认下载静态版可执行文件并配套官方探测数据；如默认链接不可用，可改用自建镜像地址。",
        "artifacts": [
            {
                "url": GH_PROXY + "https://raw.githubusercontent.com/andrew-d/static-binaries"
                                     "/master/binaries/linux/x86_64/nmap",
                "mode": "file",
                "target": "bin/nmap",
                "arch": "amd64",
            },
            {
                "url": "https://nmap.org/dist/nmap-{}.tar.bz2".format(NMAP_VERSION),
                "mode": "archive",
                "strip": 1,
                "target": "share/nmap",
                "include": [
                    "nmap-service-probes",
                    "nmap-os-db",
                    "nmap-services",
                    "nmap-protocols",
                    "nmap-mac-prefixes",
                    "nmap-rpc",
                    "nmap-payloads",
                    "nmap.xsl",
                    "scripts/",
                    "nselib/",
                ],
            },
        ],
        "bin_relpath": "bin/nmap",
        "bin_name": "nmap",
        "datadir_relpath": "share/nmap",
        "verify_args": ["-V"],
        "needed_by": ["IP 任务", "域名任务", "风险巡航", "FOFA 任务"],
    },
    {
        "name": "nuclei",
        "display_name": "Nuclei",
        "version": "3.11.0",
        "category": "漏洞验证",
        "required": True,
        "install_mode": "archive",
        "summary": "基于模板的漏洞验证引擎，任务勾选“nuclei 扫描”时使用。",
        "manual_hint": "下载官方 amd64 发布包；模板需同时安装“Nuclei 模板”条目。",
        "artifacts": [
            {
                "url": GH_PROXY + "https://github.com/projectdiscovery/nuclei/releases/download"
                                     "/v3.11.0/nuclei_3.11.0_linux_amd64.zip",
                "mode": "archive",
                "strip": 0,
                "target": "bin",
                "include": ["nuclei"],
                "arch": "amd64",
            },
        ],
        "bin_relpath": "bin/nuclei",
        "bin_name": "nuclei",
        "verify_args": ["-version", "-duc"],
        "needed_by": ["Nuclei 扫描"],
    },
    {
        "name": "nuclei-templates",
        "display_name": "Nuclei 模板",
        "version": "latest",
        "category": "漏洞验证",
        "required": True,
        "install_mode": "archive",
        "summary": "Nuclei 检测模板库，与 Nuclei 一同使用；缺失时 Nuclei 无法命中任何规则。",
        "manual_hint": "下载官方模板主干分支压缩包，安装后由 Nuclei 显式指定模板目录。",
        "artifacts": [
            {
                "url": GH_PROXY + "https://github.com/projectdiscovery/nuclei-templates"
                                     "/archive/refs/heads/main.zip",
                "mode": "archive",
                "strip": 1,
                "target": "templates",
            },
        ],
        "templates_relpath": "templates",
        "needed_by": ["Nuclei 扫描"],
    },
    {
        "name": "massdns",
        "display_name": "MassDNS",
        "version": "内置",
        "category": "资产发现",
        "required": False,
        "install_mode": "local",
        "summary": "高并发 DNS 解析，用于子域名爆破与泛解析对抗；二进制随源码分发，无需联网下载。",
        "manual_hint": "该工具已随源码提供，安装后即可使用。",
        "artifacts": [],
        "bin_relpath": "app/tools/massdns",
        "bin_name": "massdns",
        "needed_by": ["域名爆破", "DNS 变种"],
    },
    {
        "name": "wih",
        "display_name": "WebInfoHunter",
        "version": "内置",
        "category": "信息收集",
        "required": False,
        "install_mode": "local",
        "summary": "从 JS 中提取子域名、AK/SK 等信息；二进制随源码分发，无需联网下载。",
        "manual_hint": "该工具已随源码提供，安装后即可使用。",
        "artifacts": [],
        "bin_relpath": "app/tools/wih/wih",
        "bin_name": "wih",
        "needed_by": ["Web 信息收集"],
    },
]

_ENTRY_MAP = {item["name"]: item for item in TOOL_ENTRIES}


def get(name):
    """按名称取清单条目，不存在返回 None。"""
    return _ENTRY_MAP.get(name)


def display_name(name):
    entry = _ENTRY_MAP.get(name)
    if not entry:
        return name
    return entry["display_name"]


def names():
    return [item["name"] for item in TOOL_ENTRIES]
