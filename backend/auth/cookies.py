from starlette.requests import Request


def secure_cookie(request: Request) -> bool:
    """Decide cookie security from the browser-facing origin.

    The frontend proxy may carry a forwarded HTTPS header while the browser is
    actually using local HTTP. Trusting that header makes browsers reject the
    session cookie after an otherwise successful login.
    """
    origin = request.headers.get("Origin", "").lower()
    return request.url.scheme == "https" or origin.startswith("https://")

