import {t} from 'liveblog-common/i18n';

sdPlainImage.$inject = ['notify', 'config'];

export default function sdPlainImage(notify, config) {
    return {
        scope: {
            src: '=',
            file: '=',
            progressWidth: '=',
            minWidth: '@',
            minHeight: '@',
            maxWidth: '@',
            maxHeight: '@',
            msgErrorMax: '@',
            msgErrorMin: '@',
        },
        link: function(scope, elem) {
            scope.$watch('src', (src) => {
                elem.empty();
                if (src) {
                    const img = new Image();

                    if (scope.file.size > config.maxContentLength) {
                        notify.error(t('Blog image is bigger than {{size}} MB', {
                            size: config.maxContentLength / 1024 / 1024,
                        }));
                        scope.src = null;
                        scope.progressWidth = 0;
                    } else {
                        if (scope.file.size / 1048576 > 2) {
                            notify.info(t('Blog image is big, upload can take some time!'));
                        }
                        img.onload = function() {
                            scope.progressWidth = 80;

                            const minWidth = scope.minWidth || 320;
                            const minHeight = scope.minHeight || 240;
                            const maxWidth = scope.maxWidth || 3840;
                            const maxHeight = scope.maxHeight || 2160;

                            if (this.width < minWidth || this.height < minHeight) {
                                scope.$apply(() => {
                                    notify.error(scope.msgErrorMin || t(
                                        'Sorry, but blog image must be at least {{width}}x{{height}} pixels big!',
                                        {width: minWidth, height: minHeight}
                                    ));
                                    scope.file = null;
                                    scope.src = null;
                                    scope.progressWidth = 0;
                                });

                                return;
                            }
                            if (this.width > maxWidth || this.height > maxHeight) {
                                scope.$apply(() => {
                                    notify.error(scope.msgErrorMax || t(
                                        'Sorry, but blog image must be smaller than {{width}}x{{height}} pixels!',
                                        {width: maxWidth, height: maxHeight}
                                    ));
                                    scope.file = null;
                                    scope.src = null;
                                    scope.progressWidth = 0;
                                });

                                return;
                            }
                            elem.append(img);
                            scope.$apply(() => {
                                scope.progressWidth = 0;
                            });
                        };
                        img.src = src;
                    }
                }
            });
        },
    };
}
