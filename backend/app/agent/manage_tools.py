"""Agent 的 POC 与指纹管理工具：让智能体直接增删改查平台安全能力。

- POC 以磁盘插件文件为准，写完立即同步进 poc 集合，删除时级联清理策略引用；
- 指纹写入 fingerprint 集合并刷新内存缓存，改动立即对指纹识别生效；
- 所有写入都会做与页面接口一致的校验，非法规则直接拒绝。
"""
import os
import re

from bson import ObjectId
from bson.errors import InvalidId

from app import utils
from app.services import check_expression_with_error
from app.utils.conn import conn_db

LIST_POCS = 'poc_list'
GET_POC_SOURCE = 'poc_get_source'
CREATE_POC = 'poc_create'
UPDATE_POC_SOURCE = 'poc_update_source'
DELETE_POC = 'poc_delete'

LIST_FINGERPRINTS = 'fingerprint_list'
CREATE_FINGERPRINT = 'fingerprint_create'
UPDATE_FINGERPRINT = 'fingerprint_update'
DELETE_FINGERPRINT = 'fingerprint_delete'

PLUGIN_NAME_RE = re.compile(r'^[A-Za-z0-9_]{1,64}$')
OBJECT_ID_RE = re.compile(r'^[0-9a-fA-F]{24}$')
POC_EXTS = ('.py', '.yml', '.yaml')
MAX_CONTENT = 200000
MAX_LIST_SIZE = 100


def tool(name, description, properties, required=()):
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': description,
            'parameters': {
                'type': 'object',
                'properties': properties,
                'required': list(required),
                'additionalProperties': False,
            },
        },
    }


SPECS = (
    tool(LIST_POCS, '查询平台 PoC 列表，可按名称、应用、漏洞或类别过滤。只读。',
         {
             'keyword': {'type': 'string', 'description': '按插件名、应用名或漏洞名模糊匹配'},
             'plugin_type': {'type': 'string', 'enum': ['poc', 'brute'], 'description': '插件类别'},
             'category': {'type': 'string', 'description': 'PoC 分类'},
             'page': {'type': 'integer', 'minimum': 1, 'description': '页码，默认 1'},
             'size': {'type': 'integer', 'minimum': 1, 'maximum': MAX_LIST_SIZE,
                      'description': '每页条数，默认 20'},
         }),
    tool(GET_POC_SOURCE, '读取单个 PoC 的源码或 YAML 规则。只读。',
         {'plugin_name': {'type': 'string', 'description': '插件名称（不含扩展名）'}},
         ['plugin_name']),
    tool(CREATE_POC, '新建 xing Python PoC 插件并注册到平台 PoC 库（只支持 .py）。'
         '需继承 BasePlugin 并定义 Plugin 类；写入前会校验插件能否加载，失败时不保留文件。写操作，直接生效。',
         {
             'plugin_name': {'type': 'string', 'description': '插件名称，只允许字母、数字与下划线'},
             'content': {'type': 'string', 'description': '完整的 xing Python PoC 源码，需包含 class Plugin(BasePlugin)'},
         },
         ['plugin_name', 'content']),
    tool(UPDATE_POC_SOURCE, '覆盖更新已有 PoC 的文件内容并重新同步。写操作，直接生效。',
         {
             'plugin_name': {'type': 'string', 'description': '插件名称（不含扩展名）'},
             'content': {'type': 'string', 'description': '新的完整内容'},
         },
         ['plugin_name', 'content']),
    tool(DELETE_POC, '删除 PoC：清理数据库记录、策略引用与磁盘插件文件。写操作，不可恢复。',
         {
             'plugin_names': {
                 'type': 'array',
                 'items': {'type': 'string'},
                 'description': '要删除的插件名称列表，最多 50 个',
             },
         },
         ['plugin_names']),
    tool(LIST_FINGERPRINTS, '查询平台指纹列表，可按名称或规则模糊匹配。只读。',
         {
             'keyword': {'type': 'string', 'description': '按指纹名称或规则模糊匹配'},
             'page': {'type': 'integer', 'minimum': 1, 'description': '页码，默认 1'},
             'size': {'type': 'integer', 'minimum': 1, 'maximum': MAX_LIST_SIZE,
                      'description': '每页条数，默认 20'},
         }),
    tool(CREATE_FINGERPRINT, '新增指纹规则并立即生效。写操作。',
         {
             'name': {'type': 'string', 'description': '指纹名称'},
             'human_rule': {'type': 'string', 'description': 'FOFA 风格规则，例如 body="xxx"'},
         },
         ['name', 'human_rule']),
    tool(UPDATE_FINGERPRINT, '修改指纹的名称或规则并立即生效。写操作。',
         {
             'fingerprint_id': {'type': 'string', 'description': '指纹 ID，先用 fingerprint_list 查询'},
             'name': {'type': 'string', 'description': '新的名称，留空表示不改'},
             'human_rule': {'type': 'string', 'description': '新的规则，留空表示不改'},
         },
         ['fingerprint_id']),
    tool(DELETE_FINGERPRINT, '按 ID 批量删除指纹。写操作，不可恢复。',
         {
             'fingerprint_ids': {
                 'type': 'array',
                 'items': {'type': 'string'},
                 'description': '指纹 ID 列表，最多 50 个',
             },
         },
         ['fingerprint_ids']),
)


