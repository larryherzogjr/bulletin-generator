from copy import deepcopy
import io
import json
import posixpath
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile

import pytest
from pypdf import PdfReader

from presentation import render_grace_presentation


BASE_DIR = Path(__file__).resolve().parents[1]
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _ordered_slides(pptx: bytes):
    archive = zipfile.ZipFile(io.BytesIO(pptx))
    presentation = ET.fromstring(archive.read("ppt/presentation.xml"))
    relationships = ET.fromstring(
        archive.read("ppt/_rels/presentation.xml.rels")
    )
    targets = {
        relationship.attrib["Id"]: relationship.attrib["Target"]
        for relationship in relationships.findall(f"{{{PKG_REL_NS}}}Relationship")
    }
    slide_list = presentation.find(f"{{{P_NS}}}sldIdLst")
    parts = [
        posixpath.normpath(
            posixpath.join("ppt", targets[slide.attrib[f"{{{R_NS}}}id"]])
        )
        for slide in slide_list
    ]
    return archive, presentation, parts


def _normalized_slide_text(root):
    text = "".join(node.text or "" for node in root.iter(f"{{{A_NS}}}t"))
    return " ".join(text.split())


def _shape_text(root, shape_name):
    for shape in root.findall(f".//{{{P_NS}}}sp"):
        properties = shape.find(f"{{{P_NS}}}nvSpPr/{{{P_NS}}}cNvPr")
        if properties is not None and properties.attrib.get("name") == shape_name:
            return "".join(
                node.text or "" for node in shape.iter(f"{{{A_NS}}}t")
            )
    return ""


def _shape_font_sizes(root, shape_name):
    for shape in root.findall(f".//{{{P_NS}}}sp"):
        properties = shape.find(f"{{{P_NS}}}nvSpPr/{{{P_NS}}}cNvPr")
        if properties is None or properties.attrib.get("name") != shape_name:
            continue
        return {
            int(node.attrib["sz"])
            for node in shape.iter()
            if node.tag in {
                f"{{{A_NS}}}rPr",
                f"{{{A_NS}}}defRPr",
                f"{{{A_NS}}}endParaRPr",
            }
            and "sz" in node.attrib
        }
    return set()


def _assert_internal_relationship_targets_exist(archive):
    members = set(archive.namelist())
    for member in members:
        if not member.endswith(".rels"):
            continue
        if member == "_rels/.rels":
            source_dir = ""
        else:
            rels_dir, rels_name = posixpath.split(member)
            source_part = posixpath.join(
                posixpath.dirname(rels_dir), rels_name[:-5]
            )
            source_dir = posixpath.dirname(source_part)
        root = ET.fromstring(archive.read(member))
        for relationship in root.findall(f"{{{PKG_REL_NS}}}Relationship"):
            if relationship.attrib.get("TargetMode") == "External":
                continue
            target = relationship.attrib.get("Target", "")
            resolved = posixpath.normpath(
                posixpath.join(source_dir, target)
            ).lstrip("/")
            assert resolved in members, (member, target, resolved)


