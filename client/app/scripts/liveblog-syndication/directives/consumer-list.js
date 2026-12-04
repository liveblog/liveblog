import consumerListItemTpl from 'scripts/liveblog-syndication/views/consumer-list-item.ng1';
import {t} from 'liveblog-common/i18n';

consumerList.$inject = ['api', 'notify', 'modal', '$http', 'config'];

export default function consumerList(api, notify, modal, $http, config) {
    return {
        templateUrl: consumerListItemTpl,
        scope: {
            roles: '=',
            consumers: '=',
            selected: '=',
            done: '=',
        },
        link: function(scope, elem, attrs) {
            scope.select = function(consumer) {
                scope.selected = consumer;
            };

            // It's called disable, but really, it deletes the consumer
            scope.disable = function(e, consumerToRemove) {
                e.stopPropagation();

                modal.confirm(t('Are you sure you want to remove this consumer?'))
                    .then(() => api.consumers.remove(consumerToRemove))
                    .then((result) => {
                        angular.forEach(scope.consumers, (consumer, i) => {
                            if (consumer._id === consumerToRemove._id) {
                                scope.consumers.splice(i, 1);
                            }
                        });
                    })
                    .catch((err) => {
                        if (err.data && err.data._message) {
                            notify.error(err.data._message);
                        }
                    });
            };

            scope.updateApiKey = function(e, consumer) {
                e.stopPropagation();

                /* eslint-disable max-len */
                modal.confirm(t(
                    'When refreshing the API key, please be aware that syndication will fail, until the new key has been copied to the consumer instance! Are you sure you want to refresh the API key?'
                ))
                /* eslint-enable max-len */
                    .then(() => api.save('consumers', consumer, {api_key: ''}))
                    .then((result) => {
                        notify.success(t('API key updated.'));
                    })
                    .catch((err) => {
                        if (err) {
                            notify.error(err.data._error.message || t('Fatal error!'));
                        }
                    });
            };

            scope.checkOnlineStatus = function(e, consumer) {
                e.stopPropagation();

                $http({
                    url: `${config.server.url}/consumers/${consumer._id}/check_connection`,
                    method: 'GET',
                    headers: {
                        'Content-Type': 'application/json;charset=utf-8',
                    },
                });
            };

            scope.$on('consumers', (e, data) => {
                if (scope.consumers
                    && scope.consumers.length > 0
                    && data.consumer
                    && _.has(data.consumer, 'webhook_enabled')) {
                    scope.consumers = scope.consumers.map((consumer) => {
                        if (consumer._id === data.consumer._id) {
                            consumer.webhook_enabled = data.consumer.webhook_enabled;

                            scope.$apply(() => {
                                if (consumer.webhook_enabled) {
                                    notify.success(t('{{name}} is online', {name: consumer.name}));
                                } else {
                                    notify.error(t('{{name}} is offline', {name: consumer.name}));
                                }
                            });
                        }

                        return consumer;
                    });
                }
            });
        },
    };
}
