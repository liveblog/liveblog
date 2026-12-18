import _ from 'lodash';
import {t} from 'liveblog-common/i18n';

copyToClipboard.$inject = ['notify'];

export default function copyToClipboard(notify) {
    return {
        template: '<a ' +
                'ng-href="" ' +
                'ng-click="copyToClipboard($event)"' +
                'class="ng-scope">' +
                '<i class="icon-copy true"></i>' +
            '</a>',
        link: function(scope, elem, attrs) {
            elem.find('a').attr('title', t('Copy to clipboard'));

            scope.copyToClipboard = function(e) {
                if (!attrs.for) {
                    return;
                }

                e.stopPropagation();

                const apiKey = document.getElementById(attrs.for);
                const range = document.createRange();
                const selection = window.getSelection();

                if (apiKey) {
                    range.selectNode(apiKey);
                    selection.removeAllRanges();
                    selection.addRange(range);
                    document.execCommand('copy');

                    if (_.has(selection, 'removeRange')) {
                        selection.removeRange(range);
                    } else {
                        selection.removeAllRanges();
                    }

                    notify.success(t('Selection successfully copied to clipboard'));
                }
            };
        },
    };
}
