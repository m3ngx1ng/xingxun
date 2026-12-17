from bson import ObjectId
from flask_restx import Resource, Api, reqparse, fields, Namespace
from app.utils import get_logger, auth
from . import base_query_fields, XingxunResource, get_xingxun_parser
from app import utils
from app.modules import ErrorMsg

ns = Namespace('cip', description="C段 ip 统计信息")

logger = get_logger()

base_search_fields = {
    'cidr_ip': fields.String(required=False, description="C段"),
    "task_id": fields.String(description="任务 ID"),
    "ip_count": fields.Integer(description="IP 个数"),
    "domain_count": fields.Integer(description="解析到该 C 段域名个数")
}

base_search_fields.update(base_query_fields)


@ns.route('/')
class XingxunCIPList(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        C 段统计信息查询
        """
        args = self.parser.parse_args()
        data = self.build_data(args=args, collection='cip')

        return data


@ns.route('/export/')
class XingxunCIPExport(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        C 段 IP 导出
        """
        args = self.parser.parse_args()
        response = self.send_export_file(args=args, _type="cip")

        return response


delete_cip_fields = ns.model('deleteCipFields', {
    '_id': fields.List(fields.String(required=True, description="C段信息 _id"))
})


@ns.route('/delete/')
class DeleteXingxunCIP(XingxunResource):
    @auth
    @ns.expect(delete_cip_fields)
    def post(self):
        args = self.parse_args(delete_cip_fields)
        id_list = args.pop('_id', [])
        for _id in id_list:
            utils.conn_db('cip').delete_one({'_id': ObjectId(_id)})
        return utils.build_ret(ErrorMsg.Success, {'_id': id_list})
