from bson import ObjectId
from flask_restx import Resource, Api, reqparse, fields, Namespace
from app.utils import get_logger, auth
from app.modules import ErrorMsg
from app import utils
from . import base_query_fields, XingxunResource, get_xingxun_parser

ns = Namespace('url', description="URL信息")

logger = get_logger()

base_search_fields = {
    'fld': fields.String(required=False, description="IP"),
    'site': fields.String(description="域名"),
    'url': fields.String(required=False, description="URL"),
    'content_length': fields.Integer(description="body 长度"),
    'content_length__gt': fields.Integer(description="body 长度大于"),
    'content_length__lt': fields.Integer(description="body 长度小于"),
    'status_code': fields.Integer(description="状态码"),
    'title': fields.String(description="标题"),
    'source': fields.String(description="来源"),
    'fetch_failed': fields.Boolean(description="页面抓取是否失败"),
    "task_id": fields.String(description="任务ID")
}

base_search_fields.update(base_query_fields)


@ns.route('/')
class XingxunUrl(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        URL信息查询
        """
        args = self.parser.parse_args()
        if not args.get("order"):
            args["order"] = "fetch_failed,+url"
        data = self.build_data(args=args, collection='url')

        return data


@ns.route('/export/')
class XingxunUrlExport(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        URL 导出
        """
        args = self.parser.parse_args()
        if not args.get("order"):
            args["order"] = "fetch_failed,+url"
        response = self.send_export_file(args=args, _type="url")

        return response


delete_url_fields = ns.model('deleteUrlFields', {
    '_id': fields.List(fields.String(required=True, description="URL _id"))
})


@ns.route('/delete/')
class DeleteXingxunUrl(XingxunResource):
    @auth
    @ns.expect(delete_url_fields)
    def post(self):
        """删除URL信息"""
        args = self.parse_args(delete_url_fields)
        id_list = args.pop('_id', [])
        for _id in id_list:
            utils.conn_db('url').delete_one({'_id': ObjectId(_id)})

        return utils.build_ret(ErrorMsg.Success, {'_id': id_list})
