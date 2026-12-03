import {ACTIVE_STATE, ARCHIVED_STATE, DELETED_STATE} from './constants';
import _ from 'lodash';
import {t, tn} from 'liveblog-common/i18n';

BlogListController.$inject = [
    '$scope',
    '$location',
    'api',
    'upload',
    'selectedFilter',
    '$q',
    'blogSecurityService',
    'notify',
    'config',
    'urls',
    'modal',
    'blogService',
    'featuresService',
    '$timeout',
];

export default function BlogListController(
    $scope,
    $location,
    api,
    upload,
    selectedFilter,
    $q,
    blogSecurityService,
    notify,
    config,
    urls,
    modal,
    blogService,
    featuresService,
    $timeout
) {
    $scope.maxResults = 25;
    $scope.states = [
        ACTIVE_STATE,
        ARCHIVED_STATE,
        DELETED_STATE,
    ];
    $scope.activeState = $scope.states.find((x) => x.name === selectedFilter);
    $scope.creationStep = 'Details';
    $scope.requestAccessMessage = t('Click to request access');
    $scope.blogMembers = [];
    $scope.changeState = function(state) {
        $scope.activeState = state;
        $location.path('/liveblog/' + state.name);
        fetchBlogs();
    };
    $scope.modalActive = false;
    $scope.bulkActions = 0;
    $scope.availableThemes = [];
    $scope.globalPreferences = {defaultTheme: ''};

    $scope.mailto = 'mailto:upgrade@liveblog.pro?subject=' +
        encodeURIComponent(location.hostname) +
        ' ' +
        config.subscriptionLevel;

    function clearCreateBlogForm() {
        $scope.preview = {};
        $scope.progress = {width: 0};
        $scope.newBlog = {
            title: '',
            description: '',
            theme: {},
        };
        $scope.newBlogError = '';
        $scope.creationStep = 'Details';
        $scope.blogMembers = [];
    }
    clearCreateBlogForm();
    $scope.isAdmin = blogSecurityService.isAdmin;
    $scope.isUserAllowedToCreateABlog = blogSecurityService.canCreateABlog;
    $scope.isUserAllowedToOpenBlog = blogSecurityService.canAccessBlog;
    $scope.isUserAllowedToSelectblog = blogSecurityService.canAccessblogCheckbox;

    api.global_preferences
        .query({where: {key: 'theme'}})
        .then((preferences) => {
            $scope.globalPreferences.defaultTheme = _.find(
                preferences._items, (item) => item.key === 'theme');
        });

    const fetchAvailableThemes = () => {
        if ($scope.availableThemes.length > 0) return;

        api.themes
            .query()
            .then((data) => {
                $scope.availableThemes = data._items.filter((theme) => !theme.abstract);
                $scope.newBlog.theme = $scope.availableThemes.find(
                    (theme) => theme.name === $scope.globalPreferences.defaultTheme.value);
            });
    };

    function fetchBloglistEmbed() {
        const criteria = {source: {
            query: {filtered: {filter: {term: {key: 'blogslist'}}}},
        }};

        api.blogslist.query(criteria, false).then((embed) => {
            let url;

            if (embed._items.length) {
                url = embed._items[0].value;
            } else if (config.debug) {
                url = 'http://localhost:5000/blogslist_embed';
            }
            if (url) {
                $scope.bloglistEmbed = '<iframe id="liveblog-bloglist" width="100%" ' +
                    'scrolling="no" src="' + url + '" frameborder="0" allowfullscreen></iframe>';
            }
        });
    }

    function bulkDelete(blog) {
        api.blogs.remove(angular.copy(blog)).then((message) => {
            notify.info(t('Blog removed'));
        }, () => {
            notify.error(t('Something went wrong. Please try again later'));
        });
    }

    $scope.askDestroyBlog = function() {
        /* eslint-disable max-len */
        modal.confirm(tn(
            'ATTENTION: If you proceed with this action the blog will be removed permanently. This cannot be undone later. Do you want to remove the blog?',
            'ATTENTION: If you proceed with this action the {{$count}} blogs will be removed permanently. This cannot be undone later. Do you want to remove the blogs?',
            $scope.bulkActions
        ))
        /* eslint-enable max-len */
            .then(() => {
                var selectedBlogs = [];

                angular.forEach($scope.blogs._items, (blog) => {
                    if (blog.selected) {
                        bulkDelete(blog);
                    }
                });

                $scope.blogs._items = $scope.blogs._items.filter((el) => selectedBlogs.indexOf(el) < 0);
            });
    };

    $scope.askRemoveBlog = function() {
        /* eslint-disable max-len */
        const moved = tn(
            'The blog will be moved to the <b>Deleted Blogs</b> tab.',
            'The blogs will be moved to the <b>Deleted Blogs</b> tab.',
            $scope.bulkActions
        );
        const retention = tn(
            'Deleted blogs are removed permanently after {{$count}} day.',
            'Deleted blogs are removed permanently after {{$count}} days.',
            config.daysRemoveDeletedBlogs
        );
        const question = tn(
            'Are you sure you want to delete the blog?',
            'Are you sure you want to delete the blogs?',
            $scope.bulkActions
        );

        modal.confirm(`${moved} ${retention}<br /><br />${question}`)
        /* eslint-enable max-len */
            .then(() => {
                $scope.bulkAction(DELETED_STATE);
            });
    };

    $scope.cancelEmbed = function() {
        $scope.embedModal = false;
    };
    $scope.openEmbed = function() {
        fetchBloglistEmbed();
        $scope.embedModal = true;
    };

    $scope.blogSelect = function($event, isSelected) {
        $event.stopPropagation();
        if (isSelected) {
            $scope.bulkActions += 1;
        } else {
            $scope.bulkActions -= 1;
        }
    };

    $scope.bulkActionCancel = () => {
        angular.forEach($scope.blogs._items, (blog) => {
            blog.selected = false;
        });
        $scope.bulkActions = 0;
    };

    $scope.preBulkAction = (activeState) => {
        $scope.bulkAction(
            activeState.name === ACTIVE_STATE.name ? ARCHIVED_STATE : ACTIVE_STATE);
    };

    $scope.bulkAction = function(nextState) {
        let selectedBlogs = [];

        angular.forEach($scope.blogs._items, (blog) => {
            if (blog.selected) {
                selectedBlogs.push(blog);
                const deferred = $q.defer();

                const changedBlog = {
                    blog_status: nextState.code,
                };

                let newBlog = angular.copy(blog);

                angular.extend(newBlog, changedBlog);
                delete newBlog._latest_version;
                delete newBlog._current_version;
                delete newBlog._version;
                delete newBlog.marked_for_not_publication;
                delete newBlog._type;
                delete newBlog.selected;
                delete newBlog.firstcreated;
                newBlog.original_creator = blog.original_creator._id;

                blogService.update(blog, newBlog).then((blog) => {
                    if (blog.blog_status === ARCHIVED_STATE.code) {
                        notify.info(t('Blog moved to archived'));
                    } else if (blog.blog_status === DELETED_STATE.code) {
                        notify.info(t('Blog will be deleted'));
                    } else {
                        notify.info(t('Blog is active now'));
                    }
                    deferred.resolve();
                    $scope.bulkActions = 0;
                });
                return deferred.promise;
            }
        });

        $scope.blogs._items = $scope.blogs._items.filter((el) => selectedBlogs.indexOf(el) < 0);
    };

    $scope.cancelCreate = function() {
        clearCreateBlogForm();
        $scope.newBlogModalActive = false;
    };

    $scope.cancelUpgrade = function() {
        $scope.embedUpgrade = false;
    };

    $scope.openNewBlog = function() {
        blogSecurityService
            .showUpgradeModal()
            .then((showUpgradeModal) => {
                if (showUpgradeModal) {
                    $scope.embedUpgrade = true;
                } else {
                    fetchAvailableThemes();
                    $scope.newBlogModalActive = true;
                }
            });
    };

    $scope.creationInProcess = false;

    $scope.createBlog = function() {
        $scope.creationInProcess = true;

        // Upload image only if we have a valid one chosen
        const promise = $scope.preview.url ? $scope.upload($scope.preview) : $q.when();
        const members = _.map($scope.blogMembers, (obj) => ({user: obj._id}));

        return promise.then(() => api.blogs
            .save({
                title: $scope.newBlog.title,
                description: $scope.newBlog.description,
                picture_url: $scope.newBlog.picture_url,
                picture: $scope.newBlog.picture,
                picture_renditions: $scope.newBlog.picture_renditions,
                members: members,
                blog_preferences: {theme: $scope.newBlog.theme.name},
            })
            .then((blog) => {
                $scope.creationInProcess = false;
                $scope.edit(blog);
            }, (error) => {
                $scope.creationInProcess = false;
                // Error handler
                $scope.newBlogError = t('Something went wrong. Please try again later');
            }));
    };

    $scope.upload = function(config) {
        const form = {};

        if (config.img) {
            form.media = config.img;
        } else if (config.url) {
            form.URL = config.url;
        }

        if (_.has(form, 'media') || _.has(form, 'url')) {
            // return a promise of upload which will call the success/error callback
            return urls.resource('archive').then((uploadUrl) => upload.start({
                method: 'POST',
                url: uploadUrl,
                data: form,
            })
                .then((response) => {
                    if (response.data._status === 'ERR') {
                        return;
                    }
                    var pictureUrl = response.data.renditions.viewImage.href;

                    $scope.newBlog.picture_url = pictureUrl;
                    $scope.newBlog.picture = response.data._id;
                    $scope.newBlog.picture_renditions = response.data.renditions;
                }, (error) => {
                    notify.error(
                        error.statusText !== '' ? error.statusText : t('There was a problem with your upload')
                    );
                }, (progress) => {
                    $scope.progress.width = Math.round(progress.loaded / progress.total * 100.0);
                }));
        }
    };

    $scope.remove = function(blog) {
        _.remove($scope.blogs._items, blog);
    };

    $scope.edit = function(blog) {
        let blogId = typeof blog === 'object' ? blog._id : blog;

        $location.path('/liveblog/edit/' + blogId);
    };

    $scope.openAccessRequest = function(blog) {
        $scope.accessRequestedTo = blog;
        $scope.showBlogAccessModal = true;

        if (featuresService.isNetworkSubscription()) {
            $scope.allowAccessRequest = true;
        } else {
            $scope.checkAccessRequestLimit(blog);
        }
    };

    $scope.closeAccessRequest = function() {
        $scope.accessRequestedTo = false;
        $scope.showBlogAccessModal = false;
    };

    $scope.checkAccessRequestLimit = function(blog) {
        $scope.allowAccessRequest = false;

        const theoricalMembers = [];

        if (blog.members) {
            blog.members.forEach((member) => {
                if (theoricalMembers.indexOf(member.user) === -1) {
                    theoricalMembers.push(member.user);
                }
            });
        }

        api
            .get(`/blogs/${blog._id}/request_membership`)
            .then((response) => {
                (response._items || []).forEach((item) => {
                    if (theoricalMembers.indexOf(item._id) === -1) {
                        theoricalMembers.push(item._id);
                    }
                });

                const isMembersLimitReached = featuresService.isLimitReached('blog_members', theoricalMembers.length);

                if (!isMembersLimitReached) {
                    $scope.allowAccessRequest = true;
                }
            });
    };

    $scope.requestAccess = function(blog) {
        let showRequestDialog = true;

        // Check to see if the current user hasn't been accepted during this session (before refreshing)
        if (blog.members) {
            _.each(blog.members, (member) => {
                if (member.user === $scope.$root.currentUser._id) {
                    showRequestDialog = false;
                }
            });
        }

        if (showRequestDialog) {
            notify.info(t('Sending request'));
            api('request_membership')
                .save({blog: blog._id})
                .then(
                    (data) => {
                        notify.info(t('Request sent'));
                    },
                    (data) => {
                        let message = t('Something went wrong. Please try again later');

                        if (data.data._message === 'A request has already been sent') {
                            message = t('A request has already been sent');
                        }
                        notify.error(message, 5000);
                    }
                );
            $scope.closeAccessRequest();
        } else {
            notify.error(t('You are already member of this blog\'s team'));
        }
    };

    $scope.switchTab = function(newTab) {
        $scope.creationStep = newTab;
    };

    $scope.handleKeyDown = function(event, action) {
        // prevent form submission and editor 'artifact'
        if (event.keyCode === 13) {
            event.preventDefault();
            switch (action) {
            case 'goToTeamTab':
                // We need at least a valid title from the first tab
                if ($scope.newBlog.title) {
                    $scope.switchTab('Team');
                }
                break;
            }
        }
    };

    $scope.addMember = function(user) {
        $scope.blogMembers.push(user);
    };

    $scope.removeMember = function(user) {
        $scope.blogMembers.splice($scope.blogMembers.indexOf(user), 1);
    };

    $scope.removeImage = function() {
        modal.confirm(t('Are you sure you want to remove the blog image?')).then(() => {
            $scope.preview.url = '';
            $scope.progress.width = 0;
        });
    };

    $scope.hasReachedMembersLimit = () => featuresService.isLimitReached('blog_members', $scope.blogMembers.length);

    // Set grid or list view
    $scope.setBlogsView = function(blogsView) {
        if (typeof blogsView !== 'undefined') {
            $scope.blogsView = blogsView;
            localStorage.setItem('blogsView', blogsView);
        } else if (typeof localStorage.getItem('blogsView') === 'undefined'
            || localStorage.getItem('blogsView') === null) {
            $scope.blogsView = 'grid';
        } else {
            $scope.blogsView = localStorage.getItem('blogsView');
        }
    };
    $scope.setBlogsView();

    function getCriteria() {
        const params = $location.search();
        const criteria = {
            max_results: params.max_results,
            embedded: {original_creator: 1},
            sort: '[("versioncreated", -1)]',
            source: {
                query: {filtered: {filter: {term: {blog_status: $scope.activeState.code}}}},
            },
        };

        if (params.q) {
            criteria.source.query.filtered.query = {
                query_string: {
                    query: '*' + params.q + '*',
                    fields: ['title', 'description'],
                },
            };
        }
        if (params.page) {
            criteria.page = parseInt(params.page, 10);
        }
        return criteria;
    }

    function fetchBlogs() {
        const query = $location.search().q || null;

        $scope.blogsLoading = true;
        api.blogs.query(getCriteria(), false).then((blogs) => {
            $scope.blogs = blogs;
            $scope.searchQuery = query;
            $scope.blogsLoading = false;
        });
    }

    // Only sdSearchbar's close button clears both the input and the URL.
    // $timeout: clicking it mid-digest throws.
    $scope.clearSearch = function() {
        $timeout(() => {
            const close = document.querySelector('.bloglist .search-close');

            if (close) {
                close.click();
            }
        });
    };
    // initialize bloglist embed code.
    fetchBloglistEmbed();
    // initialize blogs list
    fetchBlogs();
    // fetch when maxResults is updated from the searchbar-directive
    $scope.$watch('maxResults', fetchBlogs);
    // fetch when criteria are updated from url (searchbar-directive)
    $scope.$on('$routeUpdate', fetchBlogs);
    // Reload bloglist on membership's approval
    $scope.$on('blogs', fetchBlogs);

    // Check for bandwidth if limit exists
    if (featuresService.isBandwidthLimitEnabled()) {
        api.get('/bandwidth/current').then((bandwidthUsage) => {
            if (bandwidthUsage.bandwidthLimit) {
                const percentageUsed = bandwidthUsage.percentageUsed;

                if (percentageUsed >= 75) {
                    $scope.bandwidthUsageAlert = true;
                    $scope.bandwidthPercentage = percentageUsed;
                }
            }
        });
    }
}
