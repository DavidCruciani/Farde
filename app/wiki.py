from collections import Counter
import re

from flask import Blueprint, Response, abort, flash, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert
from werkzeug.utils import secure_filename

from . import db, hedgedoc, revisions
from .archive import export_documents
from .image_store import image_path, organize_images, remove_files
from .images import discard_uploads, revision_images
from .models import Document, Image, Revision, Star

wiki = Blueprint("wiki", __name__)


def visible():
    return Document.visible(current_user.id)


def get_document(doc_id):
    return visible().filter_by(id=doc_id).first_or_404()


def starred_ids():
    return db.select(Star.document_id).where(Star.user_id == current_user.id)


def navigation():
    if not current_user.is_authenticated:
        return {}
    categories, tags, counts, stars = {}, Counter(), Counter(), set()
    rows = visible().with_entities(
        Document.id, Document.shared, Document.category, Document.tags,
        Document.id.in_(starred_ids()),
    ).order_by(func.fold(Document.category))
    for doc_id, shared, category, labels, starred in rows:
        counts["all"] += 1
        counts["shared" if shared else "private"] += 1
        if starred:
            stars.add(doc_id)
        tags.update(labels)
        if category:
            branch, path = categories, []
            for name in category.split(" / "):
                path.append(name)
                node = branch.setdefault(name, {"path": " / ".join(path), "count": 0, "children": {}})
                node["count"] += 1
                branch = node["children"]
        else:
            counts["uncategorized"] += 1
    counts["starred"] = len(stars)
    return dict(counts=counts, categories=categories, labels=dict(sorted(tags.items())), stars=stars)


def snippet(text, term):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"(?m)^(?:#{1,6}|[-*>])\s+", "", text)
    text = " ".join(text.replace("**", "").replace("`", "").split())
    index = text.casefold().find(term.casefold()) if term else 0
    start = max(index - 45, 0)
    return ("…" if start else "") + text[start:start + 175] + ("…" if len(text) > start + 175 else "")


def library_query():
    scope = request.args.get("scope", "all")
    category = request.args.get("category", "")
    tag = request.args.get("tag", "")
    search = request.args.get("q", "").strip()
    field = request.args.get("field", "both")
    sort = request.args.get("sort", "updated")
    query = visible()
    if scope == "private":
        query = query.filter_by(shared=False)
    elif scope == "shared":
        query = query.filter_by(shared=True)
    elif scope == "starred":
        query = query.filter(Document.id.in_(starred_ids()))
    elif scope == "uncategorized":
        query = query.filter_by(category="")
    elif scope != "all":
        abort(404)
    if category:
        query = query.filter(
            (Document.category == category) | Document.category.startswith(category + " / ", autoescape=True)
        )
    if tag:
        labels = func.json_each(Document.tags).table_valued("value")
        query = query.filter(db.select(1).select_from(labels).where(labels.c.value == tag).exists())
    if search:
        title = func.instr(func.fold(Document.title), search.casefold()) > 0
        body = func.instr(func.fold(Document.content), search.casefold()) > 0
        query = query.filter({"title": title, "content": body}.get(field, title | body))
        if field == "both" and sort == "updated":
            query = query.order_by(title.desc())
    query = query.order_by(func.fold(Document.title) if sort == "title" else Document.updated.desc(), Document.id)
    return query, dict(scope=scope, category=category, tag=tag, q=search, field=field, sort=sort)


@wiki.get("/")
@login_required
def index():
    query, filters = library_query()
    page = query.paginate(per_page=24, error_out=False)
    return render_template(
        "index.html", page=page, **filters, search=filters["q"], snippet=snippet,
        page_url=lambda n: url_for("wiki.index", **filters, page=n),
        export_url=url_for("wiki.export", **{k: v for k, v in filters.items() if v}),
    )


@wiki.get("/documents/<doc_id>")
@login_required
def read(doc_id):
    doc = get_document(doc_id)
    return render_template("read.html", doc=doc, category=doc.category, owner=doc.owner_id == current_user.id)


@wiki.get("/documents/<doc_id>/markdown")
@login_required
def download(doc_id):
    doc = get_document(doc_id)
    name = secure_filename(doc.title) or "document"
    return Response(doc.content, mimetype="text/markdown", headers={
        "Content-Disposition": f'attachment; filename="{name}.md"'
    })


