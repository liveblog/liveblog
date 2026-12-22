import React from 'react';
import { t } from '../../liveblog-common/i18n';
import { setUiRefreshEnabled } from '../../liveblog-ui-refresh/ui-refresh';
import { Icon, IconName } from '../shared/icons';
import card from '../shared/MenuCard.module.scss';

interface IProps {
    id: string;
    onClose: () => void;
    onAbout: () => void;
}

const externalLink = (href: string, icon: IconName, label: string, onClose: () => void) => (
    <a className={card.item} href={href} target="_blank" rel="noopener noreferrer" onClick={onClose}>
        <span className={card.icon}><Icon name={icon} /></span>
        {label}
        <span className={card.external}><Icon name="external" size={14} /></span>
        <span className={card.visuallyHidden}>{t('(opens in a new tab)')}</span>
    </a>
);

export const HelpMenu: React.FunctionComponent<IProps> = ({ id, onClose, onAbout }) => (
    <div id={id} className={card.menu} role="group" aria-label={t('Help')} data-testid="help-menu">
        {externalLink('https://liveblog.pro/helpdesk', 'lifebuoy', t('Helpdesk'), onClose)}
        {externalLink('https://github.com/liveblog/liveblog', 'github', 'Github', onClose)}
        <button
            className={card.item}
            type="button"
            onClick={() => {
                onClose();
                onAbout();
            }}
        >
            <span className={card.icon}><Icon name="info" /></span>
            {t('About')}
        </button>
        <div className={card.rule} />
        <button
            className={card.item}
            type="button"
            data-testid="ui-refresh-toggle"
            onClick={() => {
                onClose();
                setUiRefreshEnabled(false);
            }}
        >
            <span className={card.icon}><Icon name="undo" /></span>
            {t('Back to the classic look')}
        </button>
    </div>
);
