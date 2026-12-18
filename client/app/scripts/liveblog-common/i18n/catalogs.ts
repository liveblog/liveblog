import { ICatalog, addCatalog, resolveLanguage, SOURCE_LANGUAGE } from './index';
import csCZ from '../../../../i18n/cs_CZ.po';
import deDE from '../../../../i18n/de_DE.po';
import es419 from '../../../../i18n/es_419.po';
import fi from '../../../../i18n/fi.po';
import fr from '../../../../i18n/fr.po';
import nb from '../../../../i18n/nb.po';
import nl from '../../../../i18n/nl.po';
import ptBR from '../../../../i18n/pt_BR.po';

declare const require: (id: string) => any;

const CATALOGS: { [language: string]: ICatalog } = {
    pt_BR: ptBR,
    es_419: es419,
    de_DE: deDE,
    fr: fr,
    nb: nb,
    fi: fi,
    nl: nl,
    cs_CZ: csCZ,
};

// `xx` pseudo-translates the .pot so unmarked strings stand out. Dev builds only.
if (__I18N_PSEUDO__) {
    // tslint:disable-next-line:no-var-requires
    CATALOGS.xx = require('../../../../i18n/liveblog.pot?pseudo');
}

Object.keys(CATALOGS).forEach((language) => addCatalog(language, CATALOGS[language]));

export { CATALOGS };

/** Languages users can pick. Add a loaded catalog here once it is ready to ship. */
export const SHIPPED_LANGUAGES: string[] = [SOURCE_LANGUAGE, 'pt_BR'].concat(__I18N_PSEUDO__ ? ['xx'] : []);

// native names, never translated
export const LANGUAGE_NAMES: { [language: string]: string } = {
    en: 'English',
    pt_BR: 'Português (Brasil)',
    es_419: 'Español (Latinoamérica)',
    fr: 'Français',
    de_DE: 'Deutsch',
    fi: 'Suomi',
    nl: 'Nederlands',
    nb: 'Norsk bokmål',
    cs_CZ: 'Čeština',
    xx: 'Pseudo-locale (development only)',
};

/** `?lang=` from the page URL or the AngularJS route (`#/liveblog?lang=xx`). */
export const languageFromUrl = (): string | null => {
    const fromSearch = new URLSearchParams(window.location.search).get('lang');
    const hashQuery = window.location.hash.split('?')[1];

    return fromSearch || (hashQuery ? new URLSearchParams(hashQuery).get('lang') : null);
};

/** Resolves the candidates (most important first) against the shipped languages. */
export const pickLanguage = (candidates: Array<string | null | undefined>): string => {
    return resolveLanguage(
        [languageFromUrl()].concat(candidates, Array.from(navigator.languages || [navigator.language])),
        SHIPPED_LANGUAGES
    );
};