def test_combined_athanasian_baptism_and_communion_deck(sample_blob):
    blob = deepcopy(sample_blob)
    weekly = blob["weekly"]
    weekly["confession_of_faith"] = "Athanasian Creed"
    weekly["baptism"] = {"enabled": True, "text": "Alora Grace"}
    weekly["communion"] = {"enabled": True, "grace": True, "zion": False}
    weekly["special_music"] = "This weekly value must not appear"

    pptx = render_grace_presentation(blob)
    archive, presentation, parts = _ordered_slides(pptx)
    for member in archive.namelist():
        if member.endswith((".xml", ".rels")):
            ET.fromstring(archive.read(member))
    _assert_internal_relationship_targets_exist(archive)
    roots = [ET.fromstring(archive.read(part)) for part in parts]
    texts = [_normalized_slide_text(root) for root in roots]

    assert len(parts) == 65
    assert all(root.find(f".//{{{P_NS}}}fade") is not None for root in roots)
    assert all(part in archive.namelist() for part in parts)

    size = presentation.find(f"{{{P_NS}}}sldSz")
    assert int(size.attrib["cx"]) * 3 == int(size.attrib["cy"]) * 4

    baptism = next(
        index
        for index, text in enumerate(texts)
        if "Baptism" in text and "Alora Grace" in text
    )
    confession = next(index for index, text in enumerate(texts) if "The Confession of Sin" in text)
    communion = next(index for index, text in enumerate(texts) if text == "Holy Communion")
    doxology = next(index for index, text in enumerate(texts) if text.startswith("Praise God from Whom"))
    assert baptism < confession
    assert communion < doxology

    joined = "\n".join(texts)
    assert "Whoever wishes to be saved" in joined
    assert "Memory Verse: 1 Peter 5:6-7" in joined
    memory_body = next(text for text in texts if "Humble yourselves" in text)
    assert "6Humble" not in memory_body
    assert "7casting" not in memory_body
    memory_root = next(root for root in roots if "Humble yourselves" in _normalized_slide_text(root))
    assert _shape_font_sizes(memory_root, "Content Placeholder 2") == {4000}
    assert _shape_font_sizes(memory_root, "Title 1") == {4000}
    heading_runs = [run for run in memory_root.iter(f"{{{A_NS}}}rPr") if run.get("u") == "sng"]
    assert len(heading_runs) == 2
    assert all(run.get("b") == "0" for run in heading_runs)
    assert {
        run.find(f"{{{A_NS}}}latin").get("typeface")
        for run in memory_root.iter(f"{{{A_NS}}}rPr")
    } == {"Franklin Gothic Medium"}
    assert "New Testament Lesson: Acts 2:14a, 22-36" in joined
    assert "Gospel Lesson: Matthew 28:16-20" in joined
    assert "Special Music and Offering" in joined
    assert "This weekly value must not appear" not in joined
    assert "Genesis 1:1-2:4a" in joined
    assert "G-pg 1" not in joined

    scripture_bodies = [
        (_shape_text(root, "Content Placeholder 2"), root)
        for root in roots
        if _shape_text(root, "Content Placeholder 2").startswith(
            ("Peter, standing", "Then the eleven disciples")
        )
    ]
    assert len(scripture_bodies) == 2
    assert all("<sup>" not in text for text, _root in scripture_bodies)
    assert all(not text.startswith(("14", "16")) for text, _root in scripture_bodies)
    assert all(
        _shape_font_sizes(root, "Content Placeholder 2") == {4000}
        for _text, root in scripture_bodies
    )


def test_baptism_slide_allows_a_blank_name(sample_blob):
    blob = deepcopy(sample_blob)
    blob["weekly"]["baptism"] = {
        "enabled": True,
        "text": "",
        "bulletin_text": "",
    }

    pptx = render_grace_presentation(blob)
    archive, _presentation, parts = _ordered_slides(pptx)
    texts = [
        _normalized_slide_text(ET.fromstring(archive.read(part)))
        for part in parts
    ]

    baptism = texts.index("Baptism")
    assert texts[baptism + 1] == ""
    assert "Alora Christensen" not in "\n".join(texts)


def test_advent_checkbox_controls_bulletin_and_powerpoint(client, sample_blob):
    assert client.post("/weeks/new-from-sample").status_code == 302
    payload = deepcopy(sample_blob)
    label = b"<strong>Advent (candle lighting)</strong>"
    title = "Lighting of the Advent Candle"

    for enabled in (True, False):
        payload["weekly"]["advent_candle_lighting"] = enabled
        assert client.post("/weeks/1", json=payload).status_code == 200

        edit = client.get("/weeks/1/edit").data
        assert edit.index(b"<strong>Youth Sunday</strong>") < edit.index(label)
        checkbox = edit.split(b'data-key="weekly.advent_candle_lighting"', 1)[1]
        assert (b"checked" in checkbox.split(b">", 1)[0]) == enabled
        assert b"prints after the Announcements" in checkbox.split(b"</label>", 1)[0]

        bulletin = client.get("/weeks/1/bulletin.pdf")
        assert bulletin.status_code == 200
        text = PdfReader(io.BytesIO(bulletin.data)).pages[0].extract_text()
        assert (title in text) == enabled
        if enabled:
            assert text.index("ANNOUNCEMENTS ~ Opening Prayer") < text.index(title)
            assert text.index(title) < text.index("Call to Worship")

        deck = client.get("/weeks/1/grace-presentation.pptx")
        assert deck.status_code == 200
        archive, _presentation, parts = _ordered_slides(deck.data)
        with archive:
            slides = [_normalized_slide_text(ET.fromstring(archive.read(part))) for part in parts]
        assert slides.count(title) == int(enabled)
        call = next(index for index, text in enumerate(slides) if text.startswith("Call to Worship"))
        assert slides[call - 1] == (title if enabled else "")


def test_food_at_grace_appends_table_prayer_between_blank_slides(sample_blob):
    without_food = deepcopy(sample_blob)
    without_food["weekly"]["food_at_grace"] = False
    without_pptx = render_grace_presentation(without_food)
    without_archive, _presentation, without_parts = _ordered_slides(without_pptx)
    without_texts = [
        _normalized_slide_text(ET.fromstring(without_archive.read(part)))
        for part in without_parts
    ]

    with_food = deepcopy(sample_blob)
    with_food["weekly"]["food_at_grace"] = True
    with_pptx = render_grace_presentation(with_food)
    with_archive, _presentation, with_parts = _ordered_slides(with_pptx)
    with_roots = [ET.fromstring(with_archive.read(part)) for part in with_parts]
    with_texts = [_normalized_slide_text(root) for root in with_roots]

    assert len(with_parts) == len(without_parts) + 2
    assert not any("Be present at our table" in text for text in without_texts)
    assert with_texts[-3] == ""
    assert with_texts[-2] == (
        "Be present at our table, Lord; be here and ev'rywhere adored; "
        "These mercies bless, and grant that we May feast in paradise with Thee. Amen."
    )
    assert with_texts[-1] == ""
    assert _shape_font_sizes(with_roots[-2], "Title 1") == {4000}


