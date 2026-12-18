import _ from 'lodash';
import {t, getLanguage, onLanguageChange} from 'liveblog-common/i18n';

// Sir Trevor texts we show, as `t()` msgids. Sir Trevor's `__name__` placeholders are written as `{{name}}`.
const strings = () => ({
    general: {
        delete: t('Delete?'),
        drop: t('Drag {{block}} here'),
        paste: t('Or paste URL here'),
        upload: t('Select from folder'),
        close: t('close'),
        position: t('Position'),
        wait: t('Please wait...'),
        link: t('Enter a link'),
    },
    errors: {
        title: t('You have the following errors:'),
        validation_fail: t('{{type}} block is invalid'),
        block_empty: t('{{name}} must not be empty'),
        type_missing: t('You must have a block of type {{type}}'),
        required_type_empty: t('A required block type {{type}} is empty'),
        load_fail: t('There was a problem loading the contents of the document'),
    },
    blocks: {
        text: {title: t('Text')},
        quote: {title: t('Quote'), credit_field: t('Credit')},
        image: {title: t('Image'), upload_error: t('There was a problem with your upload')},
        video: {title: t('Video')},
    },
});

const toSirTrevorPlaceholders = (tree) => _.mapValues(tree, (value) => (
    _.isString(value) ? value.replace(/{{\s*(\w+)\s*}}/g, '__$1__') : toSirTrevorPlaceholders(value)
));

let english = null;

function applyLanguage(SirTrevor) {
    const language = getLanguage();

    // Sir Trevor has no fallback (a missing key renders empty), so each language gets the full English tree
    english = english || _.cloneDeep(SirTrevor.Locales.en);
    SirTrevor.Locales[language] = _.merge(_.cloneDeep(english), toSirTrevorPlaceholders(strings()));
    SirTrevor.LANGUAGE = language;
}

/** Keeps Sir Trevor's texts in the current `t()` language. */
export function bindSirTrevorLanguage(SirTrevor) {
    applyLanguage(SirTrevor);
    onLanguageChange(() => applyLanguage(SirTrevor));
}

/** Texts looked up on every read: blocks are defined at startup, before the user's language is known. */
export const defineLazyTexts = (Block, texts) => {
    Object.keys(texts).forEach((name) => {
        Object.defineProperty(Block.prototype, name, {get: texts[name], configurable: true});
    });
};
