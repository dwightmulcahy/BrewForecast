"""HTTP Basic authentication for a single brewery operator."""
import base64
import binascii
import hmac


def authorized(header, username, password):
    try:
        scheme, token = header.split(" ", 1)
        if scheme.lower() != "basic":
            return False
        user, supplied = base64.b64decode(token, validate=True).decode("utf-8").split(":", 1)
    except (ValueError, UnicodeError, binascii.Error):
        return False
    user_ok = hmac.compare_digest(user.encode(), username.encode())
    password_ok = hmac.compare_digest(supplied.encode(), password.encode())
    return user_ok and password_ok