def spec_map():
    return {item['function']['name']: item for item in SPECS}


def describe():
    readonly = (LIST_POCS, GET_POC_SOURCE, LIST_FINGERPRINTS)
    return [{
        'name': item['function']['name'],
        'description': item['function']['description'],
        'risk': 'readonly' if item['function']['name'] in readonly else 'write',
    } for item in SPECS]


def keys():
    return set(spec_map())


# ---------------------------------------------------------------------------
# 公共校验
# ---------------------------------------------------------------------------

def _text(value, label, required=True, limit=200):
    text = str(value or '').strip()
    if not text:
        if required:
            raise ValueError('请提供{}'.format(label))
        return ''
    if len(text) > limit:
        raise ValueError('{}不能超过 {} 字'.format(label, limit))
    return text


def _page_size(arguments):
    page = arguments.get('page', 1)
    size = arguments.get('size', 20)
    if type(page) is not int or page < 1:
        raise ValueError('page 必须是不小于 1 的整数')
    if type(size) is not int or not 1 <= size <= MAX_LIST_SIZE:
        raise ValueError('size 必须是 1 到 {} 之间的整数'.format(MAX_LIST_SIZE))
    return page, size


def _object_id(value, label):
    text = str(value or '').strip()
    if not OBJECT_ID_RE.match(text):
        raise ValueError('{}必须是 24 位十六进制ID'.format(label))
    try:
        return ObjectId(text)
    except InvalidId:
        raise ValueError('{}格式不正确'.format(label))


def _regex(keyword):
    return {'$regex': re.escape(keyword), '$options': 'i'}


def _poc_file(plugin_name):
    from app.services.npoc import find_plugin_file
    return find_plugin_file(plugin_name)


def _validate_poc_file(file_path):
    """加载并实例化插件，提前把语法错误、缺少 Plugin 类等问题反馈给模型。"""
    from xing.core import PluginType
    from xing.utils.loader import import_source

    try:
        module = import_source(spec='xing_plugins', path=file_path)
    except Exception as exc:
        raise ValueError('PoC 加载失败：{}'.format(exc))
    plugin_class = getattr(module, 'Plugin', None)
    if plugin_class is None:
        raise ValueError('PoC 文件缺少 Plugin 类，无法注册到平台')
    try:
        plugin = plugin_class()
    except Exception as exc:
        raise ValueError('PoC 初始化失败：{}'.format(exc))
    if getattr(plugin, 'plugin_type', None) not in (PluginType.POC, PluginType.BRUTE):
        raise ValueError('Plugin.plugin_type 必须是 PluginType.POC 或 PluginType.BRUTE')


