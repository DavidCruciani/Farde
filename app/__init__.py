"""Application factory adapted from the P'tit Crolle Flask template."""
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import LoginManager
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from sqlalchemy import event
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException, Conflict

from config import Config, setting

db = SQLAlchemy()
csrf = CSRFProtect()
login_manager = LoginManager()


def instance_key(folder):
    path = folder / "secret.key"
    if not path.exists():
        # Publish a complete key atomically, even with multiple WSGI workers.
        tmp = path.with_suffix("." + secrets.token_hex(8))
        tmp.write_bytes(secrets.token_bytes(32))
        tmp.chmod(0o600)
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        finally:
            tmp.unlink()
    return path.read_bytes()


def configure_sqlite(connection, _):
    connection.execute("PRAGMA foreign_keys = ON")
    connection.create_function("fold", 1, str.casefold, deterministic=True)


def create_app(settings=None):
    app = Flask(__name__, instance_path=setting("INSTANCE"))
    folder = Path(app.instance_path)
    app.config.from_object(Config)
    # Keep existing libraries and their signed-in sessions in place.
    if (folder / "folio.sqlite").is_file() and not (folder / "farde.sqlite").exists():
        app.config.update(SQLALCHEMY_DATABASE_URI="sqlite:///folio.sqlite", SESSION_COOKIE_NAME="folio_session")
    app.config.update(settings or {})
    if not app.config["SECRET_KEY"]:
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
        app.config["SECRET_KEY"] = instance_key(folder)

    from .account.rate_limit import init_account_limits
    from .account.account import account_blueprint
    from .wiki import wiki, navigation
    from .image_store import migrate_images, organize_images, purge_history_images
    from .images import images
    from .photos import photos
    from .revisions import initialize_history

    init_account_limits(app)
    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    app.register_blueprint(account_blueprint, url_prefix="/account")
    app.register_blueprint(wiki)
    app.register_blueprint(images)
    app.register_blueprint(photos)
    app.context_processor(navigation)
    with app.app_context():
        event.listen(db.engine, "connect", configure_sqlite)
        db.create_all()
        migrate_images()
        initialize_history()
        organize_images()
        purge_history_images()

    @app.before_request
    def clean_image_history():
        if request.endpoint != "static":
            purge_history_images()

    @login_manager.unauthorized_handler
    def unauthorized():
        if request.method != "GET" or request.blueprint in {"images", "photos"}:
            return jsonify(error="Please sign in again."), 401
        return redirect(url_for("account.login", next=request.full_path.rstrip("?")))

    @app.after_request
    def headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "private, no-store"
        response.headers.update({
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Content-Security-Policy": (
                "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                "base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'self'"
            ),
        })
        return response

    @app.errorhandler(StaleDataError)
    def version_conflict(_):
        db.session.rollback()
        return http_error(Conflict("This document changed. Copy your edits before reloading."))

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.is_json or request.blueprint in {"images", "photos"}:
            return jsonify(error=error.description), error.code
        return render_template("error.html", error=error), error.code

    @app.template_filter("relative")
    def relative(stamp):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        seconds = max(0, (now - stamp).total_seconds())
        if seconds < 60:
            return "just now"
        for interval, label, limit in ((60, "minute", 60), (3600, "hour", 24), (86400, "day", 7)):
            value = int(seconds / interval)
            if value < limit:
                return f"{value} {label}{'s' if value != 1 else ''} ago"
        return stamp.strftime("%b %d, %Y")

    @app.template_filter("color")
    def color(tag):
        return sum(map(ord, tag.casefold())) % 6

    return app
