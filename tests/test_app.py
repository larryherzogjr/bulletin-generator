from copy import deepcopy
from io import BytesIO
import re
from zipfile import ZipFile

import pytest
from pypdf import PdfReader

import app as app_module
import db
import esv
from display_delivery import DisplayDeliveryError
from render import PDFLayoutError
from presentation import PresentationGenerationError
from esv import ESVConfigurationError, ESVPassage


def _seed(client):
    response = client.post("/weeks/new-from-sample")
    assert response.status_code == 302
    return 1


def test_full_http_flow_and_download_headers(client, sample_blob):
    assert client.get("/healthz").get_json() == {"ok": True}
    index = client.get("/")
    assert index.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in index.headers["Content-Security-Policy"]
    assert index.headers["Cache-Control"] == "no-store"
    week_id = _seed(client)

    assert client.get(f"/weeks/{week_id}/edit").status_code == 200
    assert client.get(f"/weeks/{week_id}/generate").status_code == 200

    payload = deepcopy(sample_blob)
    payload["weekly"]["liturgical_day"] = "First Sunday"
    saved = client.post(f"/weeks/{week_id}", json=payload)
    assert saved.status_code == 200
    assert saved.get_json()["label"] == "First Sunday — May 31, 2026"

    inline = client.get(f"/weeks/{week_id}/bulletin.pdf")
    assert inline.status_code == 200
    assert inline.content_type == "application/pdf"
    assert inline.headers["Content-Disposition"].startswith("inline;")

    download = client.get(f"/weeks/{week_id}/insert.pdf?dl=1")
    assert download.status_code == 200
    assert download.headers["Content-Disposition"].startswith("attachment;")
    assert "first-sunday-may-31-2026" in download.headers["Content-Disposition"]

    large_print = client.get(f"/weeks/{week_id}/large-print.pdf?dl=1")
    assert large_print.status_code == 200
    assert large_print.content_type == "application/pdf"
    assert large_print.headers["Content-Disposition"].startswith("attachment;")
    assert "large-print-booklet-first-sunday" in large_print.headers["Content-Disposition"]

    assert client.get("/weeks/999/edit").status_code == 404


def test_youth_sunday_saves_names_and_prints_after_confession(client, sample_blob):
    week_id = _seed(client)
    edit_url = f"/weeks/{week_id}/edit"
    bulletin_url = f"/weeks/{week_id}/bulletin.pdf"

    def bulletin_text():
        response = client.get(bulletin_url)
        assert response.status_code == 200
        return PdfReader(BytesIO(response.data)).pages[0].extract_text()

    edit = client.get(edit_url).data
    assert edit.index(b"Holy Communion</strong>") < edit.index(b"Youth Sunday</strong>")
    assert b"prints after the Confession of Faith" in edit
    assert b"checked" not in edit.split(b'data-optional="weekly.youth_sunday"', 1)[1].split(b"</label>", 1)[0]
    assert "SENIOR SHARING" not in bulletin_text()

    payload = deepcopy(sample_blob)
    youth_sunday = {"enabled": True, "text": "Jamie & Taylor"}
    payload["weekly"]["youth_sunday"] = youth_sunday
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200
    block = client.get(edit_url).data.split(b'data-optional="weekly.youth_sunday"', 1)[1]
    assert b"checked" in block.split(b"</label>", 1)[0]
    assert b'value="Jamie &amp; Taylor"' in block.split(b"</section>", 1)[0]
    text = bulletin_text()
    assert text.index("CONFESSION OF FAITH") < text.index("SENIOR SHARING ~ Jamie & Taylor")
    assert text.index("SENIOR SHARING ~ Jamie & Taylor") < text.index("SPECIAL MUSIC")

    youth_sunday["enabled"] = False
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200
    assert "SENIOR SHARING" not in bulletin_text()


@pytest.mark.parametrize("kind", ["bulletin", "insert"])
@pytest.mark.parametrize("download", [False, True])
def test_print_ready_pdf_pages_and_disposition(client, kind, download):
    week_id = _seed(client)
    url = f"/weeks/{week_id}/{kind}.pdf"
    original = PdfReader(BytesIO(client.get(url).data))
    response = client.get(url, query_string={"print_ready": "1", "dl": "1" if download else "0"})
    assert response.status_code == 200
    assert response.content_type == "application/pdf"
    assert response.headers["Content-Disposition"].startswith(
        "attachment;" if download else "inline;"
    )
    ready = PdfReader(BytesIO(response.data))
    assert len(original.pages) == 1
    assert len(ready.pages) == 2
    assert [(float(p.mediabox.width), float(p.mediabox.height)) for p in ready.pages] == [
        (792.0, 612.0), (792.0, 612.0)
    ]
    # Preserve the exact rendered content, not just the extracted wording.
    expected = original.pages[0].get_contents().get_data()
    assert ready.pages[1].get_contents().get_data() == expected
    assert ready.pages[1].extract_text() == original.pages[0].extract_text()
    if kind == "bulletin":
        assert ready.pages[0].extract_text() == ""
        assert ready.pages[0].get_contents() is None
    else:
        assert ready.pages[0].get_contents().get_data() == expected
        assert ready.pages[0].extract_text() == ready.pages[1].extract_text()


