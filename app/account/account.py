import hashlib
import secrets
from datetime import timedelta
from ipaddress import ip_address
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy.exc import IntegrityError

from .. import db, revisions
from ..models import Document, User, now, uid

account_blueprint = Blueprint("account", __name__)


def sign_in(user):
    session.clear()
    login_user(user)
    session.permanent = True


def input_email():
    try:
        return validate_email(request.form.get("email", ""), check_deliverability=False).normalized.casefold()
    except EmailNotValidError:
        raise ValueError("Enter a valid email address.") from None


def input_name():
    name = request.form.get("name", "").strip()
    if not 1 <= len(name) <= 80:
        raise ValueError("Enter your name (up to 80 characters).")
    return name


def password():
    value = request.form.get("password", "")
    if not 12 <= len(value) <= 256:
        raise ValueError("Use a password of 12 to 256 characters.")
    return value


@account_blueprint.route("/setup", methods=["GET", "POST"])
def setup():
    if User.query.first():
        return redirect(url_for("account.login"))
    if not ip_address(request.remote_addr).is_loopback:
        abort(403, "Run initial setup from the local machine.")
    if request.method == "POST":
        try:
            user = User(id=1, name=input_name(), email=input_email(), admin=True)
            user.set_password(password())
            db.session.add(user)
            guide = None
            if request.form.get("guide"):
                guide = Document(
                    title="Getting started with Farde", owner=user, editor=user,
                    category="Handbook / Guides", tags=["getting-started", "markdown", "how-to"],
                    content=Path(__file__).parents[1].joinpath("guide.md").read_text(),
                )
                db.session.add(guide)
                revisions.record(guide, user)
            db.session.commit()
            sign_in(user)
            return redirect(url_for("wiki.read", doc_id=guide.id) if guide else url_for("wiki.index"))
        except IntegrityError:
            db.session.rollback()
            return redirect(url_for("account.login"))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("auth.html", mode="setup")


@account_blueprint.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("wiki.index"))
    if not User.query.first():
        return redirect(url_for("account.setup"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().casefold()
        user = User.query.filter_by(email=email, enabled=True).first()
        if user and user.verify_password(request.form.get("password", "")):
            sign_in(user)
            target = request.args.get("next", "")
            pages = ("/documents/", "/?", "/new", "/import", "/export", "/account/profile", "/account/members")
            if target.startswith(pages) and "\\" not in target and not any(c in target for c in "\r\n"):
                return redirect(target)
            return redirect(url_for("wiki.index"))
        flash("Invalid email or password.", "error")
    return render_template("auth.html", mode="login")


@account_blueprint.post("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("account.login"))


@account_blueprint.route("/profile", methods=["GET", "POST"])
@login_required
def edit_user():
    if request.method == "POST":
        try:
            if not current_user.verify_password(request.form.get("current", "")):
                raise ValueError("Check your current password.")
            name = input_name()
            if request.form.get("password"):
                current_user.set_password(password())
            current_user.name = name
            db.session.commit()
            sign_in(current_user._get_current_object())
            flash("Profile updated.", "success")
            return redirect(url_for("account.edit_user"))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("profile.html")


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


@account_blueprint.route("/members", methods=["GET", "POST"])
@login_required
def members():
    if not current_user.admin:
        abort(403)
    invite = None
    if request.method == "POST":
        try:
            email = input_email()
            user = User.query.filter_by(email=email).first()
            if request.form.get("action") == "toggle":
                if not user or user.admin:
                    abort(403)
                user.enabled = not user.enabled
                user.session_id = uid()
                user.invite_hash = user.invite_expires = None
                db.session.commit()
                return redirect(url_for("account.members"))
            if user and (user.password_hash or not user.enabled):
                raise ValueError("This email is already in use.")
            if not user:
                user = User(email=email, name=email.split("@")[0])
                db.session.add(user)
            token = secrets.token_urlsafe(32)
            user.invite_hash = token_hash(token)
            user.invite_expires = now() + timedelta(days=2)
            db.session.commit()
            scheme = "https" if current_app.config["SESSION_COOKIE_SECURE"] else request.scheme
            invite = url_for("account.activate", token=token, _external=True, _scheme=scheme)
        except ValueError as exc:
            flash(str(exc), "error")
        except IntegrityError:
            db.session.rollback()
            flash("This email is already in use.", "error")
    return render_template("members.html", members=User.query.order_by(User.id).all(), invite=invite)


@account_blueprint.route("/join/<token>", methods=["GET", "POST"])
def activate(token):
    user = User.query.filter_by(invite_hash=token_hash(token), enabled=True).first()
    if not user or user.invite_expires < now():
        abort(410, "This invitation has expired or was already used. Request a new link.")
    if request.method == "POST":
        try:
            name = input_name()
            user.set_password(password())
            user.name = name
            db.session.commit()
            sign_in(user)
            return redirect(url_for("wiki.index"))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("auth.html", mode="join", member=user)
