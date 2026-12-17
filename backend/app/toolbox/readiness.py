"""任务下发前的工具就绪校验：缺什么工具就明确拒绝，绝不静默跑空结果。"""
from app.toolbox import catalog, resolver


def required_tools(options):
    """按任务选项推导需要的外部工具。"""
    options = options if isinstance(options, dict) else {}
    names = []
    if options.get("port_scan"):
        names.append("nmap")
    if options.get("nuclei_scan"):
        names.extend(["nuclei", "nuclei-templates"])
    if options.get("domain_brute") or options.get("alt_dns"):
        names.append("massdns")
    if options.get("web_info_hunter"):
        names.append("wih")

    result = []
    for name in names:
        if name not in result:
            result.append(name)
    return result


def missing_tools(options):
    return resolver.missing(required_tools(options))


def ensure_task_ready(options):
    """工具缺失时抛出中文异常，由接口层原样提示给用户。"""
    missing = missing_tools(options)
    if not missing:
        return
    label = "、".join(catalog.display_name(name) for name in missing)
    raise Exception(
        "平台依赖工具未就绪：{}。请先进入「工具库」页面完成下载安装，再下发任务。".format(label)
    )