@wiki.get("/new")
@wiki.get("/documents/<doc_id>/edit")
@login_required
def edit(doc_id=None):
    doc = get_document(doc_id) if doc_id else None
    if doc and doc.locked:
        abort(423, "This document is read-only. Its owner can unlock it.")
    return render_template(
        "edit.html", doc=doc, owner=not doc or doc.owner_id == current_user.id,
        category=doc.category if doc else request.args.get("category", ""),
    )


def parse_body():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, "Expected document data.")
    return data


def check_version(doc, data):
    if data.get("version") != doc.version:
        abort(409, "Someone changed this document. Copy your edits before reloading.")


def parse_category(value):
    if not isinstance(value, str):
        abort(400, "Enter a category name.")
    if not value.strip():
        return ""
    parts = [s.strip() for s in value.split("/")]
    path = " / ".join(parts)
    if len(parts) > 10 or len(path) > 240 or not all(0 < len(s) <= 64 for s in parts):
        abort(400, "Enter up to 10 folder names of 1–64 characters separated by / (240 characters total).")
    return path


def parse_tags(values):
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        abort(400, "Expected a list of tags.")
    tags = list(dict.fromkeys(v.strip().casefold() for v in values if v.strip()))
    if len(tags) > 20 or any(len(v) > 40 or "\n" in v for v in tags):
        abort(400, "Use up to 20 tags of 40 characters each.")
    return tags


def set_markdown(doc, title, content):
    if not isinstance(title, str) or not isinstance(content, str) or "\x00" in title or "\x00" in content:
        abort(400, "Expected a title and Markdown in text format.")
    if not 1 <= len(title.strip()) <= 180:
        abort(400, "Enter a title of 1–180 characters.")
    if len(content) > 1_000_000:
        abort(413, "Use up to one million characters of Markdown per document.")
    doc.title, doc.content = title.strip(), content


@wiki.post("/import/hedgedoc")
@login_required
def load_hedgedoc():
    return {"content": hedgedoc.fetch_note(parse_body().get("url"))}


@wiki.route("/import", methods=["GET", "POST"])
@login_required
def import_documents():
    if request.method == "GET":
        return render_template("import.html", category=request.args.get("category", ""))
    data = parse_body()
    items = data.get("documents")
    if not isinstance(items, list) or not 1 <= len(items) <= 50:
        abort(400, "Select between 1 and 50 notes or Markdown files.")
    category = parse_category(data.get("category", ""))
    tags = parse_tags(data.get("tags", []))
    docs = []
    for item in items:
        if not isinstance(item, dict):
            abort(400, "Expected Markdown documents.")
        doc = Document(owner_id=current_user.id, category=category, tags=tags, shared=False, locked=False)
        set_markdown(doc, item.get("title"), item.get("content"))
        docs.append(doc)
    if sum(len(doc.content.encode("utf-8")) for doc in docs) > 8 * 1024 * 1024:
        abort(413, "Import up to 8 MB of Markdown at a time.")
    # A failed document or image validation rolls back the entire import.
    for doc in docs:
        db.session.add(doc)
        revisions.record(doc, current_user)
    ids = [doc.id for doc in docs]
    db.session.commit()
    if len(ids) == 1:
        target = url_for("wiki.read", doc_id=ids[0])
    else:
        target = url_for("wiki.index", scope="private", category=category)
    flash(f"Imported {len(ids)} private document{'s' if len(ids) > 1 else ''}.", "success")
    return {"ids": ids, "url": target}, 201


@wiki.route("/export", methods=["GET", "POST"])
@login_required
def export():
    if request.method == "POST":
        return export_documents(visible(), parse_body())
    query, filters = library_query()
    # Include matches from all library pages without loading the Markdown.
    items = query.with_entities(
        Document.id, Document.title, Document.category, Document.shared, Document.updated
    ).all()
    return render_template(
        "export.html", items=items, **filters, search=filters["q"],
        back=url_for("wiki.index", **filters),
    )


@wiki.post("/documents")
@wiki.put("/documents/<doc_id>")
@login_required
def save(doc_id=None):
    data = parse_body()
    if doc_id:
        doc = get_document(doc_id)
        if doc.locked:
            abort(423, "This document is read-only. Its owner can unlock it.")
        check_version(doc, data)
    else:
        doc = Document(owner_id=current_user.id, shared=False, locked=False)
        db.session.add(doc)
    for key in ("shared", "locked"):
        if key in data:
            if doc.owner_id != current_user.id:
                abort(403, "Only the owner can change access.")
            if not isinstance(data[key], bool):
                abort(400, "Invalid access setting.")
            setattr(doc, key, data[key])
    set_markdown(doc, data.get("title", ""), data.get("content", ""))
    doc.category = parse_category(data.get("category", ""))
    doc.tags = parse_tags(data.get("tags", []))
    revisions.record(doc, current_user)
    obsolete = discard_uploads(data.get("uploads", []), current_user.id, doc.content)
    db.session.commit()
    remove_files(obsolete)
    if doc_id:
        organize_images(doc_id)
    return {"url": url_for("wiki.read", doc_id=doc.id)}, 200 if doc_id else 201


