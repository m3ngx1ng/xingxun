import sys
import os
import secrets
sys.path.insert(0, os.path.abspath('.'))

from app.utils.conn import conn_db
from app.utils.auth_security import hash_password

username = os.getenv("XINGXUN_ADMIN_USERNAME", "admin").strip() or "admin"
password = os.getenv("XINGXUN_ADMIN_PASSWORD", "").strip()
if not password:
    password = secrets.token_urlsafe(18)

db_user = conn_db('user')
query = {"username": username}
if not db_user.find_one(query):
    db_user.insert_one({"username": username, "password": hash_password(password)})
    print("✅ 管理员账号已创建")
    print("⚠️ 首次登录账号：{}".format(username))
    print("⚠️ 首次登录密码：{}".format(password))
    print("⚠️ 请登录后立即修改密码")
else:
    print("ℹ️ 管理员账号已存在，跳过密码重置")