def test_download_cards_have_independent_unchecked_print_ready_controls(client):
    week_id = _seed(client)
    html = client.get(f"/weeks/{week_id}/generate").data.decode()
    forms = re.findall(r'<form class="gen-actions"[^>]*>.*?</form>', html, re.DOTALL)
    assert len(forms) == 2
    for kind, form in zip(("bulletin", "insert"), forms):
        assert f'action="/weeks/{week_id}/{kind}.pdf"' in form
        assert 'method="get"' in form
        assert 'name="dl" value="1"' in form
        assert 'formtarget="_blank"' in form
        assert 'Print Ready <input type="checkbox" name="print_ready" value="1"' in form
        assert "checked" not in form


def test_food_at_grace_checkbox_is_shown_and_preserves_checked_state(client, sample_blob):
    week_id = _seed(client)
    edit = client.get(f"/weeks/{week_id}/edit")
    assert b"Food at Grace?" in edit.data
    assert b'data-key="weekly.food_at_grace"' in edit.data

    payload = deepcopy(sample_blob)
    payload["weekly"]["food_at_grace"] = True
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200

    checked = client.get(f"/weeks/{week_id}/edit")
    assert re.search(
        rb'<input type="checkbox" data-key="weekly\.food_at_grace"[^>]*checked',
        checked.data,
    )


def test_different_confession_shows_and_saves_grace_selector(client, sample_blob):
    week_id = _seed(client)
    edit = client.get(f"/weeks/{week_id}/edit")
    assert re.search(rb'name="confession_of_faith" value=""[^>]*>\s*Different', edit.data)
    assert re.search(rb'<div[^>]*data-grace-creed[^>]*hidden', edit.data)

    payload = deepcopy(sample_blob)
    payload["weekly"]["confession_of_faith"] = ""
    payload["weekly"]["grace_confession_of_faith"] = "Athanasian Creed"
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200
    edit = client.get(f"/weeks/{week_id}/edit")
    assert re.search(rb'name="confession_of_faith" value=""[^>]*checked', edit.data)
    assert not re.search(rb'<div[^>]*data-grace-creed[^>]*hidden', edit.data)
    assert re.search(rb'<option value="Athanasian Creed"[^>]*selected', edit.data)

    # Switching to a shared creed hides, but remembers, the Grace choice.
    payload["weekly"]["confession_of_faith"] = "Nicene Creed"
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200
    edit = client.get(f"/weeks/{week_id}/edit")
    assert re.search(rb'<div[^>]*data-grace-creed[^>]*hidden', edit.data)
    assert re.search(rb'<option value="Athanasian Creed"[^>]*selected', edit.data)


def test_week_can_be_protected_and_then_cannot_be_deleted(client):
    week_id = _seed(client)

    protected = client.post(
        f"/weeks/{week_id}/protection", json={"protected": True}
    )
    assert protected.status_code == 200
    assert protected.get_json()["protected"] is True

    index = client.get("/")
    assert b'class="week-row is-protected"' in index.data
    assert b'class="protect-week-checkbox"' in index.data
    assert re.search(rb'class="btn small danger"[^>]*disabled', index.data)

    rejected = client.post(f"/weeks/{week_id}/delete")
    assert rejected.status_code == 409
    conn = db.get_connection()
    try:
        assert conn.execute(
            "SELECT protected FROM weeks WHERE id = ?", (week_id,)
        ).fetchone()[0] == 1
    finally:
        conn.close()

    assert client.post(
        f"/weeks/{week_id}/protection", json={"protected": False}
    ).status_code == 200
    assert client.post(f"/weeks/{week_id}/delete").status_code == 302


def test_protection_endpoint_requires_a_boolean(client):
    week_id = _seed(client)
    response = client.post(
        f"/weeks/{week_id}/protection", json={"protected": "yes"}
    )
    assert response.status_code == 400


