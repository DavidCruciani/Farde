from threading import Lock
from time import monotonic

from flask import abort, current_app, request
from werkzeug.exceptions import TooManyRequests


DEFAULT_LIMITS = {
    # Seconds per window, requests per client, requests across all clients.
    "login": (60, 10, 60),
    "password_change": (60, 10, 60),
    "signup": (60, 10, 30),
    "auth_form": (60, 30, 180),
}

POST_LIMITS = {
    "account.login": "login",
    "account.edit_user": "password_change",
    "account.setup": "signup",
    "account.activate": "signup",
}


class AccountRateLimiter:
    def __init__(self):
        self.lock = Lock()
        self.windows = {}

    def retry_after(self, name, client):
        seconds, per_client, total = current_app.config["ACCOUNT_RATE_LIMITS"][name]
        with self.lock:
            now = int(monotonic())
            start = now - now % seconds
            previous_start, counts, used = self.windows.get(name, (None, {}, 0))
            if previous_start != start:
                counts, used = {}, 0

            count = counts.get(client, 0)
            if used >= total or count >= per_client:
                return start + seconds - now

            counts[client] = count + 1
            self.windows[name] = (start, counts, used + 1)
            return None


def init_account_limits(app):
    app.config["ACCOUNT_RATE_LIMITS"] = {
        **DEFAULT_LIMITS, **app.config.get("ACCOUNT_RATE_LIMITS", {})
    }
    app.config.setdefault("ACCOUNT_FORM_MAX_BYTES", 16 * 1024)
    limiter = app.extensions["account_rate_limiter"] = AccountRateLimiter()

    @app.before_request
    def limit_account_requests():
        if request.endpoint not in POST_LIMITS:
            return

        if request.method == "POST":
            group = POST_LIMITS[request.endpoint]
            max_bytes = current_app.config["ACCOUNT_FORM_MAX_BYTES"]
            if request.content_length is not None and request.content_length > max_bytes:
                abort(413)
            if request.max_content_length is not None:
                max_bytes = min(max_bytes, request.max_content_length)
            request.max_content_length = max_bytes
        elif request.method in {"GET", "HEAD"}:
            group = "auth_form"
        else:
            return

        retry_after = limiter.retry_after(group, request.remote_addr)
        if retry_after is not None:
            raise TooManyRequests(retry_after=retry_after)
