from flask import make_response, request
from flask_restx import fields, Namespace
from app.utils import get_logger
from app import utils
from . import  XingxunResource
from app import modules

ns = Namespace('user', description="管理员登录认证")

logger = get_logger()



login_fields = ns.model('LoginXingxun', {
    'username': fields.String(required=True, description="用户名"),
    'password': fields.String(required=True, description="密码"),
})


@ns.route('/login')
class LoginXingxun(XingxunResource):

    @ns.expect(login_fields)
    def post(self):
        """
        用户登录
        """
        args = self.parse_args(login_fields)
        data = utils.user_login(client_ip=request.remote_addr, **args)
        if not data:
            return build_data(None)

        token = data.pop("token")
        response = make_response(build_data(data))
        response.set_cookie(
            utils.SESSION_COOKIE_NAME,
            token,
            max_age=utils.SESSION_TTL_SECONDS,
            httponly=True,
            secure=request.is_secure,
            samesite="Strict",
            path="/",
        )
        return response




@ns.route('/logout')
class LogoutXingxun(XingxunResource):
    @utils.auth
    def post(self):
        """
        用户退出
        """
        utils.user_logout()
        response = make_response(build_data({"logout": True}))
        response.delete_cookie(utils.SESSION_COOKIE_NAME, path="/")
        return response


change_pass_fields = ns.model('ChangePassXingxun', {
    'old_password': fields.String(required=True, description="旧密码"),
    'new_password': fields.String(required=True, description="新密码"),
    'check_password': fields.String(required=True, description="确认密码"),
})


@ns.route('/change_pass')
class ChangePassXingxun(XingxunResource):
    @utils.auth
    @ns.expect(change_pass_fields)
    def post(self):
        """
        密码修改
        """
        args = self.parse_args(change_pass_fields)
        ret = {
            "message": "success",
            "code": 200,
            "data": {}
        }
        if args["new_password"] != args["check_password"]:
            ret["code"] = 301
            ret["message"] = "新密码和确定密码不一致"
            return ret

        if not args["new_password"]:
            ret["code"] = 302
            ret["message"] = "新密码不能为空"
            return ret

        success, message = utils.change_pass(args["old_password"], args["new_password"])
        if success:
            response = make_response(ret)
            response.delete_cookie(utils.SESSION_COOKIE_NAME, path="/")
            return response
        else:
            ret["message"] = message
            ret["code"] = 303

        return ret


def build_data(data):
    ret = {
        "message": "success",
        "code": 200,
        "data": {}
    }

    if data:
        ret["data"] = data
    else:
        ret["code"] = 401

    return ret


def _ret(data=None, message="success"):
    return {"message": message, "code": 200, "data": data if data is not None else {}}


@ns.route('/profile')
class UserProfile(XingxunResource):
    @utils.auth
    def get(self):
        """当前登录身份，前端据此展示账号信息。"""
        identity = utils.user_login_header()
        return _ret(utils.profile_of(identity))

