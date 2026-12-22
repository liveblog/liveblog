/**
 * This file is part of Liveblog.
 *
 * Copyright 2013 - 2024 Sourcefabric z.u. and contributors.
 *
 * For the full copyright and license information, please see the
 * AUTHORS and LICENSE files distributed with this source code, or
 * at https://github.com/liveblog/liveblog/blob/master/LICENSE
 */

import angular from 'angular';
import _ from 'lodash';
import moment from 'moment';

import scorecardsTpl from 'scripts/liveblog-edit/views/scorecards.ng1';
import adsLocalTpl from 'scripts/liveblog-edit/views/ads-local.ng1';
import adsRemoteTpl from 'scripts/liveblog-edit/views/ads-remote.ng1';

import './../../sir-trevor-blocks';
import './../unread.posts.service';
import './../components/inactivity.modal';
import {describeEditFlag, hasOtherEditors} from '../edit-flag';
import {
    TAGS,
    ALLOW_PICK_MULTI_TAGS,
    YOUTUBE_PRIVACY_STATUS,
    EMBED_HEIGHT_RESPONSIVE_DEFAULT,
    EDITOR_QUOTATION_MARKS_LANGUAGE,
    EventNames,
} from '../../liveblog-common/constants';
import {t, tn} from 'liveblog-common/i18n';
import {subscribeBillingStatus} from '../../liveblog-billing/status';

BlogEditController.$inject = [
    'api',
    '$q',
    '$scope',
    'blog',
    'notify',
    'session',
    '$injector',
    '$http',
    'upload',
    'config',
    'embedService',
    'postsService',
    'unreadPostsService',
    'freetypeService',
    'modal',
    'blogService',
    '$route',
    '$routeParams',
    'blogSecurityService',
    'themesService',
    '$templateCache',
    '$timeout',
    '$rootScope',
    '$location',
    'InactivityModal',
];

