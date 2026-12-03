#!/usr/bin/env node
/* eslint-disable no-console */

// Fills empty `msgstr`s of `i18n/<lang>.po` from a JSON map. Entries that already have a
// translation are never touched.
//
// Keys of the JSON map:
//
//   "Save"                      singular entry without context
//   "Save|plural"               plural entry (value: a string for form 0, or {"0": "...", "1": "..."})
//   "Preview|ctxt:button"       singular entry with `msgctxt "button"`
//   "{{$count}} post|ctxt:list|plural"  plural entry with `msgctxt "list"`
//
// Without a `|ctxt:` key, the plain key fills the entry in every context.

const fs = require('fs');
const path = require('path');

const lang = (process.argv[2] || '').trim();
const translationsFile = process.argv[3];
const poFileOverride = process.argv[4];

if (!lang || !translationsFile) {
    console.error('Usage: npm run i18n:apply -- <lang> <translations.json> [po-file]');
    console.error('  <lang>             PO filename stem, e.g. uk_UA, ja, es (resolves to i18n/<lang>.po)');
    console.error('  <translations.json> JSON map of msgid -> translation (see the header of this script for the key forms,');
    console.error('                     e.g. "<msgid>|plural", "<msgid>|ctxt:<context>")');
    console.error('  [po-file]          optional explicit PO path, overrides i18n/<lang>.po');
    process.exit(1);
}

if (!/^[A-Za-z0-9_.@-]+$/.test(lang)) {
    console.error(`Invalid language code: ${lang}`);
    process.exit(1);
}

const poFilePath = poFileOverride || path.join(__dirname, '..', '..', 'i18n', `${lang}.po`);

if (!fs.existsSync(translationsFile)) {
    console.error(`Translations file not found: ${translationsFile}`);
    process.exit(1);
}

if (!fs.existsSync(poFilePath)) {
    console.error(`PO file not found: ${poFilePath}`);
    process.exit(1);
}

const translations = JSON.parse(fs.readFileSync(translationsFile, 'utf8'));
const content = fs.readFileSync(poFilePath, 'utf8');
const lines = content.split(/\r?\n/);

function extractQuoted(s) {
    const m = s.match(/^"(.*)"$/);

    return m ? m[1] : null;
}

// Decode PO string escapes in a single left-to-right pass so an escaped
// backslash (\\) is consumed before the following character is interpreted.
function unesc(s) {
    let out = '';

    for (let k = 0; k < s.length; k++) {
        if (s[k] !== '\\' || k === s.length - 1) {
            out += s[k];
            continue;
        }
        const next = s[++k];

        if (next === 'n') {
            out += '\n';
        } else if (next === 't') {
            out += '\t';
        } else {
            out += next;
        }
    }

    return out;
}

function esc(s) {
    return s.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\t/g, '\\t')
        .replace(/\n/g, '\\n');
}

// Append a continuation line value to the field currently being parsed.
function appendContinuation(entry, field, val) {
    if (field === 'msgctxt') {
        entry.msgctxt += val;
    } else if (field === 'msgid') {
        entry.msgid += val;
    } else if (field === 'msgid_plural') {
        entry.msgidPlural += val;
    } else if (field === 'msgstr') {
        entry.msgstr += val;
    } else if (field && field.startsWith('msgstr_')) {
        const idx = parseInt(field.split('_')[1], 10);

        entry.msgstrPluralMap[idx] += val;
    }
}

function parseEntry(entryLines, start) {
    const entry = {
        msgctxt: null,
        msgid: null,
        msgidPlural: null,
        msgstr: null,
        msgstrPluralMap: {},
        msgstrLine: -1,
        msgstrPluralLines: {},
        obsolete: false,
    };
    let field = null;

    for (let j = 0; j < entryLines.length; j++) {
        const el = entryLines[j];
        const absLine = start + j;

        // Do not touch obsolete entries (#~ ...)
        if (el.startsWith('#~')) {
            entry.obsolete = true;
            field = null;
        } else if (el.startsWith('#')) {
            field = null;
        } else if (el.startsWith('msgctxt ')) {
            field = 'msgctxt';
            entry.msgctxt = unesc(extractQuoted(el.substring(8)) || '');
        } else if (el.startsWith('msgid_plural ')) {
            field = 'msgid_plural';
            entry.msgidPlural = unesc(extractQuoted(el.substring(13)) || '');
        } else if (el.startsWith('msgid ')) {
            field = 'msgid';
            entry.msgid = unesc(extractQuoted(el.substring(6)) || '');
        } else if (el.match(/^msgstr\[\d+\] /)) {
            const idx = parseInt(el.match(/^msgstr\[(\d+)\]/)[1], 10);

            field = 'msgstr_' + idx;
            entry.msgstrPluralMap[idx] = unesc(extractQuoted(el.substring(el.indexOf('"'))) || '');
            entry.msgstrPluralLines[idx] = absLine;
        } else if (el.startsWith('msgstr ')) {
            field = 'msgstr';
            entry.msgstr = unesc(extractQuoted(el.substring(7)) || '');
            entry.msgstrLine = absLine;
        } else if (el.startsWith('"')) {
            appendContinuation(entry, field, unesc(extractQuoted(el) || ''));
        }
    }

    return entry;
}

const entries = [];
let i = 0;

while (i < lines.length) {
    if (lines[i].trim() === '') {
        i++;
        continue;
    }

    const start = i;

    while (i < lines.length && lines[i].trim() !== '') {
        i++;
    }

    const entry = parseEntry(lines.slice(start, i), start);

    if (entry.msgid !== null && !entry.obsolete) {
        entries.push(entry);
    }
}

let applied = 0;
let skippedNonEmpty = 0;

// Translation for `entry`: the key with its context first, then the plain key.
function lookup(entry, suffix) {
    if (entry.msgctxt) {
        const withContext = translations[`${entry.msgid}|ctxt:${entry.msgctxt}${suffix}`];

        if (withContext) {
            return withContext;
        }
    }
    return translations[entry.msgid + suffix];
}

// Fill a plural entry from a "msgid|plural" translation, leaving non-empty slots untouched.
function applyPlural(entry) {
    let trans = lookup(entry, '|plural');

    if (!trans) {
        return;
    }
    if (typeof trans === 'string') {
        trans = {'0': trans};
    }
    for (const [idx, value] of Object.entries(trans)) {
        const numIdx = parseInt(idx, 10);
        const current = entry.msgstrPluralMap[numIdx];

        if (current === '') {
            lines[entry.msgstrPluralLines[numIdx]] = `msgstr[${numIdx}] "${esc(value)}"`;
            applied++;
        } else if (current !== undefined) {
            skippedNonEmpty++;
        }
    }
}

// Fill a singular entry, leaving an existing non-empty translation untouched.
function applySingular(entry) {
    const trans = lookup(entry, '');

    if (!trans) {
        return;
    }
    if (entry.msgstr === '') {
        lines[entry.msgstrLine] = `msgstr "${esc(trans)}"`;
        applied++;
    } else {
        skippedNonEmpty++;
    }
}

for (const entry of entries) {
    if (entry.msgid === '') {
        continue; // Skip header
    }
    if (entry.msgidPlural !== null) {
        applyPlural(entry);
    } else if (entry.msgstr !== null) {
        applySingular(entry);
    }
}

fs.writeFileSync(poFilePath, lines.join('\n'));
console.log(`Language: ${lang}`);
console.log(`PO file: ${poFilePath}`);
console.log(`Applied: ${applied}`);
console.log(`Skipped (non-empty): ${skippedNonEmpty}`);
console.log(`Total translations provided: ${Object.keys(translations).length}`);
