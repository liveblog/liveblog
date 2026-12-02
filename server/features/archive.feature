Feature: Media uploads through the archive resource

    Background:
        Given system themes
        Given a tenant "Tenant Alpha"
        And a user "alpha_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        Given a tenant "Tenant Beta"
        And a user "beta_admin" for current tenant

    @auth
    Scenario: Upload a picture and edit its metadata
        When we login as tenant user "alpha_admin"
        When we upload a file "bike.jpg" to "archive"
        Then we get new resource
        """
        {
            "type": "picture",
            "mimetype": "image/jpeg",
            "renditions": {
                "original": {"href": "__any_value__"},
                "thumbnail": {"href": "__any_value__"},
                "viewImage": {"href": "__any_value__"},
                "baseImage": {"href": "__any_value__"}
            },
            "particular_type": "__no_value__",
            "_current_version": "__no_value__"
        }
        """
        When we save "picture" from last response "_id"
        Then archive document "#picture#" belongs to tenant "#TENANT_A#"
        When we patch "/archive/#picture#"
        """
        {"headline": "Bike", "description_text": "A bike", "byline": "Alpha", "alt_text": "a bike", "copyrightnotice": "none"}
        """
        Then we get updated response
        """
        {"headline": "Bike", "description_text": "A bike", "byline": "Alpha", "alt_text": "a bike", "copyrightnotice": "none"}
        """
        When we get "/archive/#picture#"
        Then we get existing resource
        """
        {"headline": "Bike", "type": "picture", "version_creator": "__any_value__"}
        """

    @auth
    Scenario: The archive resource only uploads, reads and edits media
        When we login as tenant user "alpha_admin"
        When we post to "/archive"
        """
        {"headline": "not a picture", "type": "text"}
        """
        Then we get error 400
        When we attempt to upload a file "dog-theme.zip" to "archive"
        Then we get error 400
        When we get "/archive"
        Then we get error 405
        When we post to "blogs"
        """
        [{"title": "A blog", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "a_blog" from last response "_id"
        When we post to "items"
        """
        [{"text": "alpha text", "blog": "#a_blog#", "item_type": "text"}]
        """
        When we save "a_item" from last response "_id"
        When we save "IF_MATCH_VALUE" from last response "_etag"
        When we post to "/posts"
        """
        {"blog": "#a_blog#", "post_status": "open", "groups": [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [{"residRef": "#a_item#"}], "role": "grpRole:Main"}
        ]}
        """
        When we save "a_post" from last response "_id"
        When we get "/archive/#a_item#"
        Then we get error 404
        When we get "/archive/#a_post#"
        Then we get error 404
        When we attempt to patch "/archive/#a_item#"
        """
        {"headline": "changed"}
        """
        Then we get error 404

    @auth
    Scenario: The items and posts resources do not serve media
        When we login as tenant user "alpha_admin"
        When we upload a file "bike.jpg" to "archive"
        When we save "picture" from last response "_id"
        When we save "IF_MATCH_VALUE" from last response "_etag"
        When we post to "blogs"
        """
        [{"title": "A blog", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "a_blog" from last response "_id"
        When we post to "items"
        """
        [{"text": "alpha text", "blog": "#a_blog#", "item_type": "text"}]
        """
        When we save "a_item" from last response "_id"
        When we post to "/posts"
        """
        {"blog": "#a_blog#", "post_status": "open", "groups": [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [{"residRef": "#a_item#"}], "role": "grpRole:Main"}
        ]}
        """
        When we save "a_post" from last response "_id"
        When we get "/items/#picture#"
        Then we get error 404
        When we attempt to patch "/items/#picture#"
        """
        {"text": "through items"}
        """
        Then we get error 404
        When we get "/items/#a_post#"
        Then we get error 404
        When we get "/posts/#picture#"
        Then we get error 404
        When we get "/posts/#a_item#"
        Then we get error 404
        When we post to "/posts"
        """
        {"blog": "#a_blog#", "post_status": "open", "groups": [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [{"residRef": "#picture#"}], "role": "grpRole:Main"}
        ]}
        """
        Then we get error 404

    @auth
    Scenario: Another tenant can neither read, edit nor use a picture
        When we login as tenant user "alpha_admin"
        When we upload a file "bike.jpg" to "archive"
        When we save "picture" from last response "_id"
        When we save "IF_MATCH_VALUE" from last response "_etag"
        When we post to "blogs"
        """
        [{"title": "Alpha blog", "picture": "#picture#", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        Then we get new resource
        When we save "a_blog" from last response "_id"
        When we get "/blogs/#a_blog#?embedded={"picture":1}"
        Then we get existing resource
        """
        {"picture": {"_id": "#picture#", "type": "picture"}}
        """
        When we get anonymously "/client_blogs/#a_blog#?embedded={"picture":1}"
        Then we get existing resource
        """
        {"picture": {"_id": "#picture#", "type": "picture"}}
        """

        When we login as tenant user "beta_admin"
        When we get "/archive/#picture#"
        Then we get error 404
        When we attempt to patch "/archive/#picture#"
        """
        {"headline": "Hacked"}
        """
        Then we get error 404
        When we post to "blogs"
        """
        [{"title": "Beta blog", "picture": "#picture#", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        Then we get error 400
        """
        {"_issues": {"picture": "__any_value__"}}
        """

    @auth
    Scenario: A picture without a tenant stays readable and usable, but not editable
        When we login as tenant user "alpha_admin"
        When we upload a file "bike.jpg" to "archive"
        When we save "picture" from last response "_id"
        When we save "IF_MATCH_VALUE" from last response "_etag"
        Given archive document "#picture#" has no tenant
        When we get "/archive/#picture#"
        Then we get existing resource
        """
        {"_id": "#picture#", "type": "picture"}
        """
        When we attempt to patch "/archive/#picture#"
        """
        {"headline": "Shared"}
        """
        Then we get error 403
        When we post to "blogs"
        """
        [{"title": "Alpha blog", "picture": "#picture#", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        Then we get new resource

    @auth
    Scenario: Drag and drop needs a login
        When we post anonymously to "/archive/draganddrop/"
        """
        {"image_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==", "mimetype": "image/png"}
        """
        Then we get error 401
        When we login as tenant user "alpha_admin"
        When we post raw to "/archive/draganddrop/"
        """
        {"image_url": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4////fwAJ+wP9KobjigAAAABJRU5ErkJggg==", "mimetype": "image/png"}
        """
        Then we get response code 201
        When we save "dropped" from last response "_id"
        Then archive document "#dropped#" belongs to tenant "#TENANT_A#"
