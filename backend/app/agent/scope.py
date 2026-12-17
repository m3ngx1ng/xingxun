"""范围策略引擎：目标规范化、范围匹配与公网校验。

原则是「默认拒绝」：
- 只接受域名、IP、CIDR、HTTP(S) URL 四类目标；
- 回环、私网、链路本地、保留地址一律拒绝，同时叠加平台安全策略的黑名单；
- 域名在真正发起请求前必须解析为公网地址，重定向后重新校验，
  避免用跳转把请求带到内网。
"""
import ipaddress
import re
from urllib.parse import urlsplit

from app.config import Config

DOMAIN_RE = re.compile(r'^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$')
MAX_TARGETS = 200


def _black_networks():
    networks = []
    for item in (Config.BLACK_IPS or []):
        try:
            networks.append(ipaddress.ip_network(str(item).strip(), strict=False))
        except ValueError:
            continue
    return networks


def is_public_ip(value):
    """判断地址是否可作为授权目标：必须是公网单播地址。"""
    try:
        address = ipaddress.ip_address(str(value).strip())
    except ValueError:
        return False
    if (address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified):
        return False
    for network in _black_networks():
        if address in network:
            return False
    return True


def normalize_domain(value):
    text = str(value or '').strip().lower().rstrip('.')
    if not text or len(text) > 253:
        raise ValueError('域名「{}」格式无效'.format(value))
    if '://' in text or '/' in text or ':' in text:
        raise ValueError('域名不应包含协议、路径或端口：{}'.format(value))
    if not DOMAIN_RE.match(text):
        raise ValueError('域名「{}」格式无效'.format(value))
    return text


def normalize_ip(value):
    try:
        address = ipaddress.ip_address(str(value or '').strip())
    except ValueError:
        raise ValueError('IP「{}」格式无效'.format(value))
    return str(address)


def normalize_cidr(value):
    try:
        network = ipaddress.ip_network(str(value or '').strip(), strict=False)
    except ValueError:
        raise ValueError('网段「{}」格式无效，示例：203.0.113.0/24'.format(value))
    return str(network)


def normalize_url(value):
    text = str(value or '').strip()
    parsed = urlsplit(text)
    try:
        port = parsed.port
    except ValueError:
        raise ValueError('URL 端口无效：{}'.format(value))
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password
            or (port is not None and not 1 <= port <= 65535)):
        raise ValueError('URL 必须是无账号信息的 HTTP(S) 地址：{}'.format(value))
    return text


def _unique(items):
    result = []
    for item in items:
        if item and item not in result:
            result.append(item)
    if len(result) > MAX_TARGETS:
        raise ValueError('每类目标最多 {} 项'.format(MAX_TARGETS))
    return result


def normalize_targets(value):
    """校验四类目标；任何一项不合法都整单拒绝，避免半途生效。"""
    if not isinstance(value, dict):
        raise ValueError('授权范围必须是对象')
    domains = [normalize_domain(item) for item in value.get('domains') or []]
    ips = [normalize_ip(item) for item in value.get('ips') or []]
    cidrs = [normalize_cidr(item) for item in value.get('cidrs') or []]
    urls = [normalize_url(item) for item in value.get('urls') or []]
    targets = {
        'domains': _unique(domains),
        'ips': _unique(ips),
        'cidrs': _unique(cidrs),
        'urls': _unique(urls),
    }
    if not any(targets.values()):
        raise ValueError('请至少填写一个授权目标')
    return targets


def host_of(value):
    """从域名或 URL 中取主机名；取不到返回空字符串。"""
    text = str(value or '').strip()
    if not text:
        return ''
    if '://' in text:
        return str(urlsplit(text).hostname or '').lower()
    return text.lower().rstrip('.')


def _match_domain(host, domain):
    return host == domain or host.endswith('.' + domain)


def match(host, targets):
    """判断主机是否落在授权范围内。"""
    host = host_of(host)
    if not host:
        return False
    if host in (targets.get('ips') or []):
        return True
    if host in (targets.get('domains') or []):
        return True
    for domain in targets.get('domains') or []:
        if _match_domain(host, domain):
            return True
    for item in targets.get('urls') or []:
        if host_of(item) == host:
            return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    for cidr in targets.get('cidrs') or []:
        try:
            if address in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


def resolve_public(host, resolver=None):
    """解析主机并要求全部结果为公网地址；返回 (地址列表, 错误说明)。"""
    host = str(host or '').strip()
    if not host:
        return [], '目标主机为空'
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if not is_public_ip(address):
            return [], '目标地址不属于公网可授权范围：{}'.format(address)
        return [str(address)], ''

    from app import utils
    try:
        addresses, error = utils._resolve_dns(host, 'A', attempts=1)
    except Exception as exc:
        return [], '域名解析失败：{}'.format(str(exc)[:120])
    values = [item.address for item in addresses]
    if not values:
        return [], '域名 {}{} 未解析到地址'.format(
            host, '：' + str(error)[:80] if error else '')
    blocked = [item for item in values if not is_public_ip(item)]
    if blocked:
        return [], '域名 {} 解析到非公网地址 {}，已拒绝'.format(host, '、'.join(blocked))
    return values, ''


def check_url(url, targets):
    """校验 URL 的协议、主机范围与解析结果；返回规范化后的 URL。"""
    normalized = normalize_url(url)
    host = host_of(normalized)
    if not match(host, targets):
        raise ValueError('目标 {} 不在授权范围内'.format(host))
    _, error = resolve_public(host)
    if error:
        raise ValueError(error)
    return normalized