@pytest.mark.parametrize(
    ("creed", "expected", "excluded"),
    [
        (
            "Apostles' Creed",
            "I believe in God the Father Almighty",
            "I believe in one God, the Father Almighty",
        ),
        (
            "Nicene Creed",
            "I believe in one God, the Father Almighty",
            "Whoever wishes to be saved",
        ),
        (
            "Athanasian Creed",
            "Whoever wishes to be saved",
            "I believe in one God, the Father Almighty",
        ),
    ],
)
@pytest.mark.parametrize("different", [False, True])
def test_selected_creed_uses_its_static_template(sample_blob, creed, expected, excluded, different):
    blob = deepcopy(sample_blob)
    blob["weekly"]["confession_of_faith"] = "" if different else creed
    # An old separate choice must not override the shared selection.
    blob["weekly"]["grace_confession_of_faith"] = creed if different else (
        "Nicene Creed" if creed != "Nicene Creed" else "Athanasian Creed"
    )
    pptx = render_grace_presentation(blob)
    archive, _presentation, parts = _ordered_slides(pptx)
    text = "\n".join(
        _normalized_slide_text(ET.fromstring(archive.read(part))) for part in parts
    )

    assert expected in text
    assert excluded not in text


def test_lesson_heading_rules_cover_all_four_categories():
    references = [
        "Genesis 1:1",
        "Psalm 8",
        "Matthew 28:16-20",
        "John 3:16",
        "Romans 8:1",
        "1 John 4:8",
        "Acts 2:1",
        "Revelation 21:1",
    ]
    script = (
        'import { lessonHeading } from "./scripts/generate_grace_presentation.mjs";'
        f"console.log(JSON.stringify({json.dumps(references)}.map(lessonHeading)));"
    )
    result = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=BASE_DIR,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )

    assert json.loads(result.stdout) == [
        "Old Testament Lesson",
        "Old Testament Lesson",
        "Gospel Lesson",
        "Gospel Lesson",
        "Epistle Lesson",
        "Epistle Lesson",
        "New Testament Lesson",
        "New Testament Lesson",
    ]


def _hymn_slides(hymn):
    script = (
        'import { hymnSlides } from "./scripts/generate_grace_presentation.mjs";'
        f"console.log(JSON.stringify(hymnSlides({json.dumps(hymn)})));"
    )
    result = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=BASE_DIR,
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize(
    ("text", "expected_size"),
    [
        ("\n".join(["A short hymn line."] * 9), 40),
        ("\n".join(["A short hymn line."] * 10), 40),
        ("\n".join(["A long hymn line with many words that must wrap across the slide."] * 8), 26),
        ("\n".join(["i" * 40] * 4), 40),
        ("\n".join(["W" * 40] * 4), 35),
    ],
)
def test_hymn_font_is_capped_at_40_and_reduced_only_when_needed(text, expected_size):
    assert _hymn_slides(text) == [{"text": text, "fontSize": expected_size}]


def test_dense_verse_stays_on_one_slide_and_short_verse_keeps_40_points():
    dense = "\n".join(
        ["1 A readable hymn line."]
        + [f"Another readable hymn line {line}." for line in range(2, 17)]
    )
    short = "2 A short hymn line.\nOne more line."
    assert _hymn_slides(f"{dense}\n\n{short}") == [
        {"text": dense, "fontSize": 26},
        {"text": short, "fontSize": 40},
    ]


def test_hymn_refrain_too_long_for_one_slide_continues_at_40_points():
    verse = "1 A short verse."
    refrain = "\n".join(
        ["Refrain:"] + [f"Refrain line {line}." for line in range(1, 13)]
    )
    slides = _hymn_slides(f"{verse}\n\n{refrain}")
    assert slides[0] == {"text": verse, "fontSize": 40}
    assert len(slides) == 3
    assert all(slide["fontSize"] == 40 for slide in slides)
    assert "\n".join(slide["text"] for slide in slides[1:]) == refrain