def _sync_poc(plugin_name=None):
    from app.services.npoc import NPoC
    client = NPoC()
    client.sync_to_db()
    client.delete_db()
    if plugin_name:
        if not conn_db('poc').find_one({'plugin_name': plugin_name}):
            raise ValueError('PoC 未写入平台数据库，请检查插件定义是否符合 xing 规范')


def _write_plugin_file(plugin_name, content):
    """运行期写入统一放在共享用户插件目录；同名覆盖系统插件。"""
    from app.services.npoc import user_plugins_dir
    file_path = os.path.join(user_plugins_dir(), '{}.py'.format(plugin_name))
    old_content = None
    if os.path.exists(file_path):
        with open(file_path, 'r', encoding='utf-8', errors='replace') as handle:
            old_content = handle.read()
    try:
        with open(file_path, 'w', encoding='utf-8') as handle:
            handle.write(content)
        _validate_poc_file(file_path)
        _sync_poc(plugin_name)
    except Exception:
        # 校验或入库失败时回滚文件，避免出现「有文件无记录」的残留。
        try:
            if old_content is None:
                os.remove(file_path)
            else:
                with open(file_path, 'w', encoding='utf-8') as handle:
                    handle.write(old_content)
        except OSError:
            utils.get_logger().exception('PoC 文件回滚失败：%s', file_path)
        raise
    return file_path


def _refresh_finger_cache():
    try:
        from app.services.fingerprint_cache import finger_db_cache
        finger_db_cache.update_cache(force=True)
    except Exception:
        # 缓存刷新失败不影响数据落库，页面重新加载时会再次同步。
        utils.get_logger().exception('指纹缓存刷新失败')


# ---------------------------------------------------------------------------
# POC
# ---------------------------------------------------------------------------

def _list_pocs(arguments):
    page, size = _page_size(arguments)
    query = {}
    keyword = _text(arguments.get('keyword'), '关键字', required=False)
    if keyword:
        pattern = _regex(keyword)
        query['$or'] = [
            {'plugin_name': pattern}, {'vul_name': pattern}, {'app_name': pattern},
        ]
    plugin_type = _text(arguments.get('plugin_type'), '插件类别', required=False, limit=16)
    if plugin_type:
        if plugin_type not in ('poc', 'brute'):
            raise ValueError('插件类别只能是 poc 或 brute')
        query['plugin_type'] = plugin_type
    category = _text(arguments.get('category'), '分类', required=False)
    if category:
        query['category'] = category

    collection = conn_db('poc')
    total = collection.count_documents(query)
    cursor = collection.find(query, {
        'plugin_name': 1, 'app_name': 1, 'vul_name': 1, 'scheme': 1,
        'plugin_type': 1, 'category': 1, 'update_date': 1,
    }).sort('plugin_name', 1).skip((page - 1) * size).limit(size)
    items = [{
        'plugin_name': item.get('plugin_name', ''),
        'app_name': item.get('app_name', ''),
        'vul_name': item.get('vul_name', ''),
        'scheme': item.get('scheme', ''),
        'plugin_type': item.get('plugin_type', ''),
        'category': item.get('category', ''),
        'update_date': item.get('update_date', ''),
    } for item in cursor]
    return {'total': total, 'page': page, 'size': size, 'items': items}


def _get_poc_source(arguments):
    plugin_name = _text(arguments.get('plugin_name'), '插件名称', limit=64)
    if not PLUGIN_NAME_RE.match(plugin_name):
        raise ValueError('插件名称只允许字母、数字和下划线')
    file_path = _poc_file(plugin_name)
    if not file_path:
        raise ValueError('PoC 文件不存在：{}'.format(plugin_name))
    if os.path.getsize(file_path) > MAX_CONTENT:
        raise ValueError('PoC 文件超过 {} 字符，请在页面下载查看'.format(MAX_CONTENT))
    with open(file_path, 'r', encoding='utf-8', errors='replace') as handle:
        return handle.read()


