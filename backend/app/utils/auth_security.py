import base64
import binascii
import hashlib
import hmac
import secrets


PBKDF2_ALGORITHM = "sha256"
PBKDF2_ITERATIONS = 600_000
PASSWORD_SCHEME = "pbkdf2_sha256"


def hash_password(password):
    """使用 PBKDF2-SHA256 生成带随机盐的密码摘要。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        PBKDF2_ALGORITHM,
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS,
    )
    return "$".join([
        PASSWORD_SCHEME,
        str(PBKDF2_ITERATIONS),
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(digest).decode("ascii"),
    ])


def verify_password(password, encoded):
    """校验 PBKDF2 密码摘要；格式异常时直接返回 False。"""
    if not encoded or not encoded.startswith(PASSWORD_SCHEME + "$"):
        return False

    try:
        _, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(digest_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac(
            PBKDF2_ALGORITHM,
            password.encode("utf-8"),
            salt,
            int(iterations),
        )
    except (TypeError, ValueError, OverflowError, binascii.Error):
        return False

    return hmac.compare_digest(actual, expected)


def token_digest(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
