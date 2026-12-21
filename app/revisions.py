"""Save and read immutable document snapshots in the document transaction."""
from sqlalchemy import inspect
from sqlalchemy.dialects.sqlite import insert

from . import db
from .images import image_ids, sync_images
from .models import Document, Revision, now


FIELDS = {
    "title": "Title",
    "content": "Markdown",
    "category": "Category",
    "tags": "Tags",
    "shared": "Visibility",
    "locked": "Read-only",
}
RESTORABLE = ("title", "content", "category", "tags")


def snapshot(doc, actor, action, changes, restored_from=None):
    return dict(
        document_id=doc.id, version=doc.version, actor_id=actor.id, actor_name=actor.name,
        saved_at=doc.updated, action=action, changes=changes, restored_from=restored_from,
        image_ids=sorted(image_ids(doc.content)),
        **{field: getattr(doc, field) for field in FIELDS},
    )


def initialize_history():
    """Seed older installations from the last saved copy and editor, once per document."""
    recorded = db.select(Revision.version).where(
        Revision.document_id == Document.id, Revision.version == Document.version
    ).exists()
    missing = Document.query.filter(~recorded).yield_per(32)
    for doc in missing:
        row = snapshot(doc, doc.editor, "baseline", [])
        db.session.execute(insert(Revision).values(**row).on_conflict_do_nothing())
    db.session.commit()


def record(doc, actor, *, restored_from=None):
    """Flush before snapshotting to get SQLAlchemy's checked and incremented version."""
    creating = inspect(doc).pending
    changes = [field for field in FIELDS if inspect(doc).attrs[field].history.has_changes()]
    if creating:
        action, changes = "created", []
    elif restored_from is not None:
        action = "restored"
    elif changes:
        action = "edited"
    else:
        return
    doc.updated, doc.editor_id = now(), actor.id
    db.session.flush()
    row = snapshot(doc, actor, action, changes, restored_from)
    sync_images(doc, actor.id, set(row["image_ids"]))
    db.session.add(Revision(**row))


def display_field(field, value):
    if field == "shared":
        return "Shared" if value else "Private"
    if field == "locked":
        return "Yes" if value else "No"
    if field == "tags":
        return ", ".join(value) or "No tags"
    return value or "Uncategorized"


def metadata_changes(older, newer):
    for field in ("title", "category", "tags", "shared", "locked"):
        before, after = getattr(older, field), getattr(newer, field)
        if before != after:
            yield FIELDS[field], display_field(field, before), display_field(field, after)
