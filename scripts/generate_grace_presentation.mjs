#!/usr/bin/env node

import fs from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

import AutomizerPackage from "pptx-automizer";

const Automizer = AutomizerPackage.default;
const { modify } = AutomizerPackage;

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));
const APP_DIR = path.dirname(SCRIPT_DIR);
const TEMPLATE_DIR = path.join(APP_DIR, "presentation_templates");
const ROOT_TEMPLATE = "empty-root.pptx";
const BAPTISM_TEMPLATE = "normal-apostles-baptism.pptx";
const COMMUNION_TEMPLATE = "normal-apostles-communion.pptx";
const ADVENT_TEMPLATE = "lighting-of-the-advent-candle.pptx";

const CREED_TEMPLATES = {
  "Apostles' Creed": {
    file: "normal-apostles.pptx",
    creedSlides: [33, 34, 35],
    postCreedBlank: 36,
    gloria: 37,
    specialMusic: 38,
    preSermonHymnBlank: 39,
    sermonHymnTitle: 40,
    sermonHymnVerse: 41,
    preSermonBlank: 44,
    sermon: 45,
    preClosingHymnBlank: 46,
    closingHymnTitle: 47,
    closingHymnVerse: 48,
    postClosingHymnBlank: 53,
    doxology: 54,
    finalBlank: 55,
  },
  "Nicene Creed": {
    file: "normal-nicene.pptx",
    creedSlides: [33, 34, 35, 36, 37, 38],
    postCreedBlank: 39,
    gloria: 40,
    specialMusic: 41,
    preSermonHymnBlank: 42,
    sermonHymnTitle: 43,
    sermonHymnVerse: 44,
    preSermonBlank: 47,
    sermon: 48,
    preClosingHymnBlank: 49,
    closingHymnTitle: 50,
    closingHymnVerse: 51,
    postClosingHymnBlank: 56,
    doxology: 57,
    finalBlank: 58,
  },
  "Athanasian Creed": {
    file: "normal-athanasian.pptx",
    creedSlides: [
      33, 34, 35, 36, 37, 38, 39, 40, 41,
      42, 43, 44, 45, 46, 47, 48, 49,
    ],
    postCreedBlank: 50,
    gloria: 51,
    specialMusic: 52,
    preSermonHymnBlank: 53,
    sermonHymnTitle: 54,
    sermonHymnVerse: 55,
    preSermonBlank: 58,
    sermon: 59,
    preClosingHymnBlank: 60,
    closingHymnTitle: 61,
    closingHymnVerse: 62,
    postClosingHymnBlank: 67,
    doxology: 68,
    finalBlank: 69,
  },
};

const COMMON = {
  blank: 1,
  callTitle: 2,
  callBody: 3,
  postCallBlank: 5,
  numberedHymnTitle: 6,
  openingHymnVerse: 7,
  postOpeningHymnBlank: 11,
  confessionSlides: [12, 13, 14, 15, 16],
  memoryTitle: 17,
  memoryBody: 18,
  postMemoryBlank: 19,
  firstLessonTitle: 20,
  firstLessonBody: 21,
  postFirstLessonBlank: 25,
  secondLessonTitle: 26,
  secondLessonBody: 27,
  postSecondLessonBlank: 31,
  gospelResponse: 32,
};

const TABLE_PRAYER = [
  "Be present at our table, Lord;",
  "be here and ev'rywhere adored;",
  "These mercies bless, and grant that we",
  "May feast in paradise with Thee.",
  "Amen.",
].join("\n");

const OLD_TESTAMENT_BOOKS = new Set([
  "genesis", "exodus", "leviticus", "numbers", "deuteronomy", "joshua",
  "judges", "ruth", "1 samuel", "2 samuel", "1 kings", "2 kings",
  "1 chronicles", "2 chronicles", "ezra", "nehemiah", "esther", "job",
  "psalm", "psalms", "proverbs", "ecclesiastes", "song of solomon",
  "song of songs", "isaiah", "jeremiah", "lamentations", "ezekiel",
  "daniel", "hosea", "joel", "amos", "obadiah", "jonah", "micah",
  "nahum", "habakkuk", "zephaniah", "haggai", "zechariah", "malachi",
]);

