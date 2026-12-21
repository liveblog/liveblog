import React from 'react';
import { t } from '../liveblog-common/i18n';
import { Icon } from './icons';
import buttonStyles from './DiscButton.module.scss';

interface IProps {
    expanded: boolean;
    controls: string;
    // Hides the focus ring while the user works with a pointer (`usePointerModality`).
    pointer: boolean;
    onToggle: () => void;
}

export const HelpButton = React.forwardRef<HTMLButtonElement, IProps>(
    ({ expanded, controls, pointer, onToggle }, ref) => (
        <button
            ref={ref}
            className={buttonStyles.button}
            type="button"
            aria-label={t('Help')}
            title={t('Help')}
            aria-expanded={expanded}
            aria-controls={expanded ? controls : undefined}
            data-testid="help-button"
            data-pointer={pointer ? '' : undefined}
            onClick={onToggle}
        >
            <span className={buttonStyles.disc}>
                <Icon name="help" size={20} />
            </span>
        </button>
    )
);

HelpButton.displayName = 'HelpButton';
