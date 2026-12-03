import { setLanguage, toLocale } from './index';
import { CATALOGS, LANGUAGE_NAMES, SHIPPED_LANGUAGES, pickLanguage } from './catalogs';

/**
 * Keeps angular-gettext, `t()`, moment and angular-i18n on one language. Superdesk core also sets
 * the language on IDENTITY_LOADED; this listener is registered after core's, so it wins.
 */
export const i18nRunBlock = [
    '$rootScope', 'gettextCatalog', 'config', 'SESSION_EVENTS', 'tmhDynamicLocale', 'moment',
    ($rootScope, gettextCatalog, config, SESSION_EVENTS, tmhDynamicLocale, moment) => {
        Object.keys(CATALOGS).forEach((language) => {
            gettextCatalog.setStrings(language, CATALOGS[language]);
        });

        const apply = () => {
            const user = $rootScope.currentUser;
            const language = pickLanguage([user && user.language, config.language]);
            const locale = toLocale(language).toLowerCase();

            setLanguage(language);
            gettextCatalog.setCurrentLanguage(language);
            moment.locale(locale);
            tmhDynamicLocale.set(locale);
        };

        // used by the language picker in the user profile
        $rootScope.lbLanguages = SHIPPED_LANGUAGES.map((code) => ({ code: code, nativeName: LANGUAGE_NAMES[code] }));

        // getter/setter for the picker: a profile without a language shows the one it resolves to, and
        // stays empty until the user picks one, so saving other fields does not pin the browser language
        $rootScope.lbProfileLanguage = (user) => (...value: string[]) => {
            if (value.length) {
                user.language = value[0];
            }
            return user.language || pickLanguage([config.language]);
        };

        apply();
        $rootScope.$on(SESSION_EVENTS.IDENTITY_LOADED, apply);
        // saving the profile updates `currentUser` in place without a new IDENTITY_LOADED
        $rootScope.$watch(() => $rootScope.currentUser && $rootScope.currentUser.language, (language, previous) => {
            if (language !== previous) {
                apply();
            }
        });
    },
];

const HTML_ESCAPES: { [char: string]: string } = {
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\'': '&#39;',
};

/**
 * Use on every `translate-params-*` value that is not a literal. angular-gettext inserts params as
 * raw HTML and `$compile`s the result, so user data would become markup and Angular expressions.
 */
export const i18nParamFilter = () => {
    return (value: any): string => {
        if (value === null || value === undefined) {
            return '';
        }
        const escaped = String(value).replace(/[&<>"']/g, (char) => HTML_ESCAPES[char]);

        return '<span ng-non-bindable>' + escaped + '</span>';
    };
};
