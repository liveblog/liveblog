/* eslint-env node */
/* eslint-disable no-console */

// Builds `i18n/liveblog.pot` from the admin client sources.
//
//   node scripts/i18n/extract.js           write i18n/liveblog.pot
//   node scripts/i18n/extract.js --check   exit 1 when the committed .pot is out of date
//
// angular-gettext-tools reads templates and `gettext()` calls. Scripts are transpiled to ES2017 first:
// its TS parser fails on TypeScript and its JS parser (babylon 6) skips files with newer syntax like `?.`. `t()`/`tn()` calls are found with a TypeScript AST pass.
// References have no line numbers, so the .pot only changes when strings do.

const fs = require('fs');
const path = require('path');
const ts = require('typescript');
const {Extractor} = require('angular-gettext-tools');

const CLIENT_DIR = path.resolve(__dirname, '../..');
const SOURCE_DIR = 'app';
const POT_PATH = path.join(CLIENT_DIR, 'i18n', 'liveblog.pot');
const EXTENSIONS = ['.ng1', '.html', '.js', '.ts', '.tsx'];
const CORE_STRINGS_PATH = path.join(CLIENT_DIR, 'i18n', 'core-strings.txt');

function listSources(dir) {
    const out = [];

    for (const name of fs.readdirSync(path.join(CLIENT_DIR, dir)).sort()) {
        const rel = dir + '/' + name;
        const stat = fs.statSync(path.join(CLIENT_DIR, rel));

        if (stat.isDirectory()) {
            out.push(...listSources(rel));
        } else if (EXTENSIONS.includes(path.extname(name)) && !name.endsWith('.d.ts')) {
            out.push(rel);
        }
    }
    return out;
}

function literalValue(node) {
    if (node && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node))) {
        return node.text;
    }
    return null;
}

// `/// comment` lines above the call, as angular-gettext-tools reads them for `gettext()`
function translatorComments(node, text) {
    const comments = [];
    let current = node;

    while (current && !ts.isSourceFile(current)) {
        for (const range of ts.getLeadingCommentRanges(text, current.pos) || []) {
            const body = text.slice(range.pos, range.end);

            if (body.startsWith('///')) {
                comments.push(body.slice(3).trim());
            }
        }
        if (comments.length || ts.isStatement(current)) {
            break;
        }
        current = current.parent;
    }
    return comments;
}

function extractRuntimeCalls(file, text, extractor, errors) {
    const kind = {'.ts': ts.ScriptKind.TS, '.tsx': ts.ScriptKind.TSX, '.js': ts.ScriptKind.JSX};
    const source = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true, kind[path.extname(file)]);

    const visit = (node) => {
        if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)
            && (node.expression.text === 't' || node.expression.text === 'tn')) {
            const isPlural = node.expression.text === 'tn';
            const singular = literalValue(node.arguments[0]);
            const plural = isPlural ? literalValue(node.arguments[1]) : null;
            const line = source.getLineAndCharacterOfPosition(node.getStart()).line + 1;

            if (singular === null || (isPlural && plural === null)) {
                errors.push(`${file}:${line}: ${node.expression.text}() needs string literals for its message ids`);
            } else {
                extractor.addString({file: file}, singular, plural, translatorComments(node, text).join(', '));
            }
        }
        ts.forEachChild(node, visit);
    };

    visit(source);
}

// The extractor misses `'text' | translate` inside a larger expression, e.g. a ternary.
const PIPED_LITERAL = /(['"])((?:(?!\1)[^\\\n])+)\1\s*\|\s*translate\b/g;

function extractPipedLiterals(file, text, extractor) {
    let match;

    while ((match = PIPED_LITERAL.exec(text)) !== null) {
        extractor.addString({file: file}, match[2].trim());
    }
}

function extract() {
    const extractor = new Extractor({lineNumbers: false, extensions: {ng1: 'html', html: 'html', js: 'js'}});
    const errors = [];

    for (const file of listSources(SOURCE_DIR)) {
        const text = fs.readFileSync(path.join(CLIENT_DIR, file), 'utf8');
        const ext = path.extname(file);

        if (ext === '.ng1' || ext === '.html') {
            extractor.parse(file, text);
            extractPipedLiterals(file, text, extractor);
        } else {
            const js = ts.transpileModule(text, {
                fileName: file,
                compilerOptions: {
                    allowJs: true,
                    jsx: ts.JsxEmit.React,
                    target: ts.ScriptTarget.ES2017,
                    module: ts.ModuleKind.ESNext,
                },
            }).outputText;

            // the `.js` suffix makes the extractor use its JS parser; it is removed from references below
            extractor.parse(file + '.js', js);
            extractRuntimeCalls(file, text, extractor, errors);
        }
    }

    if (errors.length) {
        throw new Error(errors.join('\n'));
    }

    // Superdesk core strings the UI shows; see the header of core-strings.txt
    fs.readFileSync(CORE_STRINGS_PATH, 'utf8').split('\n')
        .forEach((line) => {
            if (line.trim() === '' || line.startsWith('#')) {
                return;
            }
            const [msgid, comment] = line.split(' /// ');

            const extractedComment = comment ? comment.trim() : undefined;

            extractor.addString({file: 'i18n/core-strings.txt'}, msgid.trim(), null, extractedComment);
        });

    extractor.options.postProcess = (po) => {
        po.items.forEach((item) => {
            item.references = item.references.map((ref) => ref.replace(/\.(tsx?|js)\.js$/, '.$1'));
            item.references = Array.from(new Set(item.references)).sort();
        });
    };

    return extractor.toString() + '\n';
}

function main() {
    const check = process.argv.includes('--check');
    let pot;

    try {
        pot = extract();
    } catch (err) {
        console.error(err.message);
        process.exit(1);
    }

    const count = (pot.match(/^msgid /mg) || []).length - 1;

    if (check) {
        const current = fs.existsSync(POT_PATH) ? fs.readFileSync(POT_PATH, 'utf8') : '';

        if (current !== pot) {
            console.error('i18n/liveblog.pot is out of date. Run `npm run i18n:extract` and commit the result.');
            process.exit(1);
        }
        console.log(`i18n/liveblog.pot is up to date (${count} messages).`);
        return;
    }

    fs.mkdirSync(path.dirname(POT_PATH), {recursive: true});
    fs.writeFileSync(POT_PATH, pot);
    console.log(`Wrote i18n/liveblog.pot (${count} messages).`);
}

if (require.main === module) {
    main();
}

module.exports = {extract};