def _create_poc(arguments):
    plugin_name = _text(arguments.get('plugin_name'), '插件名称', limit=64)
    if not PLUGIN_NAME_RE.match(plugin_name):
        raise ValueError('插件名称只允许字母、数字和下划线')
    content = str(arguments.get('content') or '')
    if not content.strip():
        raise ValueError('请提供 PoC 内容')
    if len(content) > MAX_CONTENT:
        raise ValueError('PoC 内容不能超过 {} 字符'.format(MAX_CONTENT))
    ext = str(arguments.get('ext') or '.py').strip().lower()
    if ext != '.py':
        raise ValueError('平台 PoC 只支持 .py 格式的 xing 插件')
    if _poc_file(plugin_name):
        raise ValueError('插件 {} 已存在，如需修改请用 {}'.format(plugin_name, UPDATE_POC_SOURCE))
    try:
        file_path = _write_plugin_file(plugin_name, content)
    except OSError as exc:
        raise ValueError('写入 PoC 文件失败：{}'.format(exc))
    return {'plugin_name': plugin_name, 'path': file_path, 'registered': True}


def _update_poc_source(arguments):
    plugin_name = _text(arguments.get('plugin_name'), '插件名称', limit=64)
    if not PLUGIN_NAME_RE.match(plugin_name):
        raise ValueError('插件名称只允许字母、数字和下划线')
    content = str(arguments.get('content') or '')
    if not content.strip():
        raise ValueError('请提供新的 PoC 内容')
    if len(content) > MAX_CONTENT:
        raise ValueError('PoC 内容不能超过 {} 字符'.format(MAX_CONTENT))
    existing = _poc_file(plugin_name)
    if not existing:
        raise ValueError('PoC 文件不存在：{}'.format(plugin_name))
    if os.path.splitext(existing)[1].lower() != '.py':
        raise ValueError('平台 PoC 只支持 .py 格式的 xing 插件')
    try:
        file_path = _write_plugin_file(plugin_name, content)
    except OSError as exc:
        raise ValueError('写入 PoC 文件失败：{}'.format(exc))
    return {'plugin_name': plugin_name, 'path': file_path, 'updated': True}


def _delete_poc(arguments):
    raw = arguments.get('plugin_names')
    if not isinstance(raw, list) or not raw:
        raise ValueError('plugin_names 必须是非空数组')
    if len(raw) > 50:
        raise ValueError('单次最多删除 50 个 PoC')
    names = []
    for item in raw:
        name = _text(item, '插件名称', limit=64)
        if not PLUGIN_NAME_RE.match(name):
            raise ValueError('插件名称只允许字母、数字和下划线：{}'.format(name))
        if name not in names:
            names.append(name)

    result = conn_db('poc').delete_many({'plugin_name': {'$in': names}})
    conn_db('policy').update_many({}, {'$pull': {
        'policy.poc_config': {'plugin_name': {'$in': names}},
        'policy.brute_config': {'plugin_name': {'$in': names}},
    }})

    from app.services.npoc import plugin_dirs
    removed_files = 0
    for name in names:
        expected = {'{}{}'.format(name, ext) for ext in POC_EXTS}
        for base in plugin_dirs():
            if not os.path.isdir(base):
                continue
            for root, _dirs, files in os.walk(base):
                for filename in expected.intersection(files):
                    try:
                        os.remove(os.path.join(root, filename))
                        removed_files += 1
                    except OSError:
                        utils.get_logger().exception('删除 PoC 文件失败：%s', filename)
    return {
        'deleted_records': result.deleted_count,
        'deleted_files': removed_files,
        'plugin_names': names,
    }


# ---------------------------------------------------------------------------
# 指纹
# ---------------------------------------------------------------------------

def _list_fingerprints(arguments):
    page, size = _page_size(arguments)
    query = {}
    keyword = _text(arguments.get('keyword'), '关键字', required=False)
    if keyword:
        pattern = _regex(keyword)
        query['$or'] = [{'name': pattern}, {'human_rule': pattern}]

    collection = conn_db('fingerprint')
    total = collection.count_documents(query)
    cursor = collection.find(query, {'name': 1, 'human_rule': 1, 'update_date': 1}) \
        .sort('name', 1).skip((page - 1) * size).limit(size)
    items = [{
        'id': str(item['_id']),
        'name': item.get('name', ''),
        'human_rule': item.get('human_rule', ''),
        'update_date': item.get('update_date', ''),
    } for item in cursor]
    return {'total': total, 'page': page, 'size': size, 'items': items}


