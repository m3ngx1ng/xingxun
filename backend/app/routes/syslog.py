from flask_restx import Namespace, fields
from app.utils import get_logger, auth
from app import utils
from app.utils.syslog_cleanup import build_syslog_cleanup_query
from . import base_query_fields, XingxunResource
from bson import ObjectId
import re

ns = Namespace('syslog', description="系统与任务日志接口")
logger = get_logger()

# 定义允许前端通过 URL 传入的参数（包含在 reqparse 中校验并提取）
base_search_fields = {
    'task_id': fields.String(required=False, description="任务ID"),
    'level': fields.String(required=False, description="日志级别"),
    'title': fields.String(required=False, description="日志标题"),
    'message': fields.String(required=False, description="日志内容"),
    'scope': fields.String(required=False, description="日志范围：all/global/task"),
    'start_time': fields.String(required=False, description="开始时间"),
    'end_time': fields.String(required=False, description="结束时间"),
    'after_id': fields.String(required=False, description="增量查询起始日志ID"),
}
base_search_fields.update(base_query_fields)

cleanup_fields = ns.model('SyslogCleanup', {
    'scope': fields.String(
        required=True, description='清理范围：all/global/task'
    ),
    'start_time': fields.String(required=True, description='开始时间'),
    'end_time': fields.String(required=True, description='结束时间'),
})


@ns.route('/')
class SyslogList(XingxunResource):
    @auth
    def get(self):
        """
        分页获取系统或任务的日志记录
        """
        # 1. 提取并校验参数
        args = self.parse_args(base_search_fields, location='args')
        
        scope = args.pop('scope', None) or 'all'
        start_time = args.pop('start_time', None)
        end_time = args.pop('end_time', None)
        after_id = args.pop('after_id', None)
        title = args.pop('title', None)
        defaults = self.get_default_field(args)
        query = self.build_db_query(args)

        if title:
            title_query = {'$regex': re.escape(title), '$options': 'i'}
            aliases = utils.get_syslog_title_aliases(title)
            query['$or'] = [
                {'title': title_query},
                {'raw_title': title_query},
                {'module': title_query},
            ]
            if aliases:
                query['$or'].extend([
                    {'title': {'$in': aliases}},
                    {'raw_title': {'$in': aliases}},
                ])

        if scope == 'global' and 'task_id' not in query:
            query['task_id'] = 'global'
        elif scope == 'task' and 'task_id' not in query:
            query['task_id'] = {'$exists': True, '$ne': 'global'}

        if start_time or end_time:
            query['create_time'] = {}
            if start_time:
                query['create_time']['$gte'] = start_time
            if end_time:
                query['create_time']['$lte'] = end_time

        if after_id:
            try:
                query['_id'] = {'$gt': ObjectId(after_id)}
            except Exception:
                return {
                    'code': 400, 'message': 'after_id不是有效的日志ID',
                    'items': [], 'total': 0,
                }

        page = defaults.get('page', 1)
        size = defaults.get('size', 10)
        order = defaults.get('order', [('_id', -1)])
        collection = utils.conn_db('syslog')
        cursor = (
            collection.find(query, {'created_at': 0})
            .sort(order)
            .skip(size * (page - 1))
            .limit(size)
        )
        items = self.build_return_items(cursor)
        for item in items:
            utils.format_syslog_item(item)

        return {
            'page': page, 'size': size,
            'total': collection.count_documents(query),
            'items': items, 'query': {}, 'code': 200,
        }


@ns.route('/cleanup/preview')
class SyslogCleanupPreview(XingxunResource):
    @auth
    @ns.expect(cleanup_fields)
    def post(self):
        """预览指定时间段内将被清理的页面日志数量。"""
        args = self.parse_args(cleanup_fields)
        try:
            query = build_syslog_cleanup_query(
                args.get('scope'), args.get('start_time'), args.get('end_time')
            )
        except ValueError as exc:
            return {'code': 400, 'message': str(exc), 'data': {}}
        count = utils.conn_db('syslog').count_documents(query)
        return {'code': 200, 'message': '查询成功', 'data': {'count': count}}


@ns.route('/cleanup')
class SyslogCleanup(XingxunResource):
    @auth
    @ns.expect(cleanup_fields)
    def post(self):
        """手动清理指定时间段内的页面日志。"""
        args = self.parse_args(cleanup_fields)
        scope = args.get('scope')
        start_time = args.get('start_time')
        end_time = args.get('end_time')
        try:
            query = build_syslog_cleanup_query(scope, start_time, end_time)
        except ValueError as exc:
            return {'code': 400, 'message': str(exc), 'data': {}}

        result = utils.conn_db('syslog').delete_many(query)
        deleted_count = int(result.deleted_count)
        logger.warning(
            '管理员手动清理页面日志：范围=%s，时间=%s 至 %s，删除=%s条',
            scope, start_time, end_time, deleted_count,
            extra={
                'log_title': '日志清理',
                'important': True,
                'log_category': 'system',
            },
        )
        return {
            'code': 200, 'message': '日志清理完成',
            'data': {'deleted_count': deleted_count},
        }
