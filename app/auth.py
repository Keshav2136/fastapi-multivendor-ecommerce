"""Optional API-key / JWT auth, disabled by default.

Nothing is enforced unless one of these env vars is set:

- ``API_KEY``: a shared secret. Clients send it as ``X-API-Key: <key>``
  or ``Authorization: Bearer <key>``; browsers can paste it into the
  login form at ``/auth/login`` (sets an HttpOnly cookie).
- ``JWT_SECRET``: HS256 signing secret. Clients send
  ``Authorization: Bearer <jwt>``; the signature, ``exp`` and ``nbf``
  are verified with the stdlib only (no extra dependency). Optionally
  pin ``JWT_AUDIENCE`` and/or ``JWT_ISSUER``. This accepts tokens from
  any HS256 issuer -- e.g. Supabase Auth with its legacy JWT secret
  (audience ``authenticated``). Tokens signed with asymmetric keys
  (RS256/ES256) are not accepted.

When enabled, everything except ``GET /healthz`` requires auth: API
clients get ``401`` JSON, browser pages (``/``, ``/web/...``) get a
login form. This is a starter-grade shared-key gate, not user
accounts: there is no sign-up, no per-user identity and no revocation
list. Never commit a real key/secret; set them in the environment.
"""
import base64
import hashlib
import hmac
import json
import os
import time
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, quote, unquote

COOKIE_NAME = "auth_token"
_EXEMPT_PATHS = {"/healthz"}


def auth_enabled(environ=None):
    environ = os.environ if environ is None else environ
    return bool(environ.get("API_KEY") or environ.get("JWT_SECRET"))


def _b64decode(segment):
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def verify_jwt(token, secret, audience=None, issuer=None, now=None):
    """Return the payload dict for a valid HS256 JWT, else None."""
    if not token or not secret:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, signature_b64 = parts
    try:
        header = json.loads(_b64decode(header_b64))
        payload = json.loads(_b64decode(payload_b64))
        signature = _b64decode(signature_b64)
    except Exception:
        return None
    if not isinstance(header, dict) or header.get("alg") != "HS256":
        return None
    if not isinstance(payload, dict):
        return None
    expected = hmac.new(
        secret.encode(), f"{header_b64}.{payload_b64}".encode(),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(expected, signature):
        return None
    now = int(time.time()) if now is None else now
    if payload.get("exp") is not None and now >= int(payload["exp"]):
        return None
    if payload.get("nbf") is not None and now < int(payload["nbf"]):
        return None
    if audience:
        aud = payload.get("aud")
        audiences = aud if isinstance(aud, list) else [aud]
        if audience not in audiences:
            return None
    if issuer and payload.get("iss") != issuer:
        return None
    return payload


def token_is_valid(token, environ=None):
    """True if token is the API key or a JWT valid under JWT_SECRET."""
    environ = os.environ if environ is None else environ
    if not token:
        return False
    api_key = environ.get("API_KEY") or ""
    if api_key and hmac.compare_digest(token, api_key):
        return True
    return verify_jwt(
        token, environ.get("JWT_SECRET") or "",
        audience=environ.get("JWT_AUDIENCE") or None,
        issuer=environ.get("JWT_ISSUER") or None,
    ) is not None


def _candidate_tokens(headers):
    tokens = []
    if headers.get("x-api-key"):
        tokens.append(headers["x-api-key"].strip())
    authorization = headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        tokens.append(authorization[7:].strip())
    cookie = SimpleCookie()
    try:
        cookie.load(headers.get("cookie", ""))
    except Exception:
        cookie = SimpleCookie()
    if COOKIE_NAME in cookie:
        tokens.append(unquote(cookie[COOKIE_NAME].value))
    return tokens


def _login_page(error=""):
    message = f'<p style="color:#a11">{error}</p>' if error else ""
    return (
        "<!doctype html><html><head><meta charset=utf-8>"
        "<title>Login</title></head>"
        '<body style="font-family:system-ui,sans-serif;margin:3rem auto;'
        'max-width:22rem;padding:0 1rem"><h1>Login</h1>'
        f"{message}"
        '<form method="post" action="/auth/login">'
        '<label>API key or JWT<br>'
        '<input type="password" name="token" required '
        'style="width:100%;padding:.5rem"></label>'
        '<p><button type="submit" style="padding:.5rem 1rem">'
        "Log in</button></p></form></body></html>"
    ).encode()


async def _send(send, status, body, content_type, extra_headers=()):
    headers = [(b"content-type", content_type.encode()),
               (b"content-length", str(len(body)).encode())]
    headers += [(k.encode(), v.encode()) for k, v in extra_headers]
    await send({"type": "http.response.start", "status": status,
                "headers": headers})
    await send({"type": "http.response.body", "body": body})


class OptionalAuthMiddleware:
    """Pure-ASGI middleware; a no-op unless API_KEY/JWT_SECRET is set."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not auth_enabled():
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}

        if path in _EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        if path == "/auth/login":
            if method == "GET":
                await _send(send, 200, _login_page(), "text/html")
                return
            if method == "POST":
                body = b""
                while True:
                    message = await receive()
                    body += message.get("body", b"")
                    if not message.get("more_body"):
                        break
                form = parse_qs(body.decode("utf-8", "replace"))
                token = (form.get("token") or [""])[0].strip()
                if token_is_valid(token):
                    secure = "; Secure" if scope.get("scheme") == "https" else ""
                    cookie = (
                        f"{COOKIE_NAME}={quote(token, safe='-._~')}; "
                        f"Path=/; HttpOnly; SameSite=Lax; Max-Age=43200{secure}"
                    )
                    await _send(send, 303, b"", "text/html",
                                [("location", "/"),
                                 ("set-cookie", cookie)])
                else:
                    await _send(send, 401,
                                _login_page("Invalid API key or JWT."),
                                "text/html")
                return

        if any(token_is_valid(t) for t in _candidate_tokens(headers)):
            await self.app(scope, receive, send)
            return

        if path == "/" or path.startswith("/web/"):
            await _send(send, 401, _login_page(), "text/html")
        else:
            await _send(
                send, 401,
                json.dumps({"detail": "unauthorized: send X-API-Key or "
                            "Authorization: Bearer <api-key-or-jwt>"}
                           ).encode(),
                "application/json",
                [("www-authenticate", "Bearer")],
            )