const GOSPEL_BOOKS = new Set(["matthew", "mark", "luke", "john"]);

const EPISTLE_BOOKS = new Set([
  "romans", "1 corinthians", "2 corinthians", "galatians", "ephesians",
  "philippians", "colossians", "1 thessalonians", "2 thessalonians",
  "1 timothy", "2 timothy", "titus", "philemon", "hebrews", "james",
  "1 peter", "2 peter", "1 john", "2 john", "3 john", "jude",
]);

const BOOK_ALIASES = new Map([
  ["gen", "genesis"], ["ex", "exodus"], ["exod", "exodus"],
  ["lev", "leviticus"], ["num", "numbers"], ["deut", "deuteronomy"],
  ["josh", "joshua"], ["judg", "judges"], ["1 sam", "1 samuel"],
  ["2 sam", "2 samuel"], ["1 kgs", "1 kings"], ["2 kgs", "2 kings"],
  ["1 chr", "1 chronicles"], ["2 chr", "2 chronicles"],
  ["neh", "nehemiah"], ["esth", "esther"], ["ps", "psalm"],
  ["prov", "proverbs"], ["eccl", "ecclesiastes"], ["song", "song of songs"],
  ["isa", "isaiah"], ["jer", "jeremiah"], ["lam", "lamentations"],
  ["ezek", "ezekiel"], ["dan", "daniel"], ["hos", "hosea"],
  ["obad", "obadiah"], ["hab", "habakkuk"], ["zeph", "zephaniah"],
  ["zech", "zechariah"], ["mal", "malachi"], ["matt", "matthew"],
  ["mk", "mark"], ["lk", "luke"], ["jn", "john"], ["acts", "acts"],
  ["rom", "romans"], ["1 cor", "1 corinthians"], ["2 cor", "2 corinthians"],
  ["gal", "galatians"], ["eph", "ephesians"], ["phil", "philippians"],
  ["col", "colossians"], ["1 thess", "1 thessalonians"],
  ["2 thess", "2 thessalonians"], ["1 tim", "1 timothy"],
  ["2 tim", "2 timothy"], ["tit", "titus"], ["phlm", "philemon"],
  ["heb", "hebrews"], ["jas", "james"], ["1 pet", "1 peter"],
  ["2 pet", "2 peter"], ["1 jn", "1 john"], ["2 jn", "2 john"],
  ["3 jn", "3 john"], ["rev", "revelation"],
]);

function parseArgs(argv) {
  const args = {};
  for (let index = 0; index < argv.length; index += 1) {
    const value = argv[index];
    if (value === "--output") {
      args.output = argv[index + 1];
      index += 1;
    } else {
      throw new Error(`Unknown argument: ${value}`);
    }
  }
  if (!args.output) throw new Error("--output is required");
  return args;
}

async function readStdin() {
  const chunks = [];
  for await (const chunk of process.stdin) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

function normalizeBookName(reference) {
  const cleaned = plainText(reference)
    .toLowerCase()
    .replace(/[–—]/g, "-")
    .replace(/^the\s+/, "")
    .replace(/\./g, "")
    .replace(/\s+/g, " ")
    .trim();
  const match = cleaned.match(/^((?:[123]\s*)?[a-z]+(?:\s+of\s+[a-z]+|\s+[a-z]+)?)(?=\s+\d|\s*$)/);
  const candidate = match ? match[1].replace(/^(\d)([a-z])/, "$1 $2") : cleaned;
  return BOOK_ALIASES.get(candidate) ?? candidate;
}

export function lessonHeading(reference) {
  const book = normalizeBookName(reference);
  if (GOSPEL_BOOKS.has(book)) return "Gospel Lesson";
  if (EPISTLE_BOOKS.has(book)) return "Epistle Lesson";
  if (OLD_TESTAMENT_BOOKS.has(book)) return "Old Testament Lesson";
  return "New Testament Lesson";
}

function decodeEntities(text) {
  const named = {
    amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ",
    ldquo: "“", rdquo: "”", lsquo: "‘", rsquo: "’", ndash: "–", mdash: "—",
  };
  return text
    .replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (match, entity) => {
      if (entity.startsWith("#x")) return String.fromCodePoint(parseInt(entity.slice(2), 16));
      if (entity.startsWith("#")) return String.fromCodePoint(parseInt(entity.slice(1), 10));
      return named[entity.toLowerCase()] ?? match;
    });
}