def test_have_thine_own_way_keeps_each_eight_line_verse_on_one_slide():
    library = json.loads((BASE_DIR / "static/data/ambassador_hymns.json").read_text())
    slides = _hymn_slides(library["460"])
    assert len(slides) == 4
    assert all(len(slide["text"].splitlines()) == 8 for slide in slides)
    assert all(slide["fontSize"] == 40 for slide in slides)
    assert slides[1]["text"].endswith("As in Thy presence\nHumbly I bow.")
    assert slides[2]["text"].endswith("Touch me and heal me,\nSavior divine!")


def test_every_ambassador_refrain_is_repeated_after_each_verse():
    script = """
import fs from "node:fs";
import { splitHymnSlideTexts, splitHymnVerses } from "./scripts/generate_grace_presentation.mjs";
const library = JSON.parse(fs.readFileSync("static/data/ambassador_hymns.json", "utf8"));
const results = Object.entries(library)
  .filter(([_number, text]) => /(?:^|\\n)Refrain:/i.test(text))
  .map(([number, text]) => ({
    number,
    verses: splitHymnVerses(text).length,
    refrains: splitHymnSlideTexts(text).filter((text) => text.includes("Refrain:")).length,
  }));
console.log(JSON.stringify(results));
"""
    result = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=BASE_DIR,
        text=True,
        capture_output=True,
        check=True,
    )
    results = json.loads(result.stdout)
    assert results
    assert all(item["verses"] > 0 and item["verses"] == item["refrains"] for item in results)


def test_generated_hymn_slides_separate_refrain_before_shrinking_verses(sample_blob):
    blob = deepcopy(sample_blob)
    blob["weekly"]["large_print"]["opening_hymn_text"] = (
        "Refrain:\nSing the whole refrain,\nSing it once again.\n\n"
        "1 First opening verse.\nWith its second line.\n\n"
        "2 Second opening verse.\n" + "\n".join(["An extra verse line."] * 8) + "\n\n"
        "3 Third opening verse.\n" + "\n".join(["A dense verse line."] * 15)
    )
    pptx = render_grace_presentation(blob)
    archive, _presentation, parts = _ordered_slides(pptx)
    roots = [ET.fromstring(archive.read(part)) for part in parts]
    hymn_slides = [
        root for root in roots
        if any(
            phrase in _shape_text(root, "Title 1")
            for phrase in ("opening verse", "Sing the whole refrain")
        )
    ]

    assert len(hymn_slides) == 5
    assert ["Refrain:" in _shape_text(root, "Title 1") for root in hymn_slides] == [
        True, False, True, False, True,
    ]
    assert [_shape_font_sizes(root, "Title 1") for root in hymn_slides] == [
        {4000}, {4000}, {4000}, {2600}, {4000},
    ]
    assert [len(list(root.iter(f"{{{A_NS}}}br"))) for root in hymn_slides] == [5, 8, 2, 15, 2]


def test_scripture_slides_break_at_punctuation_hide_numbers_and_share_font():
    long_verse = " ".join(["Alpha"] * 70)
    second_verse = "Beta remains a complete verse."
    third_verse = "Gamma also remains complete."
    scripture = (
        f"<sup>1</sup>{long_verse} "
        f"<sup>2</sup>{second_verse} "
        f"<sup>3</sup>{third_verse}"
    )
    script = (
        'import { splitScriptureSlideTexts } from "./scripts/generate_grace_presentation.mjs";'
        f"console.log(JSON.stringify(splitScriptureSlideTexts({json.dumps(scripture)})));"
    )
    result = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=BASE_DIR,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    slides = json.loads(result.stdout)

    assert [slide["text"] for slide in slides] == [
        " ".join(["Alpha"] * 50),
        f"{' '.join(['Alpha'] * 20)} {second_verse} {third_verse}",
    ]
    assert slides[0]["fontSize"] == slides[1]["fontSize"] == 40
    assert all("<sup>" not in slide["text"] for slide in slides)
    assert " ".join(slide["text"] for slide in slides) == (
        f"{long_verse} {second_verse} {third_verse}"
    )


def test_scripture_slide_breaks_can_cross_verse_boundaries():
    scripture = (
        "<sup>1</sup>First verse has a short opening, and continues. "
        "<sup>2</sup>Second verse fits on the same slide; still together. "
        "<sup>3</sup>Third verse starts the next slide."
    )
    script = (
        'import { splitScriptureSlideTexts } from "./scripts/generate_grace_presentation.mjs";'
        f"console.log(JSON.stringify(splitScriptureSlideTexts({json.dumps(scripture)}, 110)));"
    )
    result = subprocess.run(
        [shutil.which("node"), "--input-type=module", "-e", script],
        cwd=BASE_DIR,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    slides = json.loads(result.stdout)

    assert len(slides) == 2
    assert "First verse" in slides[0]["text"]
    assert "Second verse" in slides[0]["text"]
    assert slides[1]["text"] == "Third verse starts the next slide."
    assert {slide["fontSize"] for slide in slides} == {40}
