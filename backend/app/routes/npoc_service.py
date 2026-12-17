from bson import ObjectId
from flask_restx import Resource, Api, reqparse, fields, Namespace
from app.utils import get_logger, auth
from . import base_query_fields, XingxunResource, get_xingxun_parser
from app import utils
from app.modules import ErrorMsg

ns = Namespace('npoc_service', description="系统服务(python)信息")

logger = get_logger()

base_search_fields = {
    'scheme': fields.String(description="系统服务名称"),
    'host': fields.String(required=False, description="host"),
    'port': fields.String(description="端口号"),
    'target': fields.String(description="目标"),
    "task_id": fields.String(description="任务ID")
}

base_search_fields.update(base_query_fields)


@ns.route('/')
class NpocService(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        服务信息(python)查询
        """
        args = self.parser.parse_args()
        data = self.build_data(args=args, collection='npoc_service')

        return data


delete_npoc_service_fields = ns.model('deleteNpocServiceFields', {
    '_id': fields.List(fields.String(required=True, description="服务信息 _id"))
})


@ns.route('/delete/')
class DeleteNpocService(XingxunResource):
    @auth
    @ns.expect(delete_npoc_service_fields)
    def post(self):
        args = self.parse_args(delete_npoc_service_fields)
        id_list = args.pop('_id', [])
        for _id in id_list:
            utils.conn_db('npoc_service').delete_one({'_id': ObjectId(_id)})
        return utils.build_ret(ErrorMsg.Success, {'_id': id_list})
