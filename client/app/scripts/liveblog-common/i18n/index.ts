// Catalogs use the `gettextCatalog.setStrings()` shape, so `t()` and the `translate` directive share them.
// No imports: `scripts/i18n/runtime-test.js` runs this module in Node.

type Translation = string | string[];

export type ICatalog = {
    [msgid: string]: Translation | { [context: string]: Translation };
};

export type IParams = { [name: string]: string | number };

export const SOURCE_LANGUAGE = 'en';

// angular-gettext's key for "no msgctxt" in a compiled catalog
const NO_CONTEXT = '$$noContext';

// three plural forms: one, few, other
const THREE_FORM_LANGUAGES = ['cs'];

const LANGUAGE_ALIASES: { [code: string]: string } = { no: 'nb', nn: 'nb' };

const catalogs: { [language: string]: ICatalog } = {};
const listeners: Array<(language: string) => void> = [];
const pluralRulesCache: { [locale: string]: Intl.PluralRules } = {};
let currentLanguage = SOURCE_LANGUAGE;

const baseLanguage = (language: string): string => {
    return language.split(/[_-]/)[0].toLowerCase();
};

/** Catalog code (`pt_BR`, `de_DE`, `xx`) to a BCP 47 locale for `Intl`, moment and angular-i18n. */
export const toLocale = (language: string): string => {
    if (language === 'xx') {
        return SOURCE_LANGUAGE;
    }
    return language.replace('_', '-');
};

export const addCatalog = (language: string, strings: ICatalog): void => {
    catalogs[language] = Object.assign({}, catalogs[language], strings);
};

export const getLanguage = (): string => {
    return currentLanguage;
};

export const setLanguage = (language: string): void => {
    if (language === currentLanguage) {
        return;
    }
    currentLanguage = language;
    listeners.slice().forEach((listener) => listener(language));
};

export const onLanguageChange = (listener: (language: string) => void): () => void => {
    listeners.push(listener);
    return () => {
        const index = listeners.indexOf(listener);

        if (index > -1) {
            listeners.splice(index, 1);
        }
    };
};

/** Exact code first (`de-DE` matches `de_DE`), then the base language (`de_AT` matches `de_DE`). */
export const resolveLanguage = (candidates: Array<string | null | undefined>, available: string[]): string => {
    for (const candidate of candidates) {
        if (!candidate) {
            continue;
        }

        const normalized = candidate.replace('-', '_').toLowerCase();
        const exact = available.find((code) => code.toLowerCase() === normalized);

        if (exact) {
            return exact;
        }

        const base = LANGUAGE_ALIASES[baseLanguage(normalized)] || baseLanguage(normalized);
        const sameBase = available.find((code) => baseLanguage(code) === base);

        if (sameBase) {
            return sameBase;
        }
    }
    return SOURCE_LANGUAGE;
};

/** The `msgstr[i]` index for `n`, in gettext order. */
export const pluralIndex = (language: string, n: number): number => {
    const locale = toLocale(language);

    if (!pluralRulesCache[locale]) {
        pluralRulesCache[locale] = new Intl.PluralRules(locale);
    }

    const category = pluralRulesCache[locale].select(n);

    if (category === 'one') {
        return 0;
    }
    if (THREE_FORM_LANGUAGES.indexOf(baseLanguage(language)) > -1) {
        return category === 'few' ? 1 : 2;
    }
    return 1;
};

const lookup = (language: string, msgid: string): Translation | undefined => {
    const catalog = catalogs[language];
    const entry = catalog && Object.prototype.hasOwnProperty.call(catalog, msgid) ? catalog[msgid] : undefined;

    if (entry && typeof entry === 'object' && !Array.isArray(entry)) {
        return entry[NO_CONTEXT];
    }
    return entry as Translation | undefined;
};

// without `n`, the singular (form 0), as angular-gettext's `getString()` reads it
const translate = (msgid: string, n?: number): string | undefined => {
    // like angular-gettext, `pt_BR` falls back to a `pt` catalog when there is one
    const languages = [currentLanguage, baseLanguage(currentLanguage)];

    for (const language of languages) {
        const entry = lookup(language, msgid);
        const forms = typeof entry === 'string' ? [entry] : entry;
        const form = forms ? forms[n === undefined ? 0 : pluralIndex(language, n)] : undefined;

        if (form) {
            return form;
        }
    }
    return undefined;
};

// unknown names stay as `{{name}}`, so a missing param is visible
const interpolate = (text: string, params?: IParams): string => {
    if (!params) {
        return text;
    }
    return text.replace(/{{\s*([\w$]+)\s*}}/g, (match: string, name: string) => {
        return Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match;
    });
};

/** `msgid` must be a string literal, so `i18n:extract` can find it. */
export const t = (msgid: string, params?: IParams): string => {
    return interpolate(translate(msgid) || msgid, params);
};

/** `{{$count}}` is `n`, as with angular-gettext's `translate-n`, so templates and `tn()` share msgids. */
export const tn = (singular: string, plural: string, n: number, params?: IParams): string => {
    const text = translate(singular, n) || (pluralIndex(SOURCE_LANGUAGE, n) === 0 ? singular : plural);

    return interpolate(text, Object.assign({ $count: n }, params));
};
