/* eslint-env node */
/* eslint-disable no-console */

// Tests for `liveblog-common/i18n/index.ts` in plain Node (part of `npm run i18n:check`).

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const ts = require('typescript');

function loadRuntime() {
    const file = path.resolve(__dirname, '../../app/scripts/liveblog-common/i18n/index.ts');
    const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
        compilerOptions: {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2017},
    }).outputText;
    const mod = {exports: {}};

    new Function('module', 'exports', js)(mod, mod.exports);
    return mod.exports;
}

// Plural formulas copied from angular-gettext 2.3.10 (`gettextPlurals` in
// node_modules/angular-gettext/dist/angular-gettext.js), which decides the form templates use.
const GETTEXT_PLURALS = {
    en: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
    de_DE: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
    nl: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
    fi: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
    nb: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
    fr: (n) => (n > 1 ? 1 : 0),
    pt_BR: (n) => (n > 1 ? 1 : 0),
    cs_CZ: (n) => ((n == 1) ? 0 : (n >= 2 && n <= 4) ? 1 : 2), // eslint-disable-line eqeqeq
    ro: (n) => (n == 1 ? 0 : (n == 0 || (n % 100 > 0 && n % 100 < 20)) ? 1 : 2), // eslint-disable-line eqeqeq
    xx: (n) => (n != 1 ? 1 : 0), // eslint-disable-line eqeqeq
};

const tests = [];
const test = (name, fn) => tests.push({name, fn});

test('plural index matches angular-gettext for every target language', () => {
    const i18n = loadRuntime();
    const numbers = [];

    for (let n = 0; n <= 1200; n++) {
        numbers.push(n);
    }
    numbers.push(1000000, 1000001, 2000000);

    for (const [language, formula] of Object.entries(GETTEXT_PLURALS)) {
        for (const n of numbers) {
            assert.strictEqual(i18n.pluralIndex(language, n), formula(n), `${language}, n=${n}`);
        }
    }
});

test('t() returns the msgid without a catalog and interpolates params', () => {
    const i18n = loadRuntime();

    assert.strictEqual(i18n.t('Save'), 'Save');
    assert.strictEqual(i18n.t('Hello {{name}}', {name: 'Ana'}), 'Hello Ana');
    assert.strictEqual(i18n.t('Hello {{ name }}', {name: 'Ana'}), 'Hello Ana');
    assert.strictEqual(i18n.t('Hello {{name}}', {}), 'Hello {{name}}');
    assert.strictEqual(i18n.t('{{a}} and {{a}}', {a: 1}), '1 and 1');
});

test('t() uses the current language and falls back to English', () => {
    const i18n = loadRuntime();

    i18n.addCatalog('pt_BR', {'Save': 'Salvar', 'Hello {{name}}': 'Olá {{name}}', 'Post': {verb: 'Publicar'}});
    i18n.setLanguage('pt_BR');
    assert.strictEqual(i18n.t('Save'), 'Salvar');
    assert.strictEqual(i18n.t('Hello {{name}}', {name: 'Ana'}), 'Olá Ana');
    assert.strictEqual(i18n.t('Cancel'), 'Cancel');
    assert.strictEqual(i18n.t('Post'), 'Post', 'context-only entries do not answer context-less lookups');
    i18n.setLanguage('en');
    assert.strictEqual(i18n.t('Save'), 'Save');
});

test('tn() picks the plural form and sets $count', () => {
    const i18n = loadRuntime();

    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 1), '1 post');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 0), '0 posts');
    assert.strictEqual(i18n.tn('{{$count}} post in {{blog}}', '{{$count}} posts in {{blog}}', 3, {blog: 'B'}),
        '3 posts in B');

    i18n.addCatalog('cs_CZ', {'{{$count}} post': ['{{$count}} příspěvek', '{{$count}} příspěvky', '{{$count}} příspěvků']});
    i18n.setLanguage('cs_CZ');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 1), '1 příspěvek');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 3), '3 příspěvky');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 5), '5 příspěvků');
    assert.strictEqual(i18n.tn('{{$count}} blog', '{{$count}} blogs', 5), '5 blogs');

    i18n.addCatalog('ro', {'{{$count}} post': ['o postare', '{{$count}} postări', '{{$count}} de postări']});
    i18n.setLanguage('ro');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 1), 'o postare');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 19), '19 postări');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 20), '20 de postări');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 101), '101 postări');

    i18n.addCatalog('pt_BR', {'{{$count}} post': ['{{$count}} post', '{{$count}} posts']});
    i18n.setLanguage('pt_BR');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 0), '0 post');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 2), '2 posts');
});

test('resolveLanguage maps browser and profile codes to catalog codes', () => {
    const i18n = loadRuntime();
    const available = ['en', 'pt_BR', 'fr', 'de_DE', 'fi', 'nl', 'nb', 'cs_CZ', 'ro'];
    const cases = {
        'de-DE': 'de_DE', 'de': 'de_DE', 'de-AT': 'de_DE', 'de_DE': 'de_DE',
        'pt-BR': 'pt_BR', 'pt': 'pt_BR', 'no': 'nb', 'nb-NO': 'nb', 'nn': 'nb',
        'cs': 'cs_CZ', 'fr-CA': 'fr', 'en-US': 'en', 'es': 'en', 'ro-RO': 'ro',
    };

    for (const [input, expected] of Object.entries(cases)) {
        assert.strictEqual(i18n.resolveLanguage([input], available), expected, input);
    }
    assert.strictEqual(i18n.resolveLanguage([null, '', 'es', 'de-DE'], available), 'de_DE');
    assert.strictEqual(i18n.resolveLanguage(['de_DE'], ['en']), 'en');
    assert.strictEqual(i18n.toLocale('pt_BR'), 'pt-BR');
    assert.strictEqual(i18n.toLocale('xx'), 'en');
});

test('onLanguageChange fires on change only and can unsubscribe', () => {
    const i18n = loadRuntime();
    const seen = [];
    const off = i18n.onLanguageChange((language) => seen.push(language));

    i18n.setLanguage('fr');
    i18n.setLanguage('fr');
    off();
    i18n.setLanguage('en');
    assert.deepStrictEqual(seen, ['fr']);
});

let failed = 0;

for (const {name, fn} of tests) {
    try {
        fn();
        console.log('ok   ' + name);
    } catch (err) {
        failed++;
        console.log('FAIL ' + name + '\n     ' + err.message);
    }
}

process.exit(failed ? 1 : 0);
