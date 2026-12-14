import hmac

from fastapi import Request, Response

SESSION_COOKIE = "vt_session"
OPEN_PATHS = frozenset({"/api/health", "/api/login", "/api/logout"})
LOGIN_REQUIRED_MESSAGE = "Нужно войти"


def session_value(login: str, key: str) -> str:
    return hmac.new(key.encode(), login.encode(), "sha256").hexdigest()


def is_allowed(path: str, cookie: str | None, login: str, key: str) -> bool:
    if not login or not path.startswith("/api") or path in OPEN_PATHS:
        return True
    return cookie is not None and hmac.compare_digest(cookie, session_value(login, key))


def is_https(request: Request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"


def set_session(response: Response, request: Request, login: str, key: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_value(login, key),
        httponly=True,
        samesite="lax",
        secure=is_https(request),
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE)
