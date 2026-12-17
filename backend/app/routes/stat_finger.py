import re

from bson import ObjectId
from flask_restx import fields, Namespace
from app.utils import get_logger, auth
from . import base_query_fields, XingxunResource, get_xingxun_parser
from app import utils
from app.modules import ErrorMsg

ns = Namespace('stat_finger', description="指纹统计信息")

logger = get_logger()

base_search_fields = {
    'name': fields.String(required=False, description="指纹名称"),  # 字段名没搞好
    "task_id": fields.String(description="任务 ID"),
    "cnt": fields.Integer(description="数目"),
}

base_search_fields.update(base_query_fields)


def build_global_finger_stats(name="", page=1, size=10, include_sites=False):
    """按全局唯一站点聚合指纹，排除任务结果与资产组副本造成的重复。"""
    page = max(1, int(page or 1))
    size = max(1, min(int(size or 10), 100000))
    finger_name_match = {"$type": "string", "$ne": ""}
    finger_match = {
        "finger.name": finger_name_match,
        "site": {"$type": "string", "$ne": ""},
    }
    if name:
        finger_name_match.update({
            "$regex": re.escape(str(name)),
            "$options": "i",
        })

    projection = {
        "_id": 1,
        "name": 1,
        "cnt": {"$size": "$sites"},
    }
    if include_sites:
        projection["_export_related_sites"] = "$sites"

    pipeline = [
        {"$unwind": "$finger"},
        {"$match": finger_match},
        {"$sort": {"_id": -1}},
        {"$group": {
            "_id": {
                "finger": {"$toLower": "$finger.name"},
                "site": "$site",
            },
            "name": {"$first": "$finger.name"},
            "title": {"$first": "$title"},
            "status": {"$first": "$status"},
        }},
        {"$group": {
            "_id": "$_id.finger",
            "name": {"$first": "$name"},
            "sites": {"$addToSet": {
                "site": "$_id.site",
                "title": "$title",
                "status": "$status",
            }},
        }},
        {"$project": projection},
        {"$sort": {"cnt": -1, "name": 1}},
        {"$facet": {
            "items": [
                {"$skip": size * (page - 1)},
                {"$limit": size},
            ],
            "meta": [{"$count": "total"}],
        }},
    ]
    result = list(utils.conn_db("site").aggregate(pipeline, allowDiskUse=True))
    data = result[0] if result else {"items": [], "meta": []}
    total = data["meta"][0]["total"] if data.get("meta") else 0
    items = data.get("items", [])
    if include_sites:
        for item in items:
            item["_export_related_sites"] = [
                "{} | {} | {}".format(
                    site.get("site") or "-",
                    site.get("title") or "-",
                    site.get("status") if site.get("status") is not None else "-",
                )
                for site in item.get("_export_related_sites", [])
            ]
    return items, total


@ns.route('/')
class XingxunStatFingerprint(XingxunResource):
    parser = get_xingxun_parser(base_search_fields, location='args')

    @auth
    @ns.expect(parser)
    def get(self):
        """
        指纹统计信息查询
        """
        args = self.parser.parse_args()
        if not args.get("task_id"):
            page = args.get("page") or 1
            size = args.get("size") or 10
            items, total = build_global_finger_stats(
                name=args.get("name") or "",
                page=page,
                size=size,
            )
            return {
                "code": 200,
                "page": page,
                "size": size,
                "total": total,
                "items": items,
            }
        data = self.build_data(args=args, collection='stat_finger')

        return data


delete_stat_finger_fields = ns.model('deleteStatFingerFields', {
    '_id': fields.List(fields.String(required=True, description="指纹统计 _id"))
})


@ns.route('/delete/')
class DeleteXingxunStatFingerprint(XingxunResource):
    @auth
    @ns.expect(delete_stat_finger_fields)
    def post(self):
        args = self.parse_args(delete_stat_finger_fields)
        id_list = args.pop('_id', [])
        for _id in id_list:
            utils.conn_db('stat_finger').delete_one({'_id': ObjectId(_id)})
        return utils.build_ret(ErrorMsg.Success, {'_id': id_list})
