import angular from 'angular';
import React from 'react';
import ReactDOM from 'react-dom';
import ModalContext from 'liveblog-common/components/modal/context';
import withModalContext from 'liveblog-common/components/modal/withContext';
import Modal from 'liveblog-common/components/modal/modal';
import { t } from 'liveblog-common/i18n';

interface IInactivityModalProps {
    onKeepWorking: () => void;
    onSaveAndClose: () => void;
    onClose: () => void;
}

class InactivityModal extends React.Component<IInactivityModalProps> {
    handleKeepWorking(closeModal: () => void) {
        this.props.onKeepWorking();
        closeModal();
    }

    handleSaveAndClose(closeModal: () => void) {
        this.props.onSaveAndClose();
        closeModal();
    }

    handleClose(closeModal: () => void) {
        this.props.onClose();
        closeModal();
    }

    modalActions() {
        return (
            <React.Fragment>
                <ModalContext.Consumer>
                    {({ closeModal }) => (
                        <React.Fragment>
                            <button
                                onClick={() => this.handleKeepWorking(closeModal)}
                                className="btn btn--primary"
                            >{t('Keep working on it')}</button>

                            <button
                                onClick={() => this.handleSaveAndClose(closeModal)}
                                className="btn btn--primary"
                            >{t('Save and Close')}</button>

                            <button
                                onClick={() => this.handleClose(closeModal)}
                                className="btn"
                            >{t('Close Without Saving')}</button>
                        </React.Fragment>
                    )}
                </ModalContext.Consumer>
            </React.Fragment>
        );
    }

    render() {
        // eslint-disable-next-line max-len
        const bodyText = t('The current post has been inactive in the editor for some time so the warning message of being edited by you has been removed. Please be careful about saving the post as the work from other users in this post could get overwritten.');

        const footerBtns = this.modalActions();

        return (
            <Modal
                title={t('Inactivity Alert')}
                modalClass="inactivity-modal"
                body={bodyText}
                footer={footerBtns}
            />
        );
    }
}

export default angular.module('liveblog.edit.components.inactivityModal', [])
    .factory('InactivityModal', () => {
        class InactiveModal {
            initialIcon: string;
            favicon: JQuery<HTMLElement>;
            mountPoint: HTMLElement;
            instance: any;

            constructor(props: IInactivityModalProps) {
                this.favicon = $('link[rel="icon"]');
                this.initialIcon = this.favicon.attr('href');

                const mountPoint = document.createElement('div');
                const WrappedModal = withModalContext<IInactivityModalProps>(InactivityModal);

                document.body.appendChild(mountPoint);
                this.mountPoint = mountPoint;

                this.instance = ReactDOM.render(<WrappedModal {...props} />, mountPoint) as any;
            }

            open = () => {
                this.instance.openModal();
            }

            iconTabAlert = () => {
                this.favicon.attr('href', 'favicon-alert.ico');
            }

            resetBrowserTab = () => {
                this.favicon.attr('href', this.initialIcon);
            }

            destroy = () => {
                ReactDOM.unmountComponentAtNode(this.mountPoint);
            }
        }

        return InactiveModal;
    });
