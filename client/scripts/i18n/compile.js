/* eslint-env node */
/* eslint-disable no-console */

// Compiles `i18n/*.po` to the `gettextCatalog.setStrings()` shape. Untranslated and fuzzy entries
// are left out, so they fall back to English. webpack uses it through `loaders/po-loader.js`;
// run directly, it validates every .po file.

const fs = require('fs');
const path = require('path');
// The package entry point also loads the extractor, whose TS parser prints a version warning.
const Compiler = require('angular-gettext-tools/lib/compile');
const PO = require('pofile');

const I18N_DIR = path.resolve(__dirname, '../../i18n');

function compilePo(content) {
    const catalog = PO.parse(content);
    const language = catalog.headers.Language;

    if (!language) {
        throw new Error('missing the `Language` header');
    }

    const compiled = JSON.parse(new Compiler({format: 'json'}).convertPo([content]));

    return {language: language, strings: compiled[language] || {}};
}

const ACCENTED = {
    a: 'à', b: 'ƀ', c: 'ç', d: 'ð', e: 'é', f: 'ƒ', g: 'ĝ', h: 'ĥ', i: 'î', j: 'ĵ', k: 'ķ', l: 'ļ', m: 'ɱ',
    n: 'ñ', o: 'ö', p: 'þ', q: 'ǫ', r: 'ŕ', s: 'š', t: 'ţ', u: 'û', v: 'ṽ', w: 'ŵ', x: 'ẋ', y: 'ý', z: 'ž',
    A: 'À', B: 'Ɓ', C: 'Ç', D: 'Ð', E: 'É', F: 'Ƒ', G: 'Ĝ', H: 'Ĥ', I: 'Î', J: 'Ĵ', K: 'Ķ', L: 'Ļ', M: 'Ṁ',
    N: 'Ñ', O: 'Ö', P: 'Þ', Q: 'Ǫ', R: 'Ŕ', S: 'Š', T: 'Ţ', U: 'Û', V: 'Ṽ', W: 'Ŵ', X: 'Ẋ', Y: 'Ý', Z: 'Ž',
};

// leaves `{{placeholders}}`, tags and entities alone
function pseudo(text) {
    const accented = text
        .split(/({{[^}]*}}|<[^>]*>|&[a-zA-Z#0-9]+;)/)
        .map((part, i) => (i % 2 === 1 ? part : part.replace(/[a-zA-Z]/g, (c) => ACCENTED[c])))
        .join('');

    return '[' + accented + ']';
}

// The dev-only `xx` catalog: every msgid of the .pot, pseudo-translated.
function pseudoCatalog(potContent) {
    const po = PO.parse(potContent);

    po.headers.Language = 'xx';
    po.items.forEach((item) => {
        item.msgstr = item.msgid_plural ? [pseudo(item.msgid), pseudo(item.msgid_plural)] : [pseudo(item.msgid)];
    });
    return compilePo(po.toString()).strings;
}

function poFiles() {
    return fs.readdirSync(I18N_DIR).filter((name) => name.endsWith('.po')).sort();
}

function main() {
    let failed = false;

    for (const name of poFiles()) {
        try {
            const {language, strings} = compilePo(fs.readFileSync(path.join(I18N_DIR, name), 'utf8'));

            if (name !== language + '.po') {
                throw new Error(`the \`Language\` header is "${language}"; the file must be named ${language}.po`);
            }
            console.log(`${name}: ${Object.keys(strings).length} translated messages`);
        } catch (err) {
            console.error(`${name}: ${err.message}`);
            failed = true;
        }
    }

    if (failed) {
        process.exit(1);
    }
}

if (require.main === module) {
    main();
}

module.exports = {compilePo, pseudo, pseudoCatalog};
