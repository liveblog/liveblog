import _ from 'lodash';
import {
    TAGS,
    ALLOW_PICK_MULTI_TAGS,
    YOUTUBE_PRIVACY_STATUS,
    EMBED_HEIGHT_RESPONSIVE_DEFAULT,
    EDITOR_QUOTATION_MARKS_LANGUAGE,
} from './../../liveblog-common/constants';
import { t } from 'liveblog-common/i18n';

// Angular instantiates route controllers with `new`, which arrow functions cannot be.
// tslint:disable-next-line:only-arrow-functions
function LiveblogSettingsController($scope, api, $location, notify, $q) {
    $scope.settingsForm = null;
    $scope.liveblogSettings = {
        language: {},
        theme: {},
        global_tags: [],
        allow_multiple_tag_selection: { value: true }, // multiple tags select is enabled by default
        youtube_privacy_status: { value: 'unlisted' },
        embed_height_responsive_default: { value: true },
    };

    $scope.liveblogSettings[EDITOR_QUOTATION_MARKS_LANGUAGE] = { value: 'en' };

    $scope.privacyStatuses = [
        { value: 'private', label: gettext('Private') },
        { value: 'public', label: gettext('Public') },
        { value: 'unlisted', label: gettext('Unlisted') },
    ];

    $scope.quotationMarksOptions = [
        { value: 'en', label: 'English' },
        { value: 'de', label: 'Deutsch' },
    ];

    // settings allowed keys
    const allowedKeys = [
        'language',
        'theme',
        TAGS,
        ALLOW_PICK_MULTI_TAGS,
        YOUTUBE_PRIVACY_STATUS,
        EMBED_HEIGHT_RESPONSIVE_DEFAULT,
        EDITOR_QUOTATION_MARKS_LANGUAGE,
    ];

    api.languages.query().then((data) => {
        $scope.languages = data._items;
    });

    api.themes.query().then((data) => {
        // filter theme with label (without label are `generic` from inheritance)
        $scope.themes = data._items.filter((theme) => angular.isDefined(theme.label));
    });

    $scope.settingsLoading = true;

    api.global_preferences.query().then((data) => {
        _.forEach(data._items, (setting) => {
            $scope.liveblogSettings[setting.key] = setting;
        });

        $scope.settingsLoading = false;
    });

    $scope.setFormRef = (childScope) => {
        $scope.settingsForm = childScope.settingsForm;
    };

    $scope.onTagsChange = (tags) => {
        $scope.liveblogSettings.global_tags.value = tags;
        $scope.settingsForm.$setDirty();
        $scope.$apply();
    };

    $scope.saveSettings = () => {
        notify.info(t('Saving settings'));
        let patch = {};
        const reqArr = [];

        _.forEach($scope.liveblogSettings, (item, key) => {
            if (!_.includes(allowedKeys, key)) {
                return;
            }

            patch = {
                key: key,
                value: item.value,
            };
            reqArr.push(api('global_preferences').save(item, patch));
        });

        $q.all(reqArr).then(() => {
            notify.info(t('Settings saved successfully'));
            $scope.settingsForm.$setPristine();
        }, () => {
            notify.error(t('Saving settings failed. Please try again later'));
        });
    };

    $scope.close = () => {
        // return to blog list page
        $location.path('/liveblog/');
    };
}

LiveblogSettingsController.$inject = ['$scope', 'api', '$location', 'notify', '$q'];

export default LiveblogSettingsController;