export default function BlogEditController(
    api,
    $q,
    $scope,
    blog,
    notify,
    session,
    $injector,
    $http,
    upload,
    config,
    embedService,
    postsService,
    unreadPostsService,
    freetypeService,
    modal,
    blogService,
    $route,
    $routeParams,
    blogSecurityService,
    themesService,
    $templateCache,
    $timeout,
    $rootScope,
    $location,
    InactivityModal
) {
    var self = this;
    // @TODO: remove this when theme at blog level.
    // check the theme setting for comments.

    // init with empty vector
    $scope.freetypesData = {}; $scope.freetypeControl = {}; $scope.validation = {};
    $scope.freetypesOriginal = {};
    $scope.liveblogSettings = {};
    $scope.showTagsSelector = false;
    $rootScope.uploadingImage = false;
    $rootScope.globalTags = null;

    if (blog.blog_preferences.theme) {
        themesService.get(blog.blog_preferences.theme).then((themes) => {
            blog.blog_preferences.theme = themes[0];
        });
    }

    const emptyPRegex = /<p><br\/?><\/p>/g;
    const emptyDivRegex = /<div><br\/?><\/div>/g;
    const targetIconRegex = /target\s*=\s*"<\/?i>blank"/g;
    const whereParams = {
        key: {$in:
            [
                TAGS,
                ALLOW_PICK_MULTI_TAGS,
                YOUTUBE_PRIVACY_STATUS,
                EMBED_HEIGHT_RESPONSIVE_DEFAULT,
                EDITOR_QUOTATION_MARKS_LANGUAGE,
            ],
        },
    };

    // let's get global tags and settings for post only once, when the controller loads
    api.global_preferences.query({where: whereParams})
        .then((preferences) => {
            const tagSetting = _.find(preferences._items, (item) => item.key === TAGS);
            const otherPreferences = _.filter(preferences._items, (item) => item.key !== TAGS);

            // using rootScope here in order to access this value from other controllers
            $rootScope.globalTags = tagSetting ? tagSetting.value || [] : [];

            _.forEach(otherPreferences, (setting) => {
                $scope.liveblogSettings[setting.key] = setting.value;
            });

            $scope.showTagsSelector = true;
        });

    // stop listening to previous blog
    unreadPostsService.stopListening();

    // start listening for unread posts.
    unreadPostsService.startListening(blog);

    // clear embed error listener
    blogService.stopListeningToEmbedErrors();

    // start listening for embed errors
    blogService.listenToEmbedErrors(blog);

    // return the list of items from the editor
    function getItemsFromEditor() {
        if (!isPostFreetype()) {
            // go with the 'classic' editor items
            const editorItems = _.map(self.editor.get(), (block) => {
                const meta = block.meta;
                const syndicatedCreator = meta && meta.syndicated_creator;

                if (syndicatedCreator || (meta && _.has(meta, 'syndicated_creator'))) {
                    delete meta.syndicated_creator;
                }

                if (block.type === 'image' && meta === null)
                    return null;

                if (block.type === 'poll') {
                    return {
                        poll_body: {
                            question: meta.pollBody.question,
                            answers: meta.pollBody.answers,
                            active_until: meta.pollBody.active_until,
                        },
                        id_to_update: meta.id_to_update,
                        item_type: block.type,
                    };
                }

                return {
                    group_type: 'default',
                    text: block.text
                        .replace(emptyPRegex, '<br/>')
                        .replace(emptyDivRegex, '<br/>')
                        .replace(targetIconRegex, 'target="_blank"'),
                    meta: meta,
                    syndicated_creator: syndicatedCreator,
                    item_type: block.type,
                };
            });

            // let's filter out invalid items
            return editorItems.filter((x) => x !== null);
        }

        // this is a freetype post
        return [
            {
                group_type: 'freetype',
                item_type: $scope.selectedPostType.name,
                text: freetypeService.htmlContent($scope.selectedPostType.template, $scope.freetypesData),
                meta: {data: $scope.freetypesData},
                syndicated_creator: $scope.freetypesOriginal.syndicated_creator,
            },
        ];
    }

    // determine is current post is classic or freetype
    function isPostFreetype() {
        return $scope.selectedPostType !== 'Default';
    }

    // determine if post is 'scorecard'
    function isPostScorecard() {
        return isPostFreetype() && $scope.selectedPostType.name === 'Scorecard';
    }

    // save the 'keep scoarers' if needed
    function saveScorers() {
        if ($scope.currentBlog.blog_preferences) {
            var bp = angular.copy($scope.currentBlog.blog_preferences);

            bp.last_scorecard = $scope.freetypesData;
            return blogService.update($scope.currentBlog, {blog_preferences: bp});
        }

        return blogService.get($scope.blog._id).then((currentBlog) => {
            $scope.currentBlog = currentBlog;
            var bp = angular.copy($scope.currentBlog.blog_preferences);

            bp.last_scorecard = $scope.freetypesData;
            return blogService.update($scope.currentBlog, {blog_preferences: bp});
        });
    }

    // determine if the loaded item is freetype
    function isItemFreetype(itemType) {
        var regularItemTypes = ['text', 'video', 'image', 'embed', 'quote', 'comment', 'poll'];

        if (regularItemTypes.indexOf(itemType) !== -1) {
            return false;
        }

        return true;
    }

    function setDefautPostType() {
        $scope.selectedPostType = 'Default';
    }

    // determine if current editor is not dirty
    function isEditorClean() {
        if (isPostFreetype()) {
            return $scope.freetypeControl.isClean();
        }

        if (!self.editor) {
            return true;
        }

        var areAllBlocksEmpty = _.every(self.editor.blocks, (block) => block.isEmpty());
        var isPostSaved = !$scope.isCurrentPostUnsaved();

        return areAllBlocksEmpty || isPostSaved;
    }

    // ask in a modalbox if the user is sure to want to overwrite editor.
    // call the callback if user say yes or if editor is empty
    function doOrAskBeforeIfEditorIsNotEmpty() {
        var deferred = $q.defer();

        if (isEditorClean()) {
            cleanUpFlag();
            deferred.resolve();
        } else {
            modal
                .confirm(t(
                    'You have content in the editor. You will lose it if you continue without saving it before.'
                ))
                .then(() => {
                    cleanUpFlag();
                    deferred.resolve();
                }, deferred.reject);
        }
        return deferred.promise;
    }

    function doOrAskBeforeIfPostFlagged(post) {
        var deferred = $q.defer();

        const editFlag = describeEditFlag(post.edit_flag, session.identity._id);

        if (editFlag && editFlag.others.length) {
            let confirmMsg = tn(
                'Currently another user is editing this post. Do you still want to proceed?',
                'Currently other users are editing this post. Do you still want to proceed?',
                editFlag.others.length
            );

            modal
                .confirm(confirmMsg)
                .then(deferred.resolve, deferred.reject);
        } else {
            deferred.resolve();
        }
        return deferred.promise;
    }

    function doOrAskBeforeIfExceedsPostsLimit($scope) {
        var deferred = $q.defer();

        if (blog.posts_limit !== 0 && blog.total_posts >= blog.posts_limit &&
                !(localStorage.getItem('preventDialog'))
        ) {
            modal
                /* eslint-disable max-len */
                .confirm(t(
                    'You will lose the oldest post as posts limit exceeds. Are you sure to continue?<br/><input type="checkbox" ng-model="preventDialog" id="prevent_dialog"> Prevent additional dialogs!'
                ))
                /* eslint-enable max-len */
                .then(deferred.resolve, deferred.reject);
        } else {
            deferred.resolve();
        }
        return deferred.promise;
    }

    $scope.enableEditor = true;

    $scope.$on(EventNames.RemoveTimelinePost, (event, data) => {
        // if we try to remove a post that is currentry being edited, reset the editor
        if ($scope.currentPost && $scope.currentPost._id === data.post._id) {
            cleanEditor();
        }
    });

    $scope.$on(EventNames.Posts, (event, data) => {
        const edited = $scope.currentPost && data.posts.find((post) => post._id === $scope.currentPost._id);

        if (edited) {
            _.merge($scope.currentPost, edited);
        }
    });

    // remove and clean every items from the editor
    function cleanEditor(actionDisabled) {
        var actionDisable = actionDisabled;

        if (!self.editor) {
            return;
        }

        $scope.enableEditor = false;
        $scope.showTagsSelector = false;

        actionDisable = typeof actionDisable === 'boolean' ? actionDisable : true;
        if ($scope.freetypeControl.reset) {
            $scope.freetypeControl.reset();
        }
        self.editor.reinitialize();
        $scope.actionDisabled = actionDisable;
        $scope.currentPost = undefined;
        $scope.sticky = false;
        $scope.highlight = false;
        $scope.scheduled = false;
        $scope.currentPostTags = [];
        $scope.currentPostPublishedDate = undefined;

        $timeout(() => {
            $scope.enableEditor = true;
        });

        // separate timeout to avoid issue with sir trevor reinitialize
        setTimeout(() => {
            $scope.showTagsSelector = true;
        }, 100);
    }

    // retieve the blog's public url
    blogService.getPublicUrl(blog).then((url) => {
        $rootScope.publicUrl = url;
    });

    $scope.freetypes = [];
    $scope.selectedFreetype = undefined;
    // retrieve the freetypes
    function getFreetypes() {
        // these are the freetypes defined by the user with the CRUD form
        var userFt = api.freetypes.query().then((data) => data._items);

        const scorecards = {
            name: 'Scorecard',
            template: $templateCache.get(scorecardsTpl),
            separator: true,
        };

        const adLocal = {
            name: 'Advertisement Local',
            template: $templateCache.get(adsLocalTpl),
        };

        const adRemote = {
            name: 'Advertisement Remote',
            template: $templateCache.get(adsRemoteTpl),
        };

        $q.all([adLocal, adRemote, scorecards, userFt]).then((freetypes) => {
            angular.forEach(freetypes, (freetype) => {
                if (angular.isArray(freetype)) {
                    $scope.freetypes = $scope.freetypes.concat(freetype);
                } else {
                    $scope.freetypes.push(freetype);
                }
            });
        });
    }

    // load freetype item
    function loadFreetypeItem(item) {
        // find freetype model
        angular.forEach($scope.freetypes, (freetype, key) => {
            if (freetype.name === item.item_type) {
                $scope.selectedPostType = freetype;
                $scope.freetypesData = angular.copy(item.meta.data);
                $scope.freetypesOriginal = item;
            }
        });
    }

    function savingPost(blog) {
        let postParams = {
            post_status: 'open',
            sticky: $scope.sticky,
            lb_highlight: $scope.highlight,
            tags: $scope.currentPostTags,
            published_date: $scope.currentPostPublishedDate,
        };

        notify.startSaving(t('Saving post...'));

        postsService.savePost(blog._id, $scope.currentPost, getItemsFromEditor(), postParams)
            .then((post) => {
                notify.stopSaving();
                notify.info(t('Post saved'));
                cleanEditor();

                $scope.selectedPostType = 'Default';
                $scope.actionPending = false;
            }, () => {
                notify.stopSaving();
                notify.error(t('Something went wrong. Please try again later'));
                $scope.actionPending = false;
            });
    }

    getFreetypes();

    $scope.$on('$destroy', subscribeBillingStatus((status) => $scope.$applyAsync(() => {
        $scope.coverageNotStarted = Boolean(status && status.billingRequired && status.status === 'scheduled');
    })));

    // define the $scope
    angular.extend($scope, {
        blog: blog,
        currentBlog: {},
        panels: {},
        syndicationEnabled: $injector.has('lbNotificationsCountDirective'),
        selectedUsersFilter: [],
        currentPost: undefined,
        currentPostTags: [],
        currentPostPublishedDate: undefined,
        blogSecurityService: blogSecurityService,
        unreadPostsService: unreadPostsService,
        preview: false,
        actionPending: false,
        actionDisabled: true,
        sticky: false,
        highlight: false,
        scheduled: false,
        filter: {isHighlight: false},
        selectPostTypeDialog: false,
        selectedPostType: 'Default',
        editorColumn: angular.element('.column.column--first'),
        timelineColumn: angular.element('.column.column--timeline'),
        toggleTypePostDialog: function() {
            $scope.selectPostTypeDialog = !$scope.selectPostTypeDialog;
        },
        selectPostType: function(postType) {
            doOrAskBeforeIfEditorIsNotEmpty().then(() => {
                cleanEditor();

                // see https://dev.sourcefabric.org/browse/LBSD-2009 for reference
                $rootScope.$emit('freetypeScopeDestroy');

                $scope.selectedPostType = postType;
                $scope.toggleTypePostDialog();
                if (isPostScorecard()) {
                    blogService.get($scope.blog._id).then((currentBlog) => {
                        $scope.currentBlog = currentBlog;
                        if ($scope.currentBlog.blog_preferences.last_scorecard) {
                            // load latest scorecard
                            if ($scope.currentBlog.blog_preferences.last_scorecard.remember) {
                                $scope.freetypesData = angular.copy($scope.currentBlog.blog_preferences.last_scorecard);
                            }
                        }
                    });
                }
            });
        },
        backToBlogsList: function() {
            doOrAskBeforeIfEditorIsNotEmpty().then(() => {
                cleanEditor();
                $location.url('/liveblog');
            });
        },
        onEditorChanges: function() {
            var el = $(this).find('.st-text-block');

            if (el.length === 0) {
                return;
            }

            const input = el.text().trim();

            $scope.$apply(() => {
                $scope.actionDisabled = _.isEmpty(input);
            });
        },
        /**
         * Alternative debounced function triggered on editor changes.
         * The idea with this is to be able to keep the edit flag alive
         * while user keeps active in the editor
         */
        debouncedEditorChanges: function() {
            if ($scope.currentPost) {
                postsService.flagPost($scope.currentPost._id);
            }
        },

        actionStatus: function() {
            if (isPostFreetype()) {
                if (angular.isDefined($scope.currentPost)) {
                    return !$scope.freetypeControl.isValid();
                }

                return !$scope.freetypeControl.isValid() || $scope.freetypeControl.isClean();
            }

            return $scope.actionDisabled || $scope.actionPending;
        },
        askAndResetEditor: function() {
            doOrAskBeforeIfEditorIsNotEmpty().then(cleanEditor);
        },
        toggleSticky: function() {
            $scope.sticky = !$scope.sticky;
        },
        toggleHighlight: function() {
            $scope.highlight = !$scope.highlight;
        },
        toggleScheduler: function() {
            $scope.scheduled = !$scope.scheduled;
        },
        showSaveAsDraft: function() {
            if (angular.isDefined($scope.currentPost)) {
                return $scope.currentPost.original_creator._id === session.identity._id;
            }

            return true;
        },
        openPostInEditor: function(post) {
            function fillEditor(post) {
                cleanEditor(false);
                let delay = 0;

                $scope.showTagsSelector = false;
                $scope.currentPost = angular.copy(post);
                $scope.sticky = $scope.currentPost.sticky;
                $scope.highlight = $scope.currentPost.lb_highlight;
                $scope.currentPostTags = $scope.currentPost.tags || [];
                $scope.currentPostPublishedDate = $scope.currentPost.published_date;

                const now = moment();
                const publishedDate = moment($scope.currentPost.published_date);

                $scope.scheduled = publishedDate > now;

                // @TODO handle this better ASAP, remove $timeout and find the cause of the delay
                if (isPostFreetype()) {
                    setDefautPostType();
                    delay = 5;
                }

                $timeout(() => {
                    var items = post.groups[1].refs;

                    items.forEach((item) => {
                        var itm = item;

                        itm = itm.item;

                        if (angular.isDefined(itm)) {
                            if (isItemFreetype(itm.item_type)) {
                                loadFreetypeItem(itm);
                            } else {
                                const data = _.extend({}, itm, itm.meta);

                                self.editor.createBlock(itm.item_type, data);
                            }
                        }
                    });

                    $scope.actionDisabled = false;
                    $scope.showTagsSelector = true;
                }, delay);
            }

            function openEditPost(post) {
                $scope.openPanel('editor');
                doOrAskBeforeIfEditorIsNotEmpty().then(() => {
                    // let's flag the post so other users are aware of editing status
                    postsService.flagPost(post._id);

                    // do editor stuff
                    fillEditor(post);
                });
            }

            if (hasOtherEditors(post.edit_flag, session.identity._id)) {
                doOrAskBeforeIfPostFlagged(post).then(() => {
                    openEditPost(post);
                });
            } else {
                openEditPost(post);
            }
        },
        saveAsContribution: function() {
            $scope.actionPending = true;
            notify.info(t('Submitting contribution'));
            postsService
                .saveContribution(
                    blog._id,
                    $scope.currentPost,
                    getItemsFromEditor(),
                    $scope.sticky,
                    $scope.highlight
                )
                .then((post) => {
                    notify.info(t('Contribution submitted'));
                    cleanUpFlag();
                    cleanEditor();
                    $scope.selectedPostType = 'Default';
                    $scope.actionPending = false;
                }, () => {
                    notify.error(t('Something went wrong. Please try again later'));
                    $scope.actionPending = false;
                });
        },
        saveAsDraft: function() {
            $scope.actionPending = true;
            notify.info(t('Saving draft'));
            postsService
                .saveDraft(blog._id, $scope.currentPost, getItemsFromEditor(), $scope.sticky, $scope.highlight)
                .then((post) => {
                    notify.info(t('Draft saved'));
                    cleanUpFlag();
                    cleanEditor();
                    $scope.selectedPostType = 'Default';
                    $scope.actionPending = false;
                }, () => {
                    notify.error(t('Something went wrong. Please try again later'));
                    $scope.actionPending = false;
                });
        },
        publish: function() {
            doOrAskBeforeIfExceedsPostsLimit($scope).then(() => {
                let preventCheck = document.getElementById('prevent_dialog');

                if (preventCheck && preventCheck.checked) {
                    localStorage.setItem('preventDialog', true);
                }
                $scope.actionPending = true;
                // save the keep scores setting (if needed)
                if (isPostScorecard()) {
                    saveScorers().then(() => {
                        // no need to show anything on success
                    }, () => {
                        notify.error(t('Something went wrong with scorers status. Please try again later'));
                    });
                }

                savingPost(blog);
                blog.total_posts += 1;

                cleanUpFlag();
            });
        },

        onTagsChange: (tags) => {
            $scope.currentPostTags = tags;
        },

        onPublishedDateChange: (utcDateTime, isDatetimeInvalid) => {
            $scope.actionPending = isDatetimeInvalid;
            $scope.currentPostPublishedDate = utcDateTime;
        },

        filterHighlight: function(highlight) {
            $scope.filter.isHighlight = highlight;
            self.timelineInstance.pagesManager.changeHighlight(highlight);
            self.timelineStickyInstance.pagesManager.changeHighlight(highlight);
        },

        // retrieve panel status from url
        panelState: undefined,
        openPanel: function(panel, syndId) {
            $scope.panelState = panel;
            $scope.syndId = syndId;
            // update url for deeplinking
            var params = {panel: $scope.panelState, syndId: null};

            if (syndId) {
                params.syndId = syndId;
            }

            $route.updateParams(params);
            // reloadOnSearch is off, so panel history entries would break Back.
            $location.replace();
            unreadPostsService.reset(panel);

            $scope.editorColumn.removeClass('column-hidden-mobile');
            $scope.timelineColumn.addClass('column-hidden-mobile');
        },

        showTimelineMobile: function() {
            $scope.panelState = 'timeline';

            $scope.editorColumn.addClass('column-hidden-mobile');
            $scope.timelineColumn.removeClass('column-hidden-mobile');
        },

        // SirTrevor params that can be accessed using this.getOptions()
        // from inside of a sir trevor block
        stParams: {
            liveblogSettings: () => $scope.liveblogSettings,
            disableSubmit: function(actionDisabled) {
                $scope.actionDisabled = actionDisabled;
                // because this is called outside of angular scope from sir-trevor.
                if (!$scope.$$phase) {
                    $scope.$digest();
                }
            },
            isEditorClean: isEditorClean,
            cleanUpFlag: cleanUpFlag,
            setPending: function(value) {
                $scope.actionPending = value;
            },
            coverMaxWidth: 350,
            embedService: embedService,
            // provide an uploader to the editor for media (custom sir-trevor image block uses it)
            uploader: function(file, successCallback, errorCallback) {
                $scope.actionPending = true;
                const handleError = function(response) {
                    // call the uploader callback with the error message as parameter
                    errorCallback(response.data ? response.data._message : undefined);
                    $scope.actionPending = true;
                };

                // return a promise of upload which will call the success/error callback
                return api.archive.getUrl().then((url) => {
                    upload.start({
                        method: 'POST',
                        url: url,
                        data: {media: file},
                    })
                        .then((response) => {
                            if (response.data._issues) {
                                return handleError(response);
                            }
                            $scope.actionPending = false;
                            // used in `SirTrevor.Blocks.Image` to fill in the block content.
                            var mediaMeta = {
                                _info: config.server.url + response.data._links.self.href,
                                _id: response.data._id,
                                _url: response.data.renditions.thumbnail.href,
                                renditions: response.data.renditions,
                            };
                            // media will be added latter in the `meta` if this item in this callback

                            successCallback({media: mediaMeta});
                        }, handleError);
                });
            },
            displayModalBox: function() {
                function openCredentialForm() {
                    const helpLink = 'https://sofab.atlassian.net/l/cp/7dsumzXN';
                    const callbackURI = `${config.server.url}/video_upload/oauth2callback`;

                    // The body is HTML compiled by the modal: only the sentences are translated, the file
                    // input and the script that enables the upload button must stay as they are.
                    const intro = t(
                        // eslint-disable-next-line max-len
                        'In order to be able to upload videos to YouTube directly from Live Blog you need to provide your credentials file. Follow <a target="_blank" href="{{link}}">this guide</a> to generate yours.',
                        {link: helpLink}
                    );
                    const importantNote = t('Important note:');
                    // eslint-disable-next-line spaced-comment
                    /// "Authorized Redirect URI" is a field name in Google Console: keep it in English.
                    const redirectNote = t(
                        'Make sure that Authorized Redirect URI in Google Console project is set to {{uri}}',
                        {uri: callbackURI}
                    );
                    const bodyText = `${intro}
                        <br/><br/>
                        <input type="file" ng-model="jsonFile" id="jsonFile" accept=".json" />
                        <div id="secrets-file"></div>
                        <script>
                            var uploadBtn = $('[ng-click="ok()"]');
                            uploadBtn.prop('disabled', true);
                            $('#jsonFile').on('change', function() {
                                var file = $(this).prop('files')[0];
                                document.getElementById('secrets-file').value = file;
                                uploadBtn.prop('disabled', false);
                            });
                        </script>
                        <br/><b>${importantNote}</b><br/>
                        ${redirectNote}`;
                    const headerText = t('Upload your YouTube credentials (beta)');
                    const okText = t('Upload');

                    return modal.confirm({headerText, bodyText, okText});
                }

                openCredentialForm().then(() => {
                    let secretsFile = document.getElementById('secrets-file').value;

                    upload.start({
                        method: 'POST',
                        url: `${config.server.url}/video_upload/credential`,
                        data: {
                            secretsFile: secretsFile,
                            currentUrl: window.location.href,
                        },
                    }).then((response) => {
                        notify.info(t('Saved credentials. Redirecting...'));
                        // redirect to google verification screen
                        window.location.replace(response.data);
                    });
                }, () => cleanEditor(true));
            },
            getAccessToken: function(successCallback, errorCallback) {
                $scope.actionPending = true;
                const handleError = function(response) {
                    errorCallback(response.data ? response.data._message : undefined);
                    $scope.actionPending = true;
                };

                return $http({
                    url: `${config.server.url}/video_upload/token`,
                    method: 'GET',
                    headers: {
                        'Content-Type': 'application/json',
                    },
                })
                    .then((response) => {
                        $scope.actionPending = false;
                        if (response.data !== 'Not Found') {
                            successCallback(response.data);
                        } else {
                            errorCallback(response.data);
                        }
                    }, handleError);
            },
            isAdmin: function() {
                return blogSecurityService.isAdmin;
            },
            gogoGadgetoRemoteImage: function(imgURL) {
                return $http({
                    url: `${config.server.url}/archive/draganddrop`,
                    method: 'POST',
                    data: {
                        image_url: imgURL,
                        mimetype: 'image/jpeg',
                    },
                    headers: {
                        'Content-Type': 'application/json;charset=utf-8',
                    },
                })
                    .then((response) => {
                        if (response.data._issues) {
                            throw response.data._issues;
                        }

                        return {
                            media: {
                                _id: response.data._id,
                                _url: response.data.renditions.thumbnail.href,
                                renditions: response.data.renditions,
                            },
                        };
                    });
            },
        },
        fetchNewContributionPage: function() {
            self.contributionsPostsInstance.fetchNewPage();
        },
        fetchNewDraftPage: function() {
            self.draftPostsInstance.fetchNewPage();
        },
        fetchNewScheduledPage: function() {
            self.scheduledPostsInstance.fetchNewPage();
        },
        fetchNewCommentsPage: function() {
            self.commentPostsInstance.fetchNewPage();
        },
        fetchNewTimelinePage: function() {
            self.timelineInstance.fetchNewPage();
        },
        isTimelineReordering: function() {
            // self.timelineInstance may not be instantiated yet when isTimelineReordering is first checked
            return self.timelineInstance ? self.timelineInstance.reorderPost : false;
        },
        clearTimelineReordering: function() {
            return self.timelineInstance.clearReorder();
        },
        isBlogOpened: function() {
            return $scope.blog.blog_status === 'open';
        },
        isCurrentPostPublished: function() {
            return angular.isDefined($scope.currentPost) && $scope.currentPost.post_status === 'open';
        },
        isCurrentPostUnsaved: function() {
            if (angular.isDefined($scope.currentPost)) {
                return _.some(getItemsFromEditor(), (item, itemIndex) => _.some(_.keys(item), (key) => {
                    if (!angular.isDefined($scope.currentPost.items[itemIndex])) {
                        return true;
                    }

                    return !_.isEqual(item[key], $scope.currentPost.items[itemIndex].item[key]);
                }));
            }

            return true;
        },
        togglePreview: function() {
            $scope.preview = !$scope.preview;
        },
        shouldRenderScheduled: function(post) {
            const publishedDate = moment(post.published_date);
            const now = moment();

            return (publishedDate > now);
        },
    });

    // initalize the view with the editor panel
    var panel = angular.isDefined($routeParams.panel) ? $routeParams.panel : 'editor';
    var syndId = angular.isDefined($routeParams.syndId) ? $routeParams.syndId : null;

    // Here we define an object instead of simple array.
    // because this variable needs to be update in the ingest-panel directive
    // and the two way data binding will only work with an object!
    $scope.ingestQueue = {queue: []};

    $scope.openPanel(panel, syndId);

    // This function is responsible for updating the ingest panel
    // unread count when this one isn't currently selected/displayed
    $scope.$on('posts', (e, data) => {
        if ($scope.panelState !== 'ingest'
            && _.has(data, 'posts')
            && _.has(data, 'created')) {
            const syndPosts = data.posts
                .filter((post) => _.has(post, 'syndication_in'));

            $scope.ingestQueue.queue = $scope.ingestQueue.queue.concat(syndPosts);
        }
    });

    /* --------  let's put all related to edit post flag (if possible)  -------- */

    function removeEditFlag(postId, flag) {
        postsService.removeFlagPost(flag);
        findPostAndUpdate(postId, undefined, angular.noop);
    }

    function cleanUpFlag() {
        if ($scope.currentPost && $scope.currentPost.edit_flag) {
            removeEditFlag($scope.currentPost._id, $scope.currentPost.edit_flag);
        }
    }

    function findPostAndUpdate(postId, flag, cb) {
        let foundPost;
        let placesToLook = [
            self.timelineStickyInstance,
            self.timelineInstance,
            self.commentPostsInstance,
            self.contributionsPostsInstance,
            self.draftPostsInstance,
            self.scheduledPostsInstance,
        ];

        // let's loop over the possible places to find the post and update it
        for (let place of placesToLook) {
            // NOTE: temporarily check this. We need to decide if we can modify
            // users comments coming from frontend ui/blog
            if (!place) {
                continue;
            }

            place.pagesManager.updatePostFlag(postId, flag, (post) => {
                cb(post, flag);
                foundPost = post;
            });

            if (foundPost) {
                break;
            }
        }
    }

    const inactivityModal = new InactivityModal({
        onKeepWorking: () => {
            postsService.flagPost($scope.currentPost._id);
            inactivityModal.resetBrowserTab();
        },
        onSaveAndClose: () => {
            $scope.publish();
            inactivityModal.resetBrowserTab();
        },
        onClose: () => {
            cleanEditor();
            inactivityModal.resetBrowserTab();
        },
    });

    $scope.$on('$destroy', inactivityModal.destroy);

    function afterPostFlagUpdate(post, flag) {
        // let's also update post if its being edited
        if ($scope.currentPost && $scope.currentPost._id === post._id) {
            $scope.currentPost.edit_flag = flag;
        }

        // to trigger rendering
        $scope.$apply();

        // let's set the timeout and refresh when expired
        postsService.setFlagTimeout(post, () => {
            if ($scope.currentPost && post._id === $scope.currentPost._id) {
                inactivityModal.open();
                inactivityModal.iconTabAlert();
            } else {
                $scope.$apply();
            }
        });
    }

    // Basically this just receives the data from flag registry with
    // the users information attached to it. It also includes the flag TTL
    $scope.$on('posts:updateFlag', (event, data) => {
        data.flags.forEach((flag, index) => {
            findPostAndUpdate(flag.postId, flag, afterPostFlagUpdate);
        });
    });

    $scope.$on('posts:deletedFlag', (event, data) => {
        const refreshCallback = () => {
            $scope.$apply();
        };
        const flag = data.update ? data.flag : undefined;
        const callback = data.update ? afterPostFlagUpdate : refreshCallback;

        findPostAndUpdate(data.flag.postId, flag, callback);
    });

    // we listen to change route event in order to remove flag when leaving the
    // the editor view. We also make sure to destroy it to avoid multiple listeners
    const sentinel = $rootScope.$on('$routeChangeSuccess', (e, currentRoute, prevRoute) => {
        if ($scope.currentPost) {
            cleanUpFlag();
        }
    });

    $scope.$on('$destroy', sentinel);

    // receives update data of the blog from backend.
    // for we will just update total posts and posts limit
    $scope.$on('blog:limits', (event, data) => {
        if (blog._id === data.blog_id) {
            blog['posts_limit'] = data.stats['posts_limit'];
            blog['total_posts'] = data.stats['total_posts'];
        }
    });

    const removeFlagOnLeaving = () => {
        if ($scope.currentPost && $scope.currentPost.edit_flag) {
            const flag = $scope.currentPost.edit_flag;
            const url = `${config.server.url}/post_flags/${flag._id}`;

            postsService.syncRemoveFlag(url, flag._etag);
        }
    };

    angular.element(window).on('beforeunload', () => {
        if ($scope.currentPost) {
            return 'Are you sure you want to leave?';
        }
    });

    angular.element(window).on('unload', () => {
        removeFlagOnLeaving();
    });

    /* --------  end of post flagging stuff  --------- */
}