def test_baptism_announcement_is_an_editable_value_not_placeholder(client):
    week_id = _seed(client)
    edit = client.get(f"/weeks/{week_id}/edit")

    assert b"Johnny Smith, son of Doug &amp; Wanda Smith will be brought" in edit.data
    assert b'placeholder="Benjamin Ernest Melvin' not in edit.data


def test_cross_origin_write_is_rejected(client):
    rejected = client.post(
        "/weeks/new",
        headers={"Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
    )
    assert rejected.status_code == 403

    conn = db.get_connection()
    try:
        db.init_db(conn)
        assert db.list_weeks(conn) == []
    finally:
        conn.close()

    accepted = client.post("/weeks/new", headers={"Origin": "http://localhost"})
    assert accepted.status_code == 302


def test_json_request_size_limit_returns_actionable_error(client):
    _seed(client)
    old_limit = app_module.app.config["MAX_CONTENT_LENGTH"]
    app_module.app.config["MAX_CONTENT_LENGTH"] = 100
    try:
        response = client.post("/weeks/1", json={"weekly": {"date": "x" * 1000}})
    finally:
        app_module.app.config["MAX_CONTENT_LENGTH"] = old_limit

    assert response.status_code == 413
    assert response.get_json()["ok"] is False


def test_pdf_layout_error_is_shown_instead_of_bad_pdf(client, monkeypatch):
    _seed(client)

    def fail(*_args, **_kwargs):
        raise PDFLayoutError("bulletin", "Shorten the content.")

    monkeypatch.setattr(app_module, "render_bulletin_pdf", fail)
    response = client.get("/weeks/1/bulletin.pdf")

    assert response.status_code == 422
    assert response.content_type.startswith("text/html")
    assert b"Shorten the content" in response.data


def test_grace_powerpoint_download_headers(client, monkeypatch):
    _seed(client)
    monkeypatch.setattr(
        app_module,
        "render_grace_presentation",
        lambda _data: b"PK\x03\x04presentation",
    )

    response = client.get("/weeks/1/grace-presentation.pptx")

    assert response.status_code == 200
    assert response.content_type == (
        "application/vnd.openxmlformats-officedocument."
        "presentationml.presentation"
    )
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert "grace-presentation-trinity-sunday" in response.headers["Content-Disposition"]


def test_display_delivery_is_opt_in(client, monkeypatch):
    monkeypatch.delenv("BULLETIN_DISPLAY_IP", raising=False)
    week_id = _seed(client)
    url = f"/weeks/{week_id}/generate"
    assert b"Send to display PC" not in client.get(url).data
    assert client.post(url).status_code == 404


def test_display_delivery_uses_saved_week_and_rejects_cross_site_posts(client, monkeypatch):
    week_id = _seed(client)
    monkeypatch.setenv("BULLETIN_DISPLAY_IP", "192.0.2.10")
    monkeypatch.setenv("BULLETIN_DISPLAY_AUTH_FILE", "/etc/test-display.smb")
    monkeypatch.setenv("BULLETIN_DISPLAY_MAC", "")
    monkeypatch.setenv("BULLETIN_DISPLAY_BROADCAST", "")
    monkeypatch.setattr(app_module, "render_grace_presentation", lambda _data: b"pptx")
    deliveries = []
    monkeypatch.setattr(app_module, "send_to_display", lambda *args: deliveries.append(args))
    url = f"/bulletin/weeks/{week_id}/generate"

    page = client.get(url)
    assert b"Send to display PC" in page.data
    assert f'action="{url}"'.encode() in page.data
    assert b'name="filename"' in page.data
    assert b'value="grace-presentation-trinity-sunday-may-31-2026.pptx"' in page.data
    assert client.post(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post(url, data={"filename": "../escape.pptx"}).status_code == 400
    assert deliveries == []

    response = client.post(url)
    assert response.status_code == 200
    assert b"to the display PC" in response.data
    [(target, pptx, filename)] = deliveries
    assert target.ip == "192.0.2.10"
    assert pptx == b"pptx"
    assert filename == "grace-presentation-trinity-sunday-may-31-2026.pptx"
    custom = client.post(url, data={"filename": "Sunday's slides"})
    assert custom.status_code == 200
    assert b"Sunday&#39;s slides.pptx" in custom.data
    assert deliveries[-1][2] == "Sunday's slides.pptx"


def test_display_delivery_error_keeps_download_available(client, monkeypatch):
    week_id = _seed(client)
    monkeypatch.setenv("BULLETIN_DISPLAY_IP", "192.0.2.10")
    monkeypatch.setattr(app_module, "load_display_target", lambda: None)
    monkeypatch.setattr(app_module, "render_grace_presentation", lambda _data: b"pptx")

    def fail(*_args):
        raise DisplayDeliveryError("The display share is unreachable.")

    monkeypatch.setattr(app_module, "send_to_display", fail)
    response = client.post(f"/weeks/{week_id}/generate")
    assert response.status_code == 502
    assert b"The display share is unreachable." in response.data
    assert b"Download Grace PowerPoint" in response.data


def test_powerpoint_generation_error_is_actionable(client, monkeypatch):
    _seed(client)

    def fail(_data):
        raise PresentationGenerationError("Add two scripture lesson references.")

    monkeypatch.setattr(app_module, "render_grace_presentation", fail)
    response = client.get("/weeks/1/grace-presentation.pptx")

    assert response.status_code == 422
    assert response.content_type.startswith("text/html")
    assert b"Add two scripture lesson references" in response.data


def test_esv_lookup_endpoint_returns_transient_passages(client, monkeypatch):
    _seed(client)

    def lookup(references):
        return [
            ESVPassage(reference, reference, f"<sup>{index}</sup>{reference} text. (ESV)")
            for index, reference in enumerate(references, start=1)
        ]

    monkeypatch.setattr(app_module, "lookup_esv_passages", lookup)
    response = client.post(
        "/api/esv/passages",
        json={"references": ["Psalm 8", "John 3:16", "Romans 8:1", "Mark 1:1"]},
    )

    assert response.status_code == 200
    passages = response.get_json()["passages"]
    assert len(passages) == 4
    assert passages[2]["heading"] == "Epistle Lesson"
    assert passages[3]["heading"] == "Gospel Lesson"
    assert passages[0]["text"].endswith("(ESV)")


def test_esv_lookup_configuration_error_is_json(client, monkeypatch):
    _seed(client)

    def fail(_references):
        raise ESVConfigurationError("Set ESV_API_KEY on the server.")

    monkeypatch.setattr(app_module, "lookup_esv_passages", fail)
    response = client.post("/api/esv/passages", json={"references": ["Psalm 8"]})

    assert response.status_code == 503
    assert response.is_json
    assert "ESV_API_KEY" in response.get_json()["error"]


def test_saving_automatic_esv_mode_does_not_store_passage_text(client, sample_blob):
    week_id = _seed(client)
    payload = deepcopy(sample_blob)
    payload["weekly"]["scripture_text_source"] = "esv"

    response = client.post(f"/weeks/{week_id}", json=payload)
    assert response.status_code == 200

    conn = db.get_connection()
    try:
        stored = db.get_week(conn, week_id)["data"]
    finally:
        conn.close()
    assert stored["weekly"]["scripture_text_source"] == "esv"
    assert stored["weekly"]["memory_verse_text"] == ""
    assert stored["weekly"]["large_print"]["first_lesson_text"] == ""
    assert stored["insert"]["memory_verse_text"] == ""


@pytest.mark.parametrize("references", [
    ["Amos 5:18-24"],
    ["Amos 5:18-24", "1 Thessalonians 4:13-14", "Matthew 25:1-13"],
])
def test_automatic_esv_exports_every_lesson(client, sample_blob, monkeypatch, references):
    week_id = _seed(client)
    payload = deepcopy(sample_blob)
    weekly = payload["weekly"]
    weekly["scripture_text_source"] = "esv"
    weekly["scripture_lessons"] = [[reference, ""] for reference in references]
    weekly["additional_lesson_texts"] = [["Stale label", "Stale passage."]]
    fetched = []

    def fetch(reference):
        fetched.append(reference)
        return ESVPassage(reference, reference, f"Passage for {reference}. (ESV)")

    monkeypatch.setattr(esv, "fetch_esv_passage", fetch)
    assert client.post(f"/weeks/{week_id}", json=payload).status_code == 200
    edit = client.get(f"/weeks/{week_id}/edit")
    assert edit.data.count(b"data-lesson-text rows") == len(references) + 1  # Includes the template.
    assert b"Stale passage." not in edit.data

    booklet = client.get(f"/weeks/{week_id}/large-print.pdf")
    assert booklet.status_code == 200
    pdf_text = " ".join(" ".join(
        page.extract_text() for page in PdfReader(BytesIO(booklet.data)).pages
    ).split())
    deck = client.get(f"/weeks/{week_id}/grace-presentation.pptx")
    assert deck.status_code == 200
    with ZipFile(BytesIO(deck.data)) as archive:
        slide_xml = b"".join(
            archive.read(name) for name in archive.namelist()
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
        )
    for reference in references:
        passage = f"Passage for {reference}."
        assert passage in pdf_text
        assert passage.encode() in slide_xml
    assert fetched == [weekly["call_to_worship"], weekly["memory_verse_ref"], *references] * 2
