import { createElement, Fragment, ReactNode, useEffect, useState } from 'react';
import { getLanguage, onLanguageChange } from './index';

/** Re-renders on a language change. Needed in React roots: they mount before the profile language is known. */
export const useLanguage = (): string => {
    const [language, setLanguageState] = useState(getLanguage());

    useEffect(() => {
        // the language may have changed between render and this effect
        setLanguageState(getLanguage());
        return onLanguageChange(setLanguageState);
    }, []);

    return language;
};

/** Renders `t('See <plans>pricing plans</plans>')` as nodes, each tag through `tags[name]`. */
export const renderTags = (text: string, tags: { [name: string]: (children: string) => ReactNode }): ReactNode[] => {
    const nodes: ReactNode[] = [];
    const pattern = /<(\w+)>(.*?)<\/\1>/g;
    let last = 0;
    let match = pattern.exec(text);

    while (match) {
        if (match.index > last) {
            nodes.push(text.slice(last, match.index));
        }
        const render = tags[match[1]];

        nodes.push(createElement(Fragment, { key: nodes.length }, render ? render(match[2]) : match[2]));
        last = match.index + match[0].length;
        match = pattern.exec(text);
    }
    if (last < text.length) {
        nodes.push(text.slice(last));
    }
    return nodes;
};
