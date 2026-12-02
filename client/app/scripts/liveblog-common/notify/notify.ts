import type { ITimeoutService, IScope } from 'angular';
import notifyTemplate from 'scripts/liveblog-common/notify/views/notify.ng1';
import { t } from 'liveblog-common/i18n';

interface IMessage {
    id: string;
    type: string;
    msg: string;
    options: object;
}

class NotifyService {
    private $timeout: ITimeoutService;

    private savingMessageId: string | null = null;
    private ttls: { [key: string]: number } = {
        info: 3000,
        success: 3000,
        warning: 5000,
        error: 8000,
    };

    messages: IMessage[] = [];

    constructor($timeout: ITimeoutService) {
        this.$timeout = $timeout;
    }

    private generateId(): string {
        return Math.random().toString(36)
            .substr(2, 9);
    }

    private addMessageGeneric = (type: string, msg: string, ttl?: number, options: object = {}): string => {
        // prevent adding the same message more than once
        const existingMsg = this.messages.find((message) => message.msg === msg);

        if (existingMsg) {
            return existingMsg.id;
        }

        const id = this.generateId();
        const expiry = ttl ?? this.ttls[type];

        this.messages.push({ id, type, msg, options });

        if (expiry) {
            this.$timeout(() => {
                this.removeById(id);
            }, expiry);
        }

        return id;
    }

    removeById = (id: string) => {
        const index = this.messages.findIndex((message) => message.id === id);

        if (index !== -1) {
            this.messages.splice(index, 1);
        }
    }

    // called by superdesk-core, e.g. after saving a user profile
    pop = () => {
        return this.messages.pop();
    }

    info = (text: string, ttl?: number, options: object = {}) => {
        return this.addMessageGeneric('info', text, ttl, options);
    }

    success = (text: string, ttl?: number, options: object = {}) => {
        return this.addMessageGeneric('success', text, ttl, options);
    }

    warning = (text: string, ttl?: number, options: object = {}) => {
        return this.addMessageGeneric('warning', text, ttl, options);
    }

    error = (text: string, ttl?: number, options: object = {}) => {
        return this.addMessageGeneric('error', text, ttl, options);
    }

    startSaving = (saveMsg: string) => {
        this.savingMessageId = this.addMessageGeneric('info', saveMsg ?? t('Saving...'));
    }

    stopSaving = () => {
        if (this.savingMessageId) {
            this.removeById(this.savingMessageId);
            this.savingMessageId = null;
        }
    }
}

angular.module('superdesk.core.notify', ['superdesk.core.translate'])
    .service('notify', ['$timeout', NotifyService])
    .directive('sdNotify', ['notify', (notify: NotifyService) => {
        return {
            scope: true,
            templateUrl: notifyTemplate,
            link: (scope: IScope | any) => {
                scope.messages = notify.messages;
                scope.notify = notify;
            },
        };
    }]);
