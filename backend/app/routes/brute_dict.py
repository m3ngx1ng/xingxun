import os
from flask import request
from flask_restx import Resource, Namespace, fields
from app.utils import get_logger, auth
from app.utils.dictionary_file_manager import (
    DictionaryFileError,
    create_dictionary_file,
    create_dictionary_from_upload,
    delete_dictionary_file,
    get_dictionary_path,
    rename_dictionary_file,
)
from . import get_xingxun_parser
from xing.conf import Conf as npoc_conf

ns = Namespace('brute_dict', description="弱口令字典配置管理")
logger = get_logger()

DICT_DIR = os.path.join(npoc_conf.PROJECT_DIRECTORY, 'dicts')

BUILTIN_SERVICES = {
    'activemq', 'alibaba-druid', 'apisix', 'clickhouse', 'csts',
    'exchange', 'ftp', 'gitlab', 'grafana', 'harbor', 'imap',
    'jenkins', 'manageiq', 'mongodb', 'mysql', 'nacos', 'nexus',
    'openfire', 'pop3', 'postgresql', 'rdp', 'redis', 'shiro',
    'smtp', 'sqlserver', 'ssh', 'tomcat',
}
BUILTIN_DICT_NAMES = {'common_password.txt', 'tmp.txt'} | {
    f'{prefix}_{service}.txt'
    for prefix in ('username', 'password')
    for service in BUILTIN_SERVICES
}

# 请求参数定义
list_parser = get_xingxun_parser({}, location='args')

preview_fields = {
    'name': fields.String(required=True, description="字典文件名"),
    'limit': fields.Integer(required=False, description="限制返回的行数", default=500)
}
preview_parser = get_xingxun_parser(preview_fields, location='args')

search_fields = {
    'name': fields.String(required=True, description="字典文件名"),
    'keyword': fields.String(required=True, description="搜索关键词")
}
search_parser = get_xingxun_parser(search_fields, location='args')

append_fields = {
    'name': fields.String(required=True, description="字典文件名"),
    'content': fields.String(required=True, description="要追加的条目，多行以换行符分隔")
}
append_parser = get_xingxun_parser(append_fields, location='json')

delete_fields = {
    'name': fields.String(required=True, description="字典文件名"),
    'content': fields.String(required=True, description="要删除的条目，多行以换行符分隔")
}
delete_parser = get_xingxun_parser(delete_fields, location='json')

file_create_fields = {
    'name': fields.String(required=True, description="新字典文件名"),
    'content': fields.String(required=False, description="初始内容")
}
file_create_parser = get_xingxun_parser(file_create_fields, location='json')

file_rename_fields = {
    'old_name': fields.String(required=True, description="原字典文件名"),
    'new_name': fields.String(required=True, description="新字典文件名")
}
file_rename_parser = get_xingxun_parser(file_rename_fields, location='json')

file_delete_fields = {
    'name': fields.String(required=True, description="字典文件名")
}
file_delete_parser = get_xingxun_parser(file_delete_fields, location='json')


def get_safe_dict_path(name):
    """防止目录穿越"""
    try:
        return get_dictionary_path(DICT_DIR, name)
    except DictionaryFileError:
        return None


@ns.route('/list')
class BruteDictList(Resource):
    @auth
    @ns.expect(list_parser)
    def get(self):
        """获取弱口令字典列表（文件名 + 大小）"""
        try:
            files = []
            if os.path.exists(DICT_DIR):
                for f in os.listdir(DICT_DIR):
                    if f.endswith('.txt'):
                        size = os.path.getsize(os.path.join(DICT_DIR, f))
                        files.append({
                            'name': f,
                            'size': size,
                            'builtin': f in BUILTIN_DICT_NAMES,
                        })
            files.sort(key=lambda item: item['name'])
            return {'code': 200, 'message': 'success', 'data': files}
        except Exception as e:
            logger.error(f"Error listing brute dictionaries: {e}")
            return {'code': 500, 'message': str(e)}


@ns.route('/preview')
class BruteDictPreview(Resource):
    @auth
    @ns.expect(preview_parser)
    def get(self):
        """预览字典内容（限制行数）"""
        args = preview_parser.parse_args()
        name = args.get('name')
        limit = args.get('limit') or 500

        path = get_safe_dict_path(name)
        if not path:
            return {'code': 404, 'message': '文件不合法或不存在'}

        try:
            lines = []
            total = 0
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    total += 1
                    if total <= limit:
                        lines.append(stripped)
            return {
                'code': 200,
                'message': 'success',
                'data': {'lines': lines, 'total': total, 'limit': limit}
            }
        except Exception as e:
            logger.error(f"Error reading brute dictionary {name}: {e}")
            return {'code': 500, 'message': str(e)}


@ns.route('/search')
class BruteDictSearch(Resource):
    @auth
    @ns.expect(search_parser)
    def get(self):
        """搜索字典条目（关键词匹配）"""
        args = search_parser.parse_args()
        name = args.get('name')
        keyword = args.get('keyword', '').strip()

        path = get_safe_dict_path(name)
        if not path:
            return {'code': 404, 'message': '文件不合法或不存在'}

        if not keyword:
            return {'code': 400, 'message': '关键词不能为空'}

        try:
            matches = []
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    if keyword in stripped:
                        matches.append(stripped)
                        if len(matches) >= 100:
                            break
            return {
                'code': 200,
                'message': 'success',
                'data': {'matches': matches, 'keyword': keyword}
            }
        except Exception as e:
            logger.error(f"Error searching brute dictionary {name}: {e}")
            return {'code': 500, 'message': str(e)}