def _check_rule(human_rule):
    flag, error = check_expression_with_error(human_rule)
    if not flag:
        raise ValueError('规则不合法：{}'.format(error))


def _create_fingerprint(arguments):
    name = _text(arguments.get('name'), '指纹名称', limit=120)
    human_rule = _text(arguments.get('human_rule'), '指纹规则', limit=2000)
    collection = conn_db('fingerprint')
    if collection.find_one({'name': name}):
        raise ValueError('指纹名称「{}」已存在，如需调整请用 {}'.format(name, UPDATE_FINGERPRINT))
    if collection.find_one({'human_rule': human_rule}):
        raise ValueError('该规则已存在，请勿重复添加')
    _check_rule(human_rule)
    document = {
        'name': name,
        'human_rule': human_rule,
        'update_date': utils.curr_date_obj(),
    }
    fingerprint_id = str(collection.insert_one(document).inserted_id)
    _refresh_finger_cache()
    return {'id': fingerprint_id, 'name': name}


def _update_fingerprint(arguments):
    fingerprint_id = _object_id(arguments.get('fingerprint_id'), '指纹ID')
    name = _text(arguments.get('name'), '指纹名称', required=False, limit=120)
    human_rule = _text(arguments.get('human_rule'), '指纹规则', required=False, limit=2000)
    if not name and not human_rule:
        raise ValueError('name 与 human_rule 至少提供一个')

    collection = conn_db('fingerprint')
    document = collection.find_one({'_id': fingerprint_id})
    if not document:
        raise ValueError('指纹不存在，请先用 {} 查询'.format(LIST_FINGERPRINTS))

    update = {'update_date': utils.curr_date_obj()}
    if name and name != document.get('name'):
        if collection.find_one({'name': name, '_id': {'$ne': fingerprint_id}}):
            raise ValueError('指纹名称「{}」已被占用'.format(name))
        update['name'] = name
    if human_rule and human_rule != document.get('human_rule'):
        if collection.find_one({'human_rule': human_rule, '_id': {'$ne': fingerprint_id}}):
            raise ValueError('该规则已被其它指纹占用')
        _check_rule(human_rule)
        update['human_rule'] = human_rule

    collection.update_one({'_id': fingerprint_id}, {'$set': update})
    _refresh_finger_cache()
    return {'id': str(fingerprint_id), 'name': update.get('name', document.get('name', ''))}


def _delete_fingerprint(arguments):
    raw = arguments.get('fingerprint_ids')
    if not isinstance(raw, list) or not raw:
        raise ValueError('fingerprint_ids 必须是非空数组')
    if len(raw) > 50:
        raise ValueError('单次最多删除 50 条指纹')
    ids = []
    for item in raw:
        value = _object_id(item, '指纹ID')
        if value not in ids:
            ids.append(value)
    result = conn_db('fingerprint').delete_many({'_id': {'$in': ids}})
    _refresh_finger_cache()
    return {'deleted': result.deleted_count, 'ids': [str(item) for item in ids]}


# ---------------------------------------------------------------------------
# 统一调用入口
# ---------------------------------------------------------------------------

HANDLERS = {
    LIST_POCS: _list_pocs,
    GET_POC_SOURCE: _get_poc_source,
    CREATE_POC: _create_poc,
    UPDATE_POC_SOURCE: _update_poc_source,
    DELETE_POC: _delete_poc,
    LIST_FINGERPRINTS: _list_fingerprints,
    CREATE_FINGERPRINT: _create_fingerprint,
    UPDATE_FINGERPRINT: _update_fingerprint,
    DELETE_FINGERPRINT: _delete_fingerprint,
}


def call(name, arguments, context=None):
    handler = HANDLERS.get(name)
    if not handler:
        raise ValueError('不存在的管理工具：{}'.format(name))
    if not isinstance(arguments, dict):
        raise ValueError('工具参数必须是对象')
    return handler(arguments)
