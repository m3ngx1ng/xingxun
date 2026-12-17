"""单账号登录与会话：个人部署只保留一个管理员账号。

对外仍然用「登录会话 + API 令牌」两种方式鉴权：
- 浏览器登录后写入 HttpOnly 会话 Cookie；
- 自动化调用使用 system_config 中的 API Token。
登录失败按来源 IP 计数锁定，避免公网部署被暴力破解。
"""
import functools
import hashlib
import os
import secrets
from datetime import datetime, timedelta

from flask import request

from app.config import Config
from .auth_security import hash_password, token_digest, verify_password
from .conn import conn_db


SESSION_COOKIE_NAME = "xingxun_session"
MAX_LOGIN_FAILURES = 5
LOGIN_LOCK_SECONDS = 15 * 60
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def _positive_env_int(name, default):
    try:
        value = int(os.getenv(name, str(default)))
        return value if value > 0 else default
    except ValueError:
        return default


SESSION_TTL_SECONDS = _positive_env_int("XINGXUN_SESSION_TTL_SECONDS", 86400)


def _login_attempt_id(client_ip):
    value = client_ip or "unknown"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _is_login_locked(client_ip):
    item = conn_db("login_attempt").find_one(
        {"_id": _login_attempt_id(client_ip)}
    )
    return bool(
        item
        and item.get("locked_until")
        and item["locked_until"] > datetime.utcnow()
    )


def _record_login_failure(username, client_ip):
    collection = conn_db("login_attempt")
    query = {"_id": _login_attempt_id(client_ip)}
    current = collection.find_one(query) or {}
    failure_count = int(current.get("failure_count", 0)) + 1
    update = {
        "username": (username or "").lower(),
        "client_ip": client_ip or "unknown",
        "failure_count": failure_count,
        "updated_at": datetime.utcnow(),
    }
    if failure_count >= MAX_LOGIN_FAILURES:
        update["locked_until"] = datetime.utcnow() + timedelta(
            seconds=LOGIN_LOCK_SECONDS
        )
    collection.update_one(query, {"$set": update}, upsert=True)


def _clear_login_failures(client_ip):
    conn_db("login_attempt").delete_one({"_id": _login_attempt_id(client_ip)})


def _check_password_strength(password):
    text = str(password or "")
    if len(text) < MIN_PASSWORD_LENGTH:
        return "密码至少 {} 位".format(MIN_PASSWORD_LENGTH)
    if len(text) > MAX_PASSWORD_LENGTH:
        return "密码不能超过 {} 位".format(MAX_PASSWORD_LENGTH)
    return ""


def user_login(username=None, password=None, client_ip=None):
    if not username or not password:
        return

    username = username.strip()
    if _is_login_locked(client_ip):
        return

    data = conn_db("user").find_one({"username": username})
    valid = bool(data) and verify_password(password, data.get("password"))

    if not valid:
        _record_login_failure(username, client_ip)
        return

    _clear_login_failures(client_ip)
    token = secrets.token_urlsafe(48)
    expires_at = datetime.utcnow() + timedelta(seconds=SESSION_TTL_SECONDS)
    conn_db("user").update_one(
        {"_id": data["_id"]},
        {"$set": {"token_hash": token_digest(token), "token_expires_at": expires_at},
         "$unset": {"token": ""}},
    )
    return {"username": username, "token": token, "type": "login"}


def user_login_header():
    if not Config.AUTH:
        return True

    token = request.headers.get("Token") or request.cookies.get(
        SESSION_COOKIE_NAME
    )
    if not token:
        return False

    item = {
        "username": "XINGXUN-API",
        "token": Config.API_KEY,
        "type": "api",
    }
    if Config.API_KEY and secrets.compare_digest(token, Config.API_KEY):
        return item

    data = conn_db("user").find_one({"token_hash": token_digest(token)})
    if data:
        expires_at = data.get("token_expires_at")
        if not expires_at or expires_at <= datetime.utcnow():
            conn_db("user").update_one(
                {"_id": data["_id"]},
                {"$unset": {"token_hash": "", "token_expires_at": ""}},
            )
            return False
        item["username"] = data.get("username")
        item["token"] = token
        item["type"] = "login"
        return item

    return False


def user_logout():
    identity = user_login_header()
    if not isinstance(identity, dict) or identity.get("type") != "login":
        return False
    conn_db("user").update_one(
        {"username": identity["username"]},
        {"$unset": {"token": "", "token_hash": "", "token_expires_at": ""}},
    )
    return True


def change_pass(old_password, new_password):
    identity = user_login_header()
    if not isinstance(identity, dict) or identity.get("type") != "login":
        return False, "API Key 不能用于修改管理员密码"

    problem = _check_password_strength(new_password)
    if problem:
        return False, problem

    data = conn_db("user").find_one({"username": identity["username"]})
    if not data:
        return False, "账号不存在"

    if not verify_password(old_password, data.get("password")):
        return False, "旧密码错误"

    conn_db("user").update_one(
        {"_id": data["_id"]},
        {
            "$set": {"password": hash_password(new_password)},
            "$unset": {"token": "", "token_hash": "", "token_expires_at": ""},
        },
    )
    return True, ""


def profile_of(identity):
    """登录后返回给前端的身份信息。"""
    if not isinstance(identity, dict):
        return {"username": "", "type": ""}
    return {
        "username": str(identity.get("username") or ""),
        "type": identity.get("type", ""),
    }


def auth(func):
    ret = {
        "message": "not login",
        "code": 401,
        "data": {},
    }

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if Config.AUTH and not user_login_header():
            return ret, 401
        return func(*args, **kwargs)

    return wrapper
