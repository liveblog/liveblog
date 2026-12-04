import listViewTpl from 'scripts/liveblog-freetypes/views/list.ng1';
import {t} from 'liveblog-common/i18n';

LiveblogFreetypesController.$inject = [
    'api',
    'notify',
    '$q',
    'modal',
    'privileges',
    'featuresService',
    'config',
];

function LiveblogFreetypesController(
    api,
    notify,
    $q,
    modal,
    privileges,
    featuresService,
    config
) {
    const self = this;

    function getFreetypes(silent = false) {
        api.freetypes.query().then((data) => {
            angular.forEach(data._items, (item) => {
                item.isUsed = false;
                api.items.query({
                    max_results: 1,
                    source: {
                        query: {
                            filtered: {
                                filter: {
                                    and: [{
                                        term: {
                                            item_type: item.name,
                                        },
                                    }],
                                },
                            },
                        },
                    },
                }).then((items) => {
                    if (items._items.length) {
                        item.isUsed = true;
                    }
                });
            });
            self.freetypes = data._items;
            if (!silent) {
                notify.info(t('Free types loaded'));
            }
        }, (data) => {
            notify.error(t('There was an error getting the free type'));
        });
    }

    angular.extend(self, {
        // new item type modal is closed by default§
        freetypeModalActive: false,
        editFreetype: false,
        dialogFreetype: {
            loading: false,
            name: '',
            template: '',
        },
        isFreetypesManagerEnabled: () => featuresService.isEnabled('freetypes_manager'),
        mailto: 'mail:upgrade@liveblog.pro?subject=' +
            encodeURIComponent(location.hostname) +
            ' ' +
            config.subscriptionLevel,
        // open dialog for adding editing an item type
        openFreetypeDialog: function(freetype) {
            self.checkItemIsUsed(freetype).then(() => {
                // refresh freetypes to make sure we use a fresh title
                getFreetypes();
                self.editFreetype = freetype || false;

                if (self.editFreetype) {
                    self.dialogFreetype.name = self.editFreetype.name;
                    self.dialogFreetype.template = self.editFreetype.template;
                } else {
                    self.dialogFreetype.name = '';
                    self.dialogFreetype.template = '';
                }
                self.freetypeModalActive = true;
            });
        },
        handleSaveError: function(data) {
            let errorMsg = t('Saving did not work, please try again later!');

            if (data.data._issues.template) {
                errorMsg = data.data._issues.template;
            }
            notify.error(errorMsg, 10000);
        },
        preSaveChecks: function(template, name) {
            let valid = true;
            let unique = true;
            // check for variables
            const patt = /\$([$a-z0-9_.[\]]+)/gi;

            if (!patt.test(template)) {
                valid = false;
                notify.error(t(
                    'Template must contain at least one variable! Check the documentation for further information'
                ), 10000);
            }
            // check for unique name
            angular.forEach(self.freetypes, (freetype) => {
                if (freetype.name === name) {
                    if (!self.editFreetype) {
                        // it's a new freetype so not unique
                        unique = false;
                    } else if (self.editFreetype._id !== freetype._id) {
                        // not editing the same freetype
                        unique = false;
                    }
                }
            });
            if (!unique) {
                valid = false;
                notify.error(t('Free types titles must be unique'), 10000);
            }
            return valid;
        },
        saveFreetype: function() {
            if (self.preSaveChecks(self.dialogFreetype.template, self.dialogFreetype.name)) {
                self.dialogFreetype.loading = true;
                if (self.editFreetype) {
                    api
                        .freetypes
                        .save(self.editFreetype, {
                            name: self.dialogFreetype.name,
                            template: self.dialogFreetype.template,
                        })
                        .then((data) => {
                            self.dialogFreetype.loading = false;
                            self.freetypeModalActive = false;
                            getFreetypes();
                            self.editFreetype = false;
                        }, (data) => {
                            self.handleSaveError(data);
                        });
                } else {
                    api
                        .freetypes
                        .save({name: self.dialogFreetype.name, template: self.dialogFreetype.template})
                        .then((data) => {
                            self.dialogFreetype.loading = false;
                            self.freetypeModalActive = false;
                            getFreetypes();
                        }, (data) => {
                            self.handleSaveError(data);
                        });
                }
            }
        },
        checkItemIsUsed: function(freetype) {
            return $q((resolve, reject) => {
                if (!freetype) {
                    resolve();
                } else if (freetype.isUsed) {
                    /* eslint-disable max-len */
                    modal.confirm(t(
                        'This free type template is currently used in an active live blog.<br/>If you change or alter it, you may not be able to edit this kind of free types anymore.<br/>Are you sure you want to rename, change or remove it?'
                    )).then(() => {
                    /* eslint-enable max-len */
                        resolve();
                    }, () => {
                        reject();
                    });
                } else {
                    resolve();
                }
            });
        },
        removeFreetype: function(freetype, $index) {
            self.checkItemIsUsed(freetype).then(() => {
                modal.confirm(t('Are you sure you want to remove this free type?')).then(() => {
                    api.freetypes.remove(freetype).then((data) => {
                        self.freetypes.splice($index, 1);
                    }, (data) => {
                        notify.error(t('Can\'t remove free type'));
                    });
                });
            });
        },
        canRemoveFreetype: function() {
            return privileges.userHasPrivileges({freetypes_delete: 1});
        },
        cancelCreate: function() {
            self.freetypeModalActive = false;
        },
    });

    getFreetypes();
}

const liveblogFreetypesModule = angular.module('liveblog.freetypes', ['liveblog.features'])
    .config(['superdeskProvider', function(superdesk) {
        superdesk
            .activity('/freetypes/', {
                label: gettext('Free types manager'),
                controller: LiveblogFreetypesController,
                controllerAs: 'self',
                betaMark: false,
                category: superdesk.MENU_MAIN,
                adminTools: true,
                privileges: {global_preferences: 1},
                templateUrl: listViewTpl,
            });
    }])
    .config(['apiProvider', function(apiProvider) {
        apiProvider.api('freetypes', {
            type: 'http',
            backend: {rel: 'freetypes'},
        });
    }])
    .config(['apiProvider', function(apiProvider) {
        apiProvider.api('freetypes', {
            type: 'http',
            backend: {rel: 'freetypes'},
        });
    }]);

export default liveblogFreetypesModule;
