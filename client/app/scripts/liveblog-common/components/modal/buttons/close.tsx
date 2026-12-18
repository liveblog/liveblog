import React from 'react';
import ModalContext from '../context';
import { t } from 'liveblog-common/i18n';

interface IProps {
    text?: string;
}

const CloseBtn: React.SFC<IProps> = (props) => {
    return (
        <ModalContext.Consumer>
            {({ closeModal }) => (
                <button
                    onClick={closeModal}
                    type="button"
                    className="btn"
                    data-dismiss="modal"
                    aria-label={t('Close')}
                >
                    <span aria-hidden="true">{props.text || t('Close')}</span>
                </button>
            )}
        </ModalContext.Consumer>
    );
};

export default CloseBtn;
