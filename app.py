"""Flask app for the Grace & Zion bulletin generator.

Routes
  GET  /                      list weeks (newest first)
  POST /weeks/new             create a blank week            -> redirect to edit
  POST /weeks/new-from-sample seed a week from sample_data   -> redirect to edit
  POST /weeks/<id>/clone      clone a week                   -> redirect to edit
  POST /weeks/<id>/protection set deletion protection        -> JSON {ok, protected}
  POST /weeks/<id>/delete     delete a week                  -> redirect to index
  GET  /weeks/<id>/edit       the sectioned edit form
  POST /weeks/<id>            save the form (JSON body)      -> JSON {ok, id}
  POST /api/esv/passages      transient official ESV lookup  -> JSON passages
  GET  /weeks/<id>/generate   the download screen (three PDFs + Grace PowerPoint)
  POST /weeks/<id>/generate   send the Grace PowerPoint to the display PC
  GET  /weeks/<id>/bulletin.pdf   [?dl=1 -> attachment]
  GET  /weeks/<id>/insert.pdf     [?dl=1 -> attachment]
  GET  /weeks/<id>/large-print.pdf [?dl=1 -> attachment]
  GET  /weeks/<id>/grace-presentation.pptx

The form posts the whole blob as JSON (built client-side by form.js), which
keeps deeply-nested, variable-length structures — events, lessons,
announcements — straightforward versus flat form-encoded names. The server
normalizes defensively (schema.normalize_blob) before persisting.

Download policy: the secretary downloads the three PDFs separately (no
bundle, since they print on different paper/settings).
Plain PDF routes render inline for quick preview; add ``?dl=1`` to force a
download with a friendly, week-stamped filename.
The Grace presentation is available as an editable PowerPoint download or via
an optional Windows display PC share.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit

from flask import (
    Flask, Response, abort, jsonify, redirect, render_template, request, url_for,
)
from werkzeug.middleware.dispatcher import DispatcherMiddleware

import db
from display_delivery import (
    DisplayDeliveryError,
    MAX_FILENAME_LENGTH,
    display_filename,
    display_is_enabled,
    load_display_target,
    send_to_display,
)
from esv import (
    ESVError,
    esv_is_configured,
    hydrate_esv_scripture,
    lesson_heading,
    lookup_esv_passages,
    strip_transient_esv_text,
)
from presentation import PresentationGenerationError, render_grace_presentation
from schema import CREEDS, SchemaVersionError, blank_blob, normalize_blob
from render import (
    PDFLayoutError,
    render_bulletin_pdf,
    render_insert_pdf,
    render_large_print_pdf,
)

app = Flask(__name__)
# Serve the same app at both the original root and the nginx /bulletin mount.
# Dispatch on the actual path rather than trusting forwarded-prefix headers on
# a service that also accepts direct LAN connections. SCRIPT_NAME keeps every
# url_for link, form action, redirect, and JavaScript endpoint in its mount.
_root_app = app.wsgi_app
app.wsgi_app = DispatcherMiddleware(_root_app, {"/bulletin": _root_app})
app.config["MAX_CONTENT_LENGTH"] = int(
    os.environ.get("BULLETIN_MAX_CONTENT_LENGTH", 1024 * 1024)
)


def _same_host(url: str) -> bool:
    """Compare an Origin/Referer URL to the request host."""
    try:
        return urlsplit(url).netloc.lower() == request.host.lower()
    except ValueError:
        return False


@app.before_request
def _reject_cross_origin_writes():
    """Block browser-driven cross-site writes to the unauthenticated LAN app.

    There is no user session to bind a traditional CSRF token to. Modern
    browsers send Fetch Metadata and/or Origin/Referer on form and fetch POSTs,
    so rejecting a cross-site value prevents a public web page from creating,
    cloning, overwriting, or deleting weeks on the private service.
    """
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return None
    if request.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
        abort(403, description="cross-site writes are not allowed")
    origin = request.headers.get("Origin")
    if origin and not _same_host(origin):
        abort(403, description="cross-origin writes are not allowed")
    referer = request.headers.get("Referer")
    if not origin and referer and not _same_host(referer):
        abort(403, description="cross-origin writes are not allowed")
    return None


@app.after_request
def _security_headers(response: Response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data:; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'; form-action 'self'",
    )
    if request.endpoint != "static":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(PDFLayoutError)
def _layout_error(exc: PDFLayoutError):
    return render_template(
        "error.html",
        title=f"{exc.kind.title()} does not fit",
        message=str(exc),
    ), 422


@app.errorhandler(PresentationGenerationError)
def _presentation_error(exc: PresentationGenerationError):
    return render_template(
        "error.html",
        title="Grace PowerPoint could not be generated",
        message=str(exc),
    ), 422


@app.errorhandler(ESVError)
def _esv_error(exc: ESVError):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error=str(exc)), exc.status_code
    return render_template(
        "error.html",
        title="ESV Scripture text could not be loaded",
        message=str(exc),
    ), exc.status_code


@app.errorhandler(SchemaVersionError)
def _schema_error(exc: SchemaVersionError):
    if request.method != "GET" or request.is_json:
        return jsonify(ok=False, error=str(exc)), 409
    return render_template(
        "error.html",
        title="Week data needs a newer application",
        message=str(exc),
    ), 409


@app.errorhandler(413)
def _too_large(_exc):
    message = "The submitted week is too large. Shorten the content and try again."
    if request.is_json:
        return jsonify(ok=False, error=message), 413
    return render_template(
        "error.html", title="Submission too large", message=message
    ), 413


def _slug(text: str) -> str:
    """Filename-safe slug from a week label, e.g. 'Trinity Sunday — May 31, 2026'
    -> 'trinity-sunday-may-31-2026'. Falls back to empty string."""
    s = (text or "").lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s


def _pdf_response(pdf: bytes, kind: str, label: str) -> Response:
    """Build a PDF response. ``?dl=1`` -> attachment with a stamped filename;
    otherwise inline for in-browser preview."""
    download = request.args.get("dl") == "1"
    disposition = "attachment" if download else "inline"
    slug = _slug(label)
    filename = f"{kind}-{slug}.pdf" if slug else f"{kind}.pdf"
    return Response(
        pdf,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{filename}"'},
    )


def _pptx_filename(label: str, slug_limit: int | None = None) -> str:
    slug = _slug(label)[:slug_limit].rstrip("-")
    return f"grace-presentation-{slug}.pptx" if slug else "grace-presentation.pptx"


def _pptx_response(pptx: bytes, label: str) -> Response:
    return Response(
        pptx,
        mimetype=(
            "application/vnd.openxmlformats-officedocument."
            "presentationml.presentation"
        ),
        headers={"Content-Disposition": f'attachment; filename="{_pptx_filename(label)}"'},
    )


@app.before_request
def _ensure_schema():
    # Cheap and idempotent; keeps first-run from 500ing on a missing table.
    conn = db.get_connection()
    try:
        db.init_db(conn)
    finally:
        conn.close()


def _get_week_or_404(conn, week_id: int) -> dict:
    week = db.get_week(conn, week_id)
    if week is None:
        abort(404)
    # Normalize on read so weeks saved before a schema addition still have the
    # full canonical shape (new optional sections, etc.) — old rows render and
    # edit without error, and pick up new fields the next time they're saved.
    week["data"] = normalize_blob(week["data"])
    return week


@app.route("/healthz")
def healthz():
    """Liveness + DB-reachability check for deploy scripts / systemd."""
    try:
        conn = db.get_connection()
        try:
            # Verify that the application schema is queryable, not merely that
            # SQLite can open the path.
            conn.execute("SELECT COUNT(*) FROM weeks").fetchone()
        finally:
            conn.close()
    except Exception as exc:  # pragma: no cover - defensive
        return jsonify(ok=False, error=str(exc)), 503
    return jsonify(ok=True)


@app.route("/")
def index():
    conn = db.get_connection()
    try:
        weeks = db.list_weeks(conn)
    finally:
        conn.close()
    today = datetime.now(ZoneInfo("America/Chicago")).date()
    upcoming_sunday = today + timedelta(days=(6 - today.weekday()) % 7)
    return render_template("index.html", weeks=weeks, upcoming_sunday=upcoming_sunday.isoformat())


@app.route("/weeks/new", methods=["POST"])
def new_week():
    conn = db.get_connection()
    try:
        week_id = db.create_week(conn, normalize_blob(blank_blob()), label="New week")
    finally:
        conn.close()
    return redirect(url_for("edit_week", week_id=week_id))


@app.route("/weeks/new-from-sample", methods=["POST"])
def new_from_sample():
    from sample_data.bulletin_data import STANDING, WEEKLY
    from sample_data.insert_data import INSERT
    conn = db.get_connection()
    try:
        blob = normalize_blob(db.make_blob(WEEKLY, STANDING, INSERT))
        week_id = db.create_week(conn, blob)
    finally:
        conn.close()
    return redirect(url_for("edit_week", week_id=week_id))


@app.route("/weeks/<int:week_id>/clone", methods=["POST"])
def clone(week_id: int):
    conn = db.get_connection()
    try:
        source = _get_week_or_404(conn, week_id)
        new_id = db.create_week(conn, source["data"], label=source["label"])
    finally:
        conn.close()
    return redirect(url_for("edit_week", week_id=new_id))


@app.route("/weeks/<int:week_id>/delete", methods=["POST"])
def delete(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
        if week["protected"]:
            abort(409, description="Protected weeks cannot be deleted.")
        if not db.delete_week(conn, week_id):
            abort(409, description="This week was protected before it could be deleted.")
    finally:
        conn.close()
    return redirect(url_for("index"))


@app.route("/weeks/<int:week_id>/protection", methods=["POST"])
def set_protection(week_id: int):
    payload = request.get_json(silent=True)
    protected = payload.get("protected") if isinstance(payload, dict) else None
    if not isinstance(protected, bool):
        return jsonify(ok=False, error="protected must be true or false"), 400
    conn = db.get_connection()
    try:
        if not db.set_week_protected(conn, week_id, protected):
            abort(404)
    finally:
        conn.close()
    return jsonify(ok=True, id=week_id, protected=protected)


@app.route("/weeks/<int:week_id>/edit")
def edit_week(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    return render_template(
        "form.html",
        week=week,
        data=week["data"],
        creeds=CREEDS,
        esv_configured=esv_is_configured(),
    )


@app.route("/weeks/<int:week_id>", methods=["POST"])
def save_week(week_id: int):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(ok=False, error="expected a JSON object"), 400
    blob = strip_transient_esv_text(normalize_blob(payload))
    conn = db.get_connection()
    try:
        _get_week_or_404(conn, week_id)
        db.update_week(conn, week_id, blob)
    finally:
        conn.close()
    return jsonify(ok=True, id=week_id, label=db.derive_label(blob))


@app.route("/api/esv/passages", methods=["POST"])
def esv_passages():
    payload = request.get_json(silent=True)
    references = payload.get("references") if isinstance(payload, dict) else None
    if not isinstance(references, list) or not 1 <= len(references) <= 4:
        return jsonify(
            ok=False,
            error="Send between one and four Scripture references.",
        ), 400
    cleaned = []
    for reference in references:
        if not isinstance(reference, str) or not reference.strip():
            return jsonify(ok=False, error="Every Scripture reference is required."), 400
        if len(reference.strip()) > 120:
            return jsonify(ok=False, error="A Scripture reference is too long."), 400
        cleaned.append(reference.strip())

    passages = lookup_esv_passages(cleaned)
    return jsonify(
        ok=True,
        passages=[
            {
                "query": passage.query,
                "canonical": passage.canonical,
                "text": passage.text,
                "heading": lesson_heading(reference),
            }
            for reference, passage in zip(cleaned, passages)
        ],
    )


@app.route("/weeks/<int:week_id>/generate", methods=["GET", "POST"])
def generate(week_id: int):
    display_enabled = display_is_enabled()
    if request.method == "POST" and not display_enabled:
        abort(404)
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    default_filename = _pptx_filename(
        week["label"], slug_limit=MAX_FILENAME_LENGTH - len("grace-presentation-.pptx")
    )
    filename = request.form.get("filename", default_filename)
    page = dict(
        week=week, display_enabled=display_enabled, display_filename=filename,
        max_filename_length=MAX_FILENAME_LENGTH,
    )
    if request.method == "POST":
        try:
            filename = display_filename(filename)
        except ValueError as exc:
            return render_template("generate.html", **page, delivery_error=str(exc)), 400
        try:
            target = load_display_target()
            send_to_display(target, _render_week_presentation(week), filename)
        except DisplayDeliveryError as exc:
            return render_template("generate.html", **page, delivery_error=str(exc)), 502
        page.update(delivered_filename=filename, display_filename=default_filename)
    return render_template("generate.html", **page)


@app.route("/weeks/<int:week_id>/bulletin.pdf")
def bulletin_pdf(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    d = week["data"]
    d = hydrate_esv_scripture(d)
    pdf = render_bulletin_pdf(
        d["weekly"], d["standing"], print_ready=request.args.get("print_ready") == "1"
    )
    return _pdf_response(pdf, "bulletin", week["label"])


@app.route("/weeks/<int:week_id>/insert.pdf")
def insert_pdf(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    d = hydrate_esv_scripture(week["data"])
    pdf = render_insert_pdf(d["insert"], print_ready=request.args.get("print_ready") == "1")
    return _pdf_response(pdf, "insert", week["label"])


@app.route("/weeks/<int:week_id>/large-print.pdf")
def large_print_pdf(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    d = week["data"]
    d = hydrate_esv_scripture(d)
    pdf = render_large_print_pdf(d["weekly"], d["standing"], d["insert"])
    return _pdf_response(pdf, "large-print-booklet", week["label"])


def _render_week_presentation(week: dict) -> bytes:
    return render_grace_presentation(hydrate_esv_scripture(week["data"]))


@app.route("/weeks/<int:week_id>/grace-presentation.pptx")
def grace_presentation(week_id: int):
    conn = db.get_connection()
    try:
        week = _get_week_or_404(conn, week_id)
    finally:
        conn.close()
    return _pptx_response(_render_week_presentation(week), week["label"])


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
