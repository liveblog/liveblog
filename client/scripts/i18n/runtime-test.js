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

// angular-gettext's `gettextPlurals`, which decides the plural form templates use
function loadGettextPlurals() {
    const factories = {};
    const module = {
        constant: () => module, directive: () => module, filter: () => module, run: () => module,
        factory: (name, fn) => {
            factories[name] = Array.isArray(fn) ? fn[fn.length - 1] : fn;
            return module;
        },
    };

    new Function('angular', fs.readFileSync(require.resolve('angular-gettext/dist/angular-gettext.js'), 'utf8'))(
        {module: () => module});
    return factories.gettextPlurals();
}

// the codes of `LANGUAGE_NAMES` in catalogs.ts, so every language users can see is covered
function catalogLanguages() {
    const file = path.resolve(__dirname, '../../app/scripts/liveblog-common/i18n/catalogs.ts');
    const block = fs.readFileSync(file, 'utf8').match(/LANGUAGE_NAMES[^=]*=\s*{([^}]*)}/)[1];

    return Array.from(block.matchAll(/^\s*(\w+):/mg), (match) => match[1]);
}

const tests = [];
const test = (name, fn) => tests.push({name, fn});

test('plural index matches angular-gettext for every language in LANGUAGE_NAMES', () => {
    const i18n = loadRuntime();
    const gettextPlurals = loadGettextPlurals();
    const languages = catalogLanguages();
    const numbers = [];

    for (let n = 0; n <= 1200; n++) {
        numbers.push(n);
    }
    numbers.push(1000000, 1000001, 2000000);

    assert.ok(languages.length > 1, 'LANGUAGE_NAMES not found in catalogs.ts');
    for (const language of languages) {
        for (const n of numbers) {
            assert.strictEqual(i18n.pluralIndex(language, n), gettextPlurals(language, n), `${language}, n=${n}`);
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
    i18n.addCatalog('ja', {'Save': '保存'});
    i18n.setLanguage('ja');
    assert.strictEqual(i18n.t('Save'), '保存', 'the singular does not depend on plural rules');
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

    i18n.addCatalog('pt_BR', {'{{$count}} post': ['{{$count}} post', '{{$count}} posts']});
    i18n.setLanguage('pt_BR');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 0), '0 post');
    assert.strictEqual(i18n.tn('{{$count}} post', '{{$count}} posts', 2), '2 posts');
});

test('resolveLanguage maps browser and profile codes to catalog codes', () => {
    const i18n = loadRuntime();
    const available = ['en', 'pt_BR', 'fr', 'de_DE', 'fi', 'nl', 'nb', 'cs_CZ'];
    const cases = {
        'de-DE': 'de_DE', 'de': 'de_DE', 'de-AT': 'de_DE', 'de_DE': 'de_DE',
        'pt-BR': 'pt_BR', 'pt': 'pt_BR', 'no': 'nb', 'nb-NO': 'nb', 'nn': 'nb',
        'cs': 'cs_CZ', 'fr-CA': 'fr', 'en-US': 'en', 'es': 'en',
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
