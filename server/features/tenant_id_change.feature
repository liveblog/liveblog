Feature: Documents cannot be moved to another tenant

    @auth
    Scenario Outline: A tenant cannot move its <resource> to another tenant
        Given system themes
        Given a tenant "Tenant B"
        And a user "b_admin" for current tenant
        Given we save the current tenant id as "TENANT_B"
        Given a tenant "Tenant A"
        And a user "a_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        When we login as tenant user "a_admin"
        When we post to "blogs"
        """
        [{"title": "A blog", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "blog_id" from last response "_id"
        When we post to "<resource>"
        """
        <payload>
        """
        Then we get OK response
        When we save "doc_id" from last response "_id"

        # patched with the etag of the created document, since items are not
        # served with one
        When we patch latest without assert
        """
        {"tenant_id": "#TENANT_B#"}
        """
        Then we get error 400
        """
        {"_issues": {"validator exception": "403: The tenant of a document cannot be changed"}}
        """

        When we get "/<resource>/#doc_id#"
        Then we get existing resource
        """
        {"tenant_id": "#TENANT_A#"}
        """
        When we login as tenant user "b_admin"
        When we get "/<resource>/#doc_id#"
        Then we get error 404

        Examples:
            | resource       | payload                                                                                                        |
            | blogs          | {"title": "Moved blog", "blog_preferences": {"theme": "classic", "language": "en"}}                            |
            | posts          | {"headline": "Moved post", "blog": "#blog_id#"}                                                                |
            | items          | {"text": "Moved item", "blog": "#blog_id#", "item_type": "text"}                                               |
            | polls          | {"blog": "#blog_id#", "text": "Moved poll", "poll_body": {"question": "Q?", "answers": [{"option": "Yes", "votes": 0}]}} |
            | outputs        | {"name": "Moved output", "blog": "#blog_id#", "theme": "classic"}                                              |
            | collections    | {"name": "Moved collection"}                                                                                   |
            | advertisements | {"name": "Moved advertisement", "text": "<p>Ad</p>"}                                                           |
            | freetypes      | {"name": "Moved freetype", "template": "<p>$name</p>"}                                                         |

    @auth
    Scenario: A user cannot move itself to another tenant
        Given system themes
        Given a tenant "Tenant B"
        And a user "b_admin" for current tenant
        Given we save the current tenant id as "TENANT_B"
        Given a tenant "Tenant A"
        And a user "a_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        Given we save the id of user "a_admin" as "A_ADMIN"
        When we login as tenant user "a_admin"
        # `tenant_id` is not part of the liveblog_users schema
        When we patch "/liveblog_users/#A_ADMIN#"
        """
        {"tenant_id": "#TENANT_B#"}
        """
        Then we get error 400
        """
        {"_issues": {"tenant_id": "unknown field"}}
        """
        When we get "/liveblog_users/#A_ADMIN#"
        Then we get existing resource
        """
        {"tenant_id": "#TENANT_A#"}
        """

    @auth
    Scenario: Sending the stored tenant back with an update keeps working
        Given system themes
        Given a tenant "Tenant A"
        And a user "a_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        When we login as tenant user "a_admin"
        When we post to "blogs"
        """
        [{"title": "A blog", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "blog_id" from last response "_id"
        When we patch "/blogs/#blog_id#"
        """
        {"title": "Renamed blog", "tenant_id": "#TENANT_A#"}
        """
        Then we get OK response
        When we post to "items"
        """
        [{"text": "An item", "blog": "#blog_id#", "item_type": "text"}]
        """
        When we save "item_id" from last response "_id"
        When we patch latest
        """
        {"text": "Edited item", "tenant_id": "#TENANT_A#"}
        """
        When we get "/blogs/#blog_id#"
        Then we get existing resource
        """
        {"title": "Renamed blog", "tenant_id": "#TENANT_A#"}
        """
        When we get "/items/#item_id#"
        Then we get existing resource
        """
        {"text": "Edited item", "tenant_id": "#TENANT_A#"}
        """

    @auth
    Scenario: A replaced document stays with its tenant
        Given system themes
        Given a tenant "Tenant B"
        And a user "b_admin" for current tenant
        Given we save the current tenant id as "TENANT_B"
        Given a tenant "Tenant A"
        And a user "a_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        When we login as tenant user "a_admin"
        When we post to "blogs"
        """
        [{"title": "A blog", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "blog_id" from last response "_id"

        When we put to "/blogs/#blog_id#" with its etag
        """
        {"title": "Moved blog", "tenant_id": "#TENANT_B#", "blog_preferences": {"theme": "classic", "language": "en"}}
        """
        Then we get error 400
        """
        {"_issues": {"validator exception": "403: The tenant of a document cannot be changed"}}
        """
        When we put to "/blogs/#blog_id#" with its etag
        """
        {"title": "Replaced blog", "blog_preferences": {"theme": "classic", "language": "en"}}
        """
        Then we get OK response
        When we get "/blogs/#blog_id#"
        Then we get existing resource
        """
        {"title": "Replaced blog", "tenant_id": "#TENANT_A#"}
        """
        When we login as tenant user "b_admin"
        When we get "/blogs/#blog_id#"
        Then we get error 404

    @auth
    Scenario: Public endpoints do not expose the tenant
        Given system themes
        Given a tenant "Tenant A"
        And a user "a_admin" for current tenant
        Given we save the current tenant id as "TENANT_A"
        Given we save the id of user "a_admin" as "A_ADMIN"
        When we login as tenant user "a_admin"
        When we post to "blogs"
        """
        [{"title": "A blog", "users_can_comment": "enabled", "blog_preferences": {"theme": "classic", "language": "en"}}]
        """
        When we save "blog_id" from last response "_id"
        When we post to "items"
        """
        [{"text": "An item", "blog": "#blog_id#", "item_type": "text"}]
        """
        When we save "item_id" from last response "_id"
        When we post to "posts"
        """
        {"blog": "#blog_id#", "post_status": "open", "groups": [
            {"id": "root", "refs": [{"idRef": "main"}], "role": "grpRole:NEP"},
            {"id": "main", "refs": [{"residRef": "#item_id#"}], "role": "grpRole:Main"}
        ]}
        """
        When we save "post_id" from last response "_id"
        When we post to "polls"
        """
        [{"blog": "#blog_id#", "text": "A poll", "poll_body": {"question": "Q?", "answers": [{"option": "Yes", "votes": 0}]}}]
        """
        When we save "poll_id" from last response "_id"

        When we get anonymously "/client_blogs/#blog_id#"
        Then we get existing resource
        """
        {"title": "A blog"}
        """
        And the response does not contain "tenant_id"
        When we get anonymously "/client_posts/#post_id#"
        Then we get existing resource
        """
        {"_id": "#post_id#"}
        """
        And the response does not contain "tenant_id"
        When we get anonymously "/client_blogs/#blog_id#/posts"
        Then we get list with 1 items
        And the response does not contain "tenant_id"
        When we get anonymously "/client_items/#item_id#"
        Then we get existing resource
        """
        {"text": "An item"}
        """
        And the response does not contain "tenant_id"
        When we get anonymously "/client_polls/#poll_id#"
        Then we get existing resource
        """
        {"text": "A poll"}
        """
        And the response does not contain "tenant_id"
        When we get anonymously "/client_users/#A_ADMIN#"
        Then we get existing resource
        """
        {"_id": "#A_ADMIN#"}
        """
        And the response does not contain "tenant_id"

        When we post anonymously to "/client_items"
        """
        {"text": "hi", "commenter": "reader", "client_blog": "#blog_id#", "item_type": "comment"}
        """
        Then we get response code 201
        And the response does not contain "tenant_id"
        When we save "comment_item_id" from last response "_id"
        When we post anonymously to "/client_comments"
        """
        {"client_blog": "#blog_id#", "groups": [{"id": "root", "refs": [{"idRef": "main"}]}, {"id": "main", "refs": [{"residRef": "#comment_item_id#"}]}]}
        """
        Then we get response code 201
        And the response does not contain "tenant_id"

        When we get "/blogs/#blog_id#"
        Then we get existing resource
        """
        {"tenant_id": "#TENANT_A#"}
        """