@wiki.post("/documents/<doc_id>/access")
@wiki.delete("/documents/<doc_id>")
@login_required
def manage(doc_id):
    doc = get_document(doc_id)
    if doc.owner_id != current_user.id:
        abort(403, "Only the owner can manage this document.")
    data = parse_body()
    check_version(doc, data)
    obsolete = []
    if request.method == "DELETE":
        if doc.locked:
            abort(423, "Unlock this document before deleting it.")
        # SQLite cascades the rows. Keep their files until the delete commits.
        obsolete = [
            image_path(image, archived=archived)
            for image in Image.query.filter_by(document_id=doc.id)
            for archived in (False, True)
        ]
        db.session.delete(doc)
        result = url_for("wiki.index")
    else:
        if not isinstance(data.get("locked"), bool):
            abort(400, "Choose whether to lock this document.")
        doc.locked = data["locked"]
        revisions.record(doc, current_user)
        result = url_for("wiki.read", doc_id=doc_id)
    db.session.commit()
    remove_files(obsolete)
    return {"url": result}


@wiki.get("/documents/<doc_id>/history")
@login_required
def history(doc_id):
    doc = get_document(doc_id)
    query = Revision.visible(doc.id, current_user.id)
    # The timeline needs only a summary. Load the bodies for the chosen pair.
    timeline = query.options(
        db.defer(Revision.content), db.defer(Revision.image_ids)
    ).order_by(Revision.version.desc()).all()
    versions = {row.version: row for row in timeline}

    def choose(key, fallback):
        if key not in request.args:
            return fallback
        row = versions.get(request.args.get(key, type=int))
        if row is None:
            abort(404)
        return row

    if not timeline:
        abort(404)
    selected = choose("version", timeline[0])
    index = timeline.index(selected)
    neighbor = timeline[index + 1] if index + 1 < len(timeline) else timeline[0]
    other = choose("compare", neighbor)
    if selected == other and len(timeline) > 1:
        abort(400, "Choose two different versions.")
    older, newer = sorted((selected, other), key=lambda row: row.version)
    snapshot, expires, expired = revision_images(selected)
    return render_template(
        "history.html", doc=doc, category=doc.category, versions=versions,
        selected=selected, other=other, older=older, newer=newer, fields=revisions.FIELDS,
        snapshot=snapshot, image_expiry=expires, images_expired=expired,
        metadata=list(revisions.metadata_changes(older, newer)),
        preview=request.args.get("view") == "preview" or len(versions) == 1,
    )


@wiki.post("/documents/<doc_id>/history/<int:number>/restore")
@login_required
def restore(doc_id, number):
    doc = get_document(doc_id)
    if doc.locked:
        abort(423, "This document is read-only. Its owner can unlock it.")
    data = parse_body()
    check_version(doc, data)
    if number >= doc.version:
        abort(400, "Choose a previous version.")
    source = Revision.visible(doc.id, current_user.id).filter(Revision.version == number).first_or_404()
    # Restoring a private draft into a shared document publishes its contents.
    if doc.shared and not source.shared and data.get("confirm_sharing") is not True:
        abort(400, "Confirm that the private version can be shared with all members.")
    content, _, _ = revision_images(source)
    for field in revisions.RESTORABLE:
        setattr(doc, field, content if field == "content" else getattr(source, field))
    revisions.record(doc, current_user, restored_from=number)
    db.session.commit()
    organize_images(doc_id)
    flash(f"Restored version {number} as version {doc.version}.", "success")
    return {"url": url_for("wiki.read", doc_id=doc.id)}


@wiki.post("/documents/<doc_id>/star")
@login_required
def star(doc_id):
    doc = get_document(doc_id)
    data = parse_body()
    key = dict(user_id=current_user.id, document_id=doc.id)
    if data.get("starred") is True:
        db.session.execute(insert(Star).values(**key).on_conflict_do_nothing())
    elif data.get("starred") is False:
        Star.query.filter_by(**key).delete()
    else:
        abort(400, "Invalid star setting.")
    db.session.commit()
    return {"starred": data["starred"]}