export function plainText(value) {
  return decodeEntities(String(value ?? ""))
    .replace(/<\s*br\s*\/?\s*>/gi, "\n")
    .replace(/<\s*\/\s*(?:p|div)\s*>/gi, "\n")
    .replace(/<[^>]*>/g, "")
    .replace(/\r\n?/g, "\n")
    .replace(/[ \t]+\n/g, "\n")
    .replace(/\n[ \t]+/g, "\n")
    .trim();
}

export function displayReference(value) {
  return plainText(value)
    .replace(/\s*\((?=[^)]*(?:G-pg|Z-pg))[^)]*\)\s*$/i, "")
    .trim();
}

export function memoryVerseText(value) {
  const withoutVerseNumbers = String(value ?? "")
    .replace(/<sup\b[^>]*>[\s\S]*?<\/sup>/gi, "")
    .replace(
      /<span\b[^>]*class\s*=\s*["'][^"']*\bverse(?:-number|-num)?\b[^"']*["'][^>]*>[\s\S]*?<\/span>/gi,
      "",
    )
    .replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹]+/g, "");
  return plainText(withoutVerseNumbers)
    .replace(/^\s*\d{1,3}(?:[.:])?\s+(?=\p{L})/u, "")
    .trim();
}

export function splitProse(value, maxChars) {
  const text = plainText(value).replace(/\s+/g, " ").trim();
  if (!text) return [];
  const words = text.split(" ");
  const chunks = [];
  let current = "";
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (current && candidate.length > maxChars) {
      chunks.push(current);
      current = word;
    } else {
      current = candidate;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

export function splitHymnVerses(value) {
  return hymnSections(value).verses;
}

function hymnSections(value) {
  const text = plainText(value);
  if (!text) return { verses: [], refrain: "" };
  const refrainBlocks = [];
  const verseBlocks = [];
  for (const block of text.split(/\n\s*\n+/).map((item) => item.trim()).filter(Boolean)) {
    if (/^(?:refrain|chorus)\s*:?\s*(?:\n|$)/i.test(block)) {
      refrainBlocks.push(block);
    } else {
      verseBlocks.push(block);
    }
  }
  let verses = verseBlocks;
  if (verses.length === 1) {
    verses = verses[0].split(/\n(?=\s*\d+\s+)/).map((verse) => verse.trim()).filter(Boolean);
  }
  return { verses, refrain: refrainBlocks.join("\n") };
}

function splitHymnLines(lines, maxChars, maxLines) {
  const slides = [];
  const fittedLines = lines.flatMap((line) => (
    line.length > maxChars ? splitProse(line, maxChars) : [line]
  ));
  let current = [];
  for (const line of fittedLines) {
    const candidate = [...current, line].join("\n");
    if (current.length && (current.length >= maxLines || candidate.length > maxChars)) {
      slides.push(current);
      current = [line];
    } else {
      current.push(line);
    }
  }
  if (current.length) slides.push(current);

  // Avoid a single-line continuation slide. Moving the prior line forward
  // preserves the verse wording and usually keeps its final poetic couplet
  // together. Respect the character limit in the unusual case of two very
  // long wrapped lines.
  if (slides.length > 1 && slides.at(-1).length === 1) {
    const previous = slides.at(-2);
    const orphan = slides.at(-1);
    const rebalanced = [previous.at(-1), orphan[0]].join("\n");
    if (previous.length > 1 && rebalanced.length <= maxChars) {
      orphan.unshift(previous.pop());
    }
  }
  return slides;
}

function formatVerseAndRefrain(verseLines, refrainLines, maxTotalLines) {
  const contentLines = verseLines.length + refrainLines.length;
  const targetLines = Math.min(maxTotalLines, contentLines + 1);
  const blankLines = Math.max(1, targetLines - contentLines);
  return `${verseLines.join("\n")}${"\n".repeat(blankLines + 1)}${refrainLines.join("\n")}`;
}

// Advance widths of Franklin Gothic Medium, the font in the hymn templates.
// Values are font units (2048 per em), in order from ASCII space through ~.
const HYMN_GLYPH_WIDTHS = [
  512, 564, 775, 1201, 1201, 1580, 1468, 438, 601, 601, 1201, 1201, 493, 493, 493, 981,
  1201, 1201, 1201, 1201, 1201, 1201, 1201, 1201, 1201, 1201, 493, 493, 1201, 1201, 1201, 1027,
  1469, 1235, 1244, 1186, 1341, 1099, 1040, 1315, 1313, 546, 761, 1257, 1021, 1640, 1331, 1318,
  1227, 1318, 1316, 1170, 990, 1218, 1107, 1809, 1160, 1113, 1091, 601, 981, 601, 1024, 1024,
  1024, 1107, 1103, 954, 1103, 1074, 647, 1061, 1110, 501, 501, 1090, 501, 1782, 1109, 1083,
  1103, 1109, 679, 930, 660, 1105, 910, 1427, 904, 905, 857, 601, 1024, 601, 1201,
];
const HYMN_PUNCTUATION = {
  "‘": 494, "’": 494, "“": 768, "”": 768, "–": 1200, "—": 1366, "…": 1517,
};
const HYMN_EM = 2048;
// The font's ascender and descender together, as a fraction of one em.
const HYMN_LINE_HEIGHT = 2322 / HYMN_EM;
const DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main";

function hymnWordWidths(word) {
  return Array.from(word.normalize("NFD").replace(/\p{M}/gu, ""), (character) => (
    HYMN_GLYPH_WIDTHS[character.codePointAt(0) - 32] ?? HYMN_PUNCTUATION[character] ?? HYMN_EM
  ));
}

function hymnWrappedLines(words, maxWidth) {
  let lines = 1;
  let used = 0;
  for (const glyphs of words) {
    const width = glyphs.reduce((sum, glyph) => sum + glyph, 0);
    const gap = used ? HYMN_GLYPH_WIDTHS[0] : 0;
    if (used + gap + width <= maxWidth) {
      used += gap + width;
      continue;
    }
    if (used) lines += 1;
    used = 0;
    for (const glyph of glyphs) {
      if (used && used + glyph > maxWidth) {
        lines += 1;
        used = 0;
      }
      used += glyph;
    }
  }
  return lines;
}

export function hymnSlideFontSize(value, { widthPoints = 630, heightPoints = 478 } = {}) {
  const lines = String(value ?? "").split("\n").map((line) => (
    line.trim().split(/\s+/).filter(Boolean).map(hymnWordWidths)
  ));
  let low = 1;
  let high = Math.floor(heightPoints / (HYMN_LINE_HEIGHT * lines.length));
  while (low < high) {
    const size = Math.ceil((low + high) / 2);
    const maxWidth = (widthPoints * HYMN_EM) / size;
    const wrappedCount = lines.reduce((total, words) => total + hymnWrappedLines(words, maxWidth), 0);
    if (wrappedCount * size * HYMN_LINE_HEIGHT <= heightPoints) {
      low = size;
    } else {
      high = size - 1;
    }
  }
  return low;
}

export function splitScriptureVerses(value) {
  const marker = "\uE000";
  let detectedMarker = false;
  const insertMarker = () => {
    detectedMarker = true;
    return marker;
  };
  let marked = String(value ?? "")
    .replace(/<sup\b[^>]*>\s*\d{1,3}[a-z]?\s*<\/sup>/gi, insertMarker)
    .replace(
      /<span\b[^>]*class\s*=\s*["'][^"']*\bverse(?:-number|-num|num)?\b[^"']*["'][^>]*>[\s\S]*?<\/span>/gi,
      insertMarker,
    )
    .replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹]+/g, insertMarker);
  marked = plainText(marked);
  marked = marked.replace(
    /(^|\n)\s*\d{1,3}[a-z]?(?:[.:])?\s+(?=\p{L}|["'“‘])/gu,
    (_match, prefix) => `${prefix}${insertMarker()}`,
  );
  marked = marked.replace(
    /([.!?;:])\s+\d{1,3}[a-z]?(?:[.:])?\s+(?=[A-Z“‘])/g,
    (_match, punctuation) => `${punctuation} ${insertMarker()}`,
  );

  const sourceUnits = detectedMarker
    ? marked.split(marker)
    : marked.split(/\n\s*\n+/);
  return sourceUnits
    .map((verse) => verse.replace(/\s+/g, " ").trim())
    .map((verse) => verse.replace(/^\d{1,3}[a-z]?(?:[.:])?\s+/, ""))
    .filter(Boolean);
}

export function scriptureSlideFontSize() {
  return 40;
}

function splitScripturePhrases(value, hardMaxChars = 300) {
  const text = splitScriptureVerses(value).join(" ");
  if (!text) return [];

  const phrases = [];
  const punctuation = /[.!?;:,](?:["'”’)\]]*)?(?=\s|$)/gu;
  let start = 0;
  for (const match of text.matchAll(punctuation)) {
    const end = match.index + match[0].length;
    const phrase = text.slice(start, end).trim();
    if (phrase) phrases.push(phrase);
    start = end;
  }
  const remainder = text.slice(start).trim();
  if (remainder) phrases.push(remainder);

  // Split exceptionally long phrases so the text fits at a fixed 40 pt.
  return phrases.flatMap((phrase) => (
    phrase.length > hardMaxChars ? splitProse(phrase, hardMaxChars) : [phrase]
  ));
}

export function splitScriptureSlideTexts(value, maxGroupChars = 300) {
  maxGroupChars = Math.min(maxGroupChars, 300);
  const phrases = splitScripturePhrases(value, maxGroupChars);
  const texts = [];
  let current = "";
  for (const phrase of phrases) {
    const candidate = current ? `${current} ${phrase}` : phrase;
    if (current.length && candidate.length > maxGroupChars) {
      texts.push(current);
      current = phrase;
    } else {
      current = candidate;
    }
  }
  if (current) texts.push(current);
  if (!texts.length) return [];

  const fontSize = scriptureSlideFontSize();
  return texts.map((text) => ({ text, fontSize }));
}

export function splitHymnSlideTexts(value, maxChars = 650, maxLines = 16) {
  const { verses, refrain } = hymnSections(value);
  if (!verses.length) return [];
  const slides = [];
  if (!refrain) {
    for (const verse of verses) {
      const lines = verse.split("\n").map((line) => line.trim()).filter(Boolean);
      for (const chunk of splitHymnLines(lines, maxChars, maxLines)) {
        slides.push(chunk.join("\n"));
      }
    }
    return slides;
  }

  const refrainLines = refrain.split("\n").map((line) => line.trim()).filter(Boolean);
  const maxTotalLines = Math.max(maxLines, 14);
  const maxTotalChars = Math.max(maxChars, 520);
  const maxVerseLines = Math.max(1, maxTotalLines - refrainLines.length - 1);
  const maxVerseChars = Math.max(80, maxTotalChars - refrain.length - 2);
  for (const verse of verses) {
    const lines = verse.split("\n").map((line) => line.trim()).filter(Boolean);
    for (const chunk of splitHymnLines(lines, maxVerseChars, maxVerseLines)) {
      slides.push(formatVerseAndRefrain(chunk, refrainLines, maxTotalLines));
    }
  }
  return slides;
}

function replaceLiteral(search, replacement) {
  return (element) => {
    const nodes = element.getElementsByTagName("a:t");
    const textNodes = [];
    for (let index = 0; index < nodes.length; index += 1) {
      const node = nodes.item(index);
      if (node) textNodes.push(node);
    }
    const combined = textNodes.map((node) => node.textContent ?? "").join("");
    const start = combined.indexOf(search);
    if (start < 0) throw new Error(`Template text not found: ${search}`);
    const end = start + search.length;
    let cursor = 0;
    let inserted = false;
    for (const node of textNodes) {
      const original = node.textContent ?? "";
      const nodeStart = cursor;
      const nodeEnd = cursor + original.length;
      cursor = nodeEnd;
      if (nodeEnd <= start || nodeStart >= end) continue;
      const prefix = nodeStart < start ? original.slice(0, start - nodeStart) : "";
      const suffix = nodeEnd > end ? original.slice(end - nodeStart) : "";
      if (!inserted) {
        node.textContent = `${prefix}${replacement}${suffix}`;
        inserted = true;
      } else {
        node.textContent = suffix;
      }
    }
  };
}

function setElementText(shapeName, text) {
  return (slide) => slide.modifyElement(shapeName, [modify.setText(text)]);
}

function setFontSize(fontSize) {
  const size = String(Math.round(fontSize * 100));
  return (element) => {
    for (const tag of ["a:rPr", "a:defRPr", "a:endParaRPr"]) {
      const nodes = element.getElementsByTagName(tag);
      for (let index = 0; index < nodes.length; index += 1) {
        nodes.item(index)?.setAttribute("sz", size);
      }
    }
  };
}

function setElementTextAndFont(shapeName, text, fontSize) {
  return (slide) => slide.modifyElement(
    shapeName,
    [modify.setText(text), setFontSize(fontSize)],
  );
}

function replaceElementText(shapeName, replacements) {
  return (slide) => slide.modifyElement(
    shapeName,
    replacements.map(([search, replacement]) => replaceLiteral(search, replacement)),
  );
}

function composeCallbacks(...callbacks) {
  return (slide) => {
    for (const callback of callbacks) callback(slide);
  };
}

function addSlide(presentation, number, callback, source = "source") {
  presentation.addSlide(source, number, callback);
}

function addHymnTitle(
  presentation,
  hymn,
  numberedSlide,
  unnumberedSlide,
  sourceNumber,
  sourceTitle,
) {
  const number = plainText(hymn?.num);
  const title = plainText(hymn?.title);
  if (!title) throw new Error("Each Grace hymn needs a title before generating the PowerPoint.");
  if (number) {
    addSlide(
      presentation,
      numberedSlide,
      replaceElementText("Title 1", [[sourceNumber, `#${number}`], [sourceTitle, title]]),
    );
  } else {
    addSlide(
      presentation,
      unnumberedSlide,
      replaceElementText("Title 1", [["Speak, O Lord", title]]),
    );
  }
}

function setHymnLyrics(element, text, fontSize) {
  const [first, ...rest] = text.split("\n");
  modify.setText(first)(element);
  const paragraph = element.getElementsByTagName("a:p").item(0);
  const run = paragraph.getElementsByTagName("a:r").item(0);
  const end = paragraph.getElementsByTagName("a:endParaRPr").item(0);
  const oldBreaks = Array.from(paragraph.getElementsByTagName("a:br"));
  for (const lineBreak of oldBreaks) paragraph.removeChild(lineBreak);
  for (const line of rest) {
    const lineBreak = element.ownerDocument.createElementNS(DRAWING_NS, "a:br");
    lineBreak.appendChild(run.getElementsByTagName("a:rPr").item(0).cloneNode(true));
    paragraph.insertBefore(lineBreak, end);
    if (line) {
      const nextRun = run.cloneNode(true);
      nextRun.getElementsByTagName("a:t").item(0).textContent = line;
      paragraph.insertBefore(nextRun, end);
    }
  }
  setFontSize(fontSize)(element);
}

function addHymnVerses(presentation, text, sourceSlide) {
  const verses = splitHymnSlideTexts(text);
  if (!verses.length) throw new Error("Each Grace hymn needs at least one verse for the PowerPoint.");
  let fontSize;
  for (const verse of verses) {
    addSlide(presentation, sourceSlide, (slide) => slide.modifyElement("Title 1", [
      (element) => {
        const shapeProperties = element.getElementsByTagName("p:spPr").item(0);
        const extent = shapeProperties.getElementsByTagName("a:ext").item(0);
        // Convert EMUs to points and leave room for the text-box insets.
        const width = Number(extent.getAttribute("cx")) / 12700 - 18;
        const height = Number(extent.getAttribute("cy")) / 12700 - 8;
        fontSize ??= verses.reduce(
          (smallest, lyrics) => Math.min(smallest, hymnSlideFontSize(lyrics, {
            widthPoints: width, heightPoints: height,
          })),
          Infinity,
        );
        setHymnLyrics(element, verse, fontSize);
      },
    ]));
  }
}

function requireText(value, label) {
  const text = plainText(value);
  if (!text) throw new Error(`${label} is required before generating the PowerPoint.`);
  return text;
}

export async function generatePresentation(blob, outputPath) {
  const weekly = blob?.weekly ?? {};
  const largePrint = weekly?.large_print ?? {};
  const creed = weekly.confession_of_faith === ""
    ? weekly.grace_confession_of_faith
    : weekly.confession_of_faith;
  const template = CREED_TEMPLATES[creed];
  if (!template) throw new Error("Select the Apostles’, Nicene, or Athanasian Creed for Grace before generating the PowerPoint. When Different is selected, use Confession for Grace (PowerPoint).");

  const lessonTexts = [
    largePrint.first_lesson_text,
    largePrint.second_lesson_text,
    ...(weekly.additional_lesson_texts ?? []).map(([, text]) => text),
  ];
  const lessons = (weekly.scripture_lessons ?? []).map(([ref], index) => {
    const reference = requireText(ref, `Scripture lesson ${index + 1} reference`);
    const chunks = splitScriptureSlideTexts(lessonTexts[index]);
    if (!chunks.length) {
      throw new Error(`Full scripture text for ${reference} is required before generating the PowerPoint.`);
    }
    return { reference, heading: lessonHeading(reference), chunks };
  });
  if (!lessons.length) throw new Error("Add a Scripture lesson reference before generating the PowerPoint.");
  const sermonReference = requireText(
    displayReference(weekly.sermon_text),
    "Sermon scripture reference",
  );
  const callReference = requireText(weekly.call_to_worship, "Call to Worship reference");
  const callChunks = splitScriptureSlideTexts(largePrint.call_to_worship_text, 340);
  const memoryReference = requireText(weekly.memory_verse_ref, "Memory Verse reference");
  const memoryChunks = splitScriptureSlideTexts(weekly.memory_verse_text, 300);
  if (!callChunks.length) throw new Error("Call to Worship full text is required before generating the PowerPoint.");
  if (!memoryChunks.length) throw new Error("Memory Verse text is required before generating the PowerPoint.");
  const outputDir = path.dirname(outputPath);
  const outputName = path.basename(outputPath);
  await fs.mkdir(outputDir, { recursive: true });

  const automizer = new Automizer({
    templateDir: TEMPLATE_DIR,
    outputDir,
    autoImportSlideMasters: true,
    removeExistingSlides: false,
    cleanup: true,
    cleanupPlaceholders: false,
    compression: 6,
    verbosity: 0,
  });
  const presentation = automizer
    .loadRoot(ROOT_TEMPLATE)
    .load(template.file, "source")
    .load(BAPTISM_TEMPLATE, "baptism")
    .load(COMMUNION_TEMPLATE, "communion");

  // The neutral root contributes the opening blank slide. Keeping it avoids
  // dangling root-slide relationships in older PowerPoint runtimes.
  if (weekly.advent_candle_lighting) {
    presentation.load(ADVENT_TEMPLATE, "advent");
    addSlide(presentation, 1, undefined, "advent");
  }
  addSlide(
    presentation,
    COMMON.callTitle,
    replaceElementText("Rectangle 3", [["Psalm 18:1-6", callReference]]),
  );
  for (const chunk of callChunks) {
    addSlide(
      presentation,
      COMMON.callBody,
      setElementTextAndFont("Content Placeholder 2", chunk.text, chunk.fontSize),
    );
  }
  addSlide(presentation, COMMON.postCallBlank);

  addHymnTitle(
    presentation,
    weekly.opening_hymn?.grace,
    COMMON.numberedHymnTitle,
    template.sermonHymnTitle,
    "#143",
    "Christ Is Made The Sure Foundation",
  );
  addHymnVerses(presentation, largePrint.opening_hymn_text, COMMON.openingHymnVerse);
  addSlide(presentation, COMMON.postOpeningHymnBlank);

  if (weekly.baptism?.enabled) {
    const baptismName = plainText(weekly.baptism?.text);
    addSlide(
      presentation,
      12,
      replaceElementText("Title 1", [["Alora Christensen", baptismName]]),
      "baptism",
    );
    addSlide(presentation, 13, undefined, "baptism");
  }

  for (const slideNumber of COMMON.confessionSlides) addSlide(presentation, slideNumber);

  addSlide(
    presentation,
    COMMON.memoryTitle,
    replaceElementText("Title 1", [["Haggai 1:5", memoryReference]]),
  );
  for (const chunk of memoryChunks) {
    addSlide(
      presentation,
      COMMON.memoryBody,
      composeCallbacks(
        (slide) => slide.modifyElement("Title 1", [
          replaceLiteral("Haggai 1:5", memoryReference),
          setFontSize(chunk.fontSize),
          (element) => {
            for (const properties of element.getElementsByTagName("a:rPr")) {
              properties.setAttribute("b", "0");
            }
          },
        ]),
        (slide) => slide.modifyElement("Content Placeholder 2", [
          replaceLiteral(
            "Now, therefore, thus says the Lord of hosts: Consider your ways. ",
            chunk.text,
          ),
          setFontSize(chunk.fontSize),
        ]),
      ),
    );
  }
  addSlide(presentation, COMMON.postMemoryBlank);

  for (const [index, lesson] of lessons.entries()) {
    const first = index === 0;
    const replacements = first
      ? [["Old Testament Lesson", lesson.heading], ["Job 38:4-18", lesson.reference]]
      : [["Gospel Lesson", lesson.heading], ["Matthew 14:22-33", lesson.reference]];
    addSlide(
      presentation,
      first ? COMMON.firstLessonTitle : COMMON.secondLessonTitle,
      replaceElementText(first ? "Content Placeholder 2" : "Title 1", replacements),
    );
    for (const chunk of lesson.chunks) {
      addSlide(
        presentation,
        first ? COMMON.firstLessonBody : COMMON.secondLessonBody,
        composeCallbacks(
          replaceElementText("Title 1", replacements),
          setElementTextAndFont("Content Placeholder 2", chunk.text, chunk.fontSize),
        ),
      );
    }
    addSlide(
      presentation,
      first && lessons.length > 1 ? COMMON.postFirstLessonBlank : COMMON.postSecondLessonBlank,
    );
  }
  addSlide(presentation, COMMON.gospelResponse);

  for (const slideNumber of template.creedSlides) addSlide(presentation, slideNumber);
  addSlide(presentation, template.postCreedBlank);
  addSlide(presentation, template.gloria);
  addSlide(presentation, template.specialMusic);
  addSlide(presentation, template.preSermonHymnBlank);

  addHymnTitle(
    presentation,
    weekly.sermon_hymn?.grace,
    template.closingHymnTitle,
    template.sermonHymnTitle,
    "#154",
    "Jesus Shall Reign",
  );
  addHymnVerses(presentation, largePrint.sermon_hymn_text, template.sermonHymnVerse);
  addSlide(presentation, template.preSermonBlank);
  addSlide(
    presentation,
    template.sermon,
    replaceElementText("Title 1", [["Romans 10:5-17", sermonReference]]),
  );
  addSlide(presentation, template.preClosingHymnBlank);

  addHymnTitle(
    presentation,
    weekly.closing_hymn?.grace,
    template.closingHymnTitle,
    template.sermonHymnTitle,
    "#154",
    "Jesus Shall Reign",
  );
  addHymnVerses(presentation, largePrint.closing_hymn_text, template.closingHymnVerse);
  addSlide(presentation, template.postClosingHymnBlank);

  if (weekly.communion?.enabled && weekly.communion?.grace) {
    addSlide(
      presentation,
      54,
      undefined,
      "communion",
    );
    addSlide(presentation, 55, undefined, "communion");
  }

  addSlide(presentation, template.doxology);
  addSlide(presentation, template.finalBlank);
  if (weekly.food_at_grace) {
    addSlide(
      presentation,
      template.doxology,
      setElementTextAndFont("Title 1", TABLE_PRAYER, 40),
    );
    addSlide(presentation, template.finalBlank);
  }
  await presentation.write(outputName);
  return outputPath;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const input = JSON.parse(await readStdin());
  await generatePresentation(input, path.resolve(args.output));
  process.stdout.write(`${JSON.stringify({ ok: true, output: path.resolve(args.output) })}\n`);
}

const invokedDirectly = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (invokedDirectly) {
  main().catch((error) => {
    process.stderr.write(`${error?.stack ?? error}\n`);
    process.exitCode = 1;
  });
}
