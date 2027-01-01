from datetime import datetime, timezone
from uuid import uuid4

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from . import db, login_manager


def uid():
    return uuid4().hex


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@login_manager.user_loader
def load_user(session_id):
    return User.query.filter_by(session_id=session_id, enabled=True).first()


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(254), unique=True, nullable=False)
    password_hash = db.Column(db.String(256))
    session_id = db.Column(db.String(32), default=uid, unique=True, nullable=False)
    admin = db.Column(db.Boolean, default=False, nullable=False)
    enabled = db.Column(db.Boolean, default=True, nullable=False)
    invite_hash = db.Column(db.String(64), unique=True)
    invite_expires = db.Column(db.DateTime)
    version = db.Column(db.Integer, nullable=False)
    __mapper_args__ = {"version_id_col": version}

    def get_id(self):
        return self.session_id

    @property
    def initials(self):
        return "".join(part[0] for part in self.name.split()[:2]).upper()

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        self.session_id = uid()
        self.invite_hash = self.invite_expires = None

    def verify_password(self, password):
        return self.password_hash and check_password_hash(self.password_hash, password)


class Document(db.Model):
    id = db.Column(db.String(32), primary_key=True, default=uid)
    owner_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    owner = db.relationship(User, foreign_keys=[owner_id], lazy="joined")
    editor_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    editor = db.relationship(User, foreign_keys=[editor_id], lazy="joined")
    title = db.Column(db.String(180), nullable=False)
    content = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(240), default="", nullable=False)
    tags = db.Column(db.JSON, default=list, nullable=False)
    shared = db.Column(db.Boolean, default=False, nullable=False, index=True)
    locked = db.Column(db.Boolean, default=False, nullable=False)
    updated = db.Column(db.DateTime, default=now, nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    __mapper_args__ = {"version_id_col": version}

    @classmethod
    def visible(cls, user_id):
        return cls.query.filter((cls.owner_id == user_id) | cls.shared.is_(True))


class Revision(db.Model):
    document_id = db.Column(db.ForeignKey("document.id", ondelete="CASCADE"), primary_key=True)
    version = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    actor_name = db.Column(db.String(80), nullable=False)
    saved_at = db.Column(db.DateTime, nullable=False)
    action = db.Column(db.String(16), nullable=False)
    changes = db.Column(db.JSON, nullable=False)
    restored_from = db.Column(db.Integer)
    title = db.Column(db.String(180), nullable=False)
    content = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(240), nullable=False)
    tags = db.Column(db.JSON, nullable=False)
    shared = db.Column(db.Boolean, nullable=False)
    locked = db.Column(db.Boolean, nullable=False)
    image_ids = db.Column(db.JSON, nullable=False)

    @classmethod
    def visible(cls, doc_id, user_id):
        """Non-owners need both the live document and the snapshot to be shared."""
        return cls.query.join(Document, Document.id == cls.document_id).filter(
            cls.document_id == doc_id,
            (Document.owner_id == user_id) | (Document.shared.is_(True) & cls.shared.is_(True)),
        )


class Star(db.Model):
    user_id = db.Column(db.ForeignKey("user.id"), primary_key=True)
    document_id = db.Column(db.ForeignKey("document.id", ondelete="CASCADE"), primary_key=True)


class Image(db.Model):
    id = db.Column(db.String(32), primary_key=True, default=uid)
    uploader_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    document_id = db.Column(db.ForeignKey("document.id", ondelete="CASCADE"), index=True)
    created = db.Column(db.DateTime, default=now, nullable=False)
    mime = db.Column(db.String(16), nullable=False)
    archived_at = db.Column(db.DateTime, index=True)
    version = db.Column(db.Integer, nullable=False)
    __mapper_args__ = {"version_id_col": version}


class PhotoTransfer(db.Model):
    id = db.Column(db.String(32), primary_key=True, default=uid)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False, index=True)
    expires = db.Column(db.DateTime, nullable=False, index=True)
    images = db.relationship("PhotoTransferImage", order_by="PhotoTransferImage.position", passive_deletes=True)


class PhotoTransferImage(db.Model):
    transfer_id = db.Column(db.ForeignKey("photo_transfer.id", ondelete="CASCADE"), primary_key=True)
    position = db.Column(db.Integer, primary_key=True)
    image_id = db.Column(db.ForeignKey("image.id", ondelete="CASCADE"), nullable=False)