@ns.route('/append')
class BruteDictAppend(Resource):
    @auth
    @ns.expect(append_parser)
    def post(self):
        """向字典追加条目（自动去重）"""
        args = append_parser.parse_args()
        name = args.get('name')
        content = args.get('content', '')

        path = get_safe_dict_path(name)
        if not path:
            return {'code': 404, 'message': '文件不合法或不存在'}

        new_entries = [line.strip() for line in content.split('\n') if line.strip()]
        if not new_entries:
            return {'code': 400, 'message': '追加内容不能为空'}

        try:
            existing_set = set()
            clean_lines = []
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                raw_lines = f.readlines()
            for line in raw_lines:
                stripped = line.strip()
                if stripped and stripped not in existing_set:
                    existing_set.add(stripped)
                    clean_lines.append(stripped)

            to_append = [e for e in new_entries if e not in existing_set]

            if to_append or len(clean_lines) != len(raw_lines):
                clean_lines.extend(to_append)
                with open(path, 'w', encoding='utf-8') as f:
                    for entry in clean_lines:
                        f.write(f"{entry}\n")

            return {
                'code': 200,
                'message': 'success',
                'data': {'total_submitted': len(new_entries), 'added': len(to_append)}
            }
        except Exception as e:
            logger.error(f"Error appending to brute dictionary {name}: {e}")
            return {'code': 500, 'message': str(e)}


@ns.route('/delete_entries')
class BruteDictDelete(Resource):
    @auth
    @ns.expect(delete_parser)
    def post(self):
        """从字典中批量删除条目"""
        args = delete_parser.parse_args()
        name = args.get('name')
        content = args.get('content', '')

        path = get_safe_dict_path(name)
        if not path:
            return {'code': 404, 'message': '文件不合法或不存在'}

        entries_to_delete = set(line.strip() for line in content.split('\n') if line.strip())
        if not entries_to_delete:
            return {'code': 400, 'message': '要删除的内容不能为空'}

        try:
            retained = []
            deleted_count = 0
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    clean = line.strip()
                    if clean in entries_to_delete:
                        deleted_count += 1
                    else:
                        if clean:
                            retained.append(clean)

            with open(path, 'w', encoding='utf-8') as f:
                if retained:
                    f.write('\n'.join(retained) + '\n')

            return {
                'code': 200,
                'message': 'success',
                'data': {'total_submitted': len(entries_to_delete), 'deleted': deleted_count}
            }
        except Exception as e:
            logger.error(f"Error deleting from brute dictionary {name}: {e}")
            return {'code': 500, 'message': str(e)}


@ns.route('/file/create')
class BruteDictionaryFileCreate(Resource):
    @auth
    @ns.expect(file_create_parser)
    def post(self):
        args = file_create_parser.parse_args()
        try:
            data = create_dictionary_file(
                DICT_DIR,
                args.get('name'),
                args.get('content') or '',
            )
            return {'code': 200, 'message': '字典文件创建成功', 'data': data}
        except DictionaryFileError as exc:
            return {'code': 400, 'message': str(exc)}
        except Exception as exc:
            logger.exception("创建弱口令字典文件失败")
            return {'code': 500, 'message': str(exc)}


@ns.route('/file/upload')
class BruteDictionaryFileUpload(Resource):
    @auth
    def post(self):
        uploaded = request.files.get('file')
        if not uploaded or not uploaded.filename:
            return {'code': 400, 'message': '请选择要上传的.txt字典文件'}
        try:
            data = create_dictionary_from_upload(
                DICT_DIR,
                uploaded.filename,
                uploaded.stream,
            )
            return {'code': 200, 'message': '字典文件上传成功', 'data': data}
        except DictionaryFileError as exc:
            return {'code': 400, 'message': str(exc)}
        except Exception as exc:
            logger.exception("上传弱口令字典文件失败")
            return {'code': 500, 'message': str(exc)}


@ns.route('/file/rename')
class BruteDictionaryFileRename(Resource):
    @auth
    @ns.expect(file_rename_parser)
    def post(self):
        args = file_rename_parser.parse_args()
        old_name = args.get('old_name')
        if old_name in BUILTIN_DICT_NAMES:
            return {'code': 400, 'message': '内置弱口令字典不允许重命名'}
        try:
            data = rename_dictionary_file(DICT_DIR, old_name, args.get('new_name'))
            return {'code': 200, 'message': '字典文件重命名成功', 'data': data}
        except DictionaryFileError as exc:
            return {'code': 400, 'message': str(exc)}
        except Exception as exc:
            logger.exception("重命名弱口令字典文件失败")
            return {'code': 500, 'message': str(exc)}


@ns.route('/file/delete')
class BruteDictionaryFileDelete(Resource):
    @auth
    @ns.expect(file_delete_parser)
    def post(self):
        args = file_delete_parser.parse_args()
        name = args.get('name')
        if name in BUILTIN_DICT_NAMES:
            return {'code': 400, 'message': '内置弱口令字典不允许删除'}
        try:
            data = delete_dictionary_file(DICT_DIR, name)
            return {'code': 200, 'message': '字典文件删除成功', 'data': data}
        except DictionaryFileError as exc:
            return {'code': 400, 'message': str(exc)}
        except Exception as exc:
            logger.exception("删除弱口令字典文件失败")
            return {'code': 500, 'message': str(exc)}
