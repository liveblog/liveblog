import pytest
from flask import Flask

from ..utils import (
    blog_comments_override,
    build_blog_public_url,
    build_embed_code,
    build_embed_url,
    get_blog_path,
)


@pytest.fixture
def mock_app():
    class MockApp:
        config = {"SERVER_NAME": "liveblog.pro", "EMBED_PROTOCOL": "https://"}

    return MockApp()


def test_build_blog_public_url_with_all_params(mock_app):
    blog_id = "123"
    theme = "dark"
    output_id = "456"
    expected_url = "https://liveblog.pro/embed/123/456/theme/dark"

    assert build_blog_public_url(mock_app, blog_id, theme, output_id) == expected_url


def test_build_blog_public_url_without_output_id(mock_app):
    blog_id = "123"
    theme = "light"
    expected_url = "https://liveblog.pro/embed/123"

    assert build_blog_public_url(mock_app, blog_id, theme) == expected_url


def test_get_blog_path_with_all_params():
    blog_id = "123"
    theme = "dark"
    output_id = "456"
    expected_url = "blogs/123/dark/456/index.html"

    assert get_blog_path(blog_id, theme, output_id) == expected_url


def test_get_blog_path_without_output_id():
    blog_id = "123"
    theme = None
    output_id = None
    expected_url = "blogs/123/index.html"

    assert get_blog_path(blog_id, theme, output_id) == expected_url


@pytest.mark.parametrize(
    "blog, expected",
    [
        ({"blog_status": "open"}, None),
        ({"blog_status": "open", "users_can_comment": "unset"}, None),
        ({"blog_status": "open", "users_can_comment": "enabled"}, True),
        ({"blog_status": "open", "users_can_comment": "disabled"}, False),
        ({"blog_status": "closed", "users_can_comment": "enabled"}, False),
        ({"blog_status": "deleted", "users_can_comment": "enabled"}, False),
    ],
)
def test_blog_comments_override(blog, expected):
    assert blog_comments_override(blog) is expected


@pytest.fixture
def client_url_app():
    app = Flask(__name__)
    app.config["CLIENT_URL"] = "https://lb.example.com"
    with app.app_context():
        yield app


def test_build_embed_code_fixed_height(client_url_app):
    blog = {
        "public_url": "https://cdn.example.com/blogs/1/index.html",
        "blog_preferences": {},
    }
    assert build_embed_code(blog) == (
        '<script src="https://lb.example.com/embed.js" defer></script>\n'
        '<iframe id="liveblog-iframe" width="100%" height="715" src="https://cdn.example.com/blogs/1/index.html" '
        'frameborder="0" allowfullscreen></iframe>'
    )


def test_build_embed_code_responsive(client_url_app):
    blog = {
        "public_url": "https://cdn.example.com/blogs/1/index.html",
        "blog_preferences": {"embed_height_responsive_default": True},
    }
    assert build_embed_code(blog) == (
        '<script src="https://lb.example.com/embed.js" defer></script>\n'
        '<iframe id="liveblog-iframe" width="100%" scrolling="no" src="https://cdn.example.com/blogs/1/index.html" '
        'data-responsive="yes" frameborder="0" allowfullscreen></iframe>'
    )


def test_build_embed_code_without_blog_preferences(client_url_app):
    code = build_embed_code(
        {"public_url": "https://cdn.example.com/blogs/1/index.html"}
    )
    assert 'height="715"' in code


def test_build_embed_code_upgrades_http(client_url_app):
    code = build_embed_code({"public_url": "http://cdn.example.com/blogs/1/index.html"})
    assert 'src="https://cdn.example.com/blogs/1/index.html"' in code
    assert "http://" not in code


def test_build_embed_code_keeps_client_url_trailing_slash(client_url_app):
    client_url_app.config["CLIENT_URL"] = "https://lb.example.com/"
    code = build_embed_code(
        {"public_url": "https://cdn.example.com/blogs/1/index.html"}
    )
    assert code.startswith(
        '<script src="https://lb.example.com//embed.js" defer></script>\n'
    )


def test_build_embed_code_upgrades_http_client_url(client_url_app):
    # What settings make of a protocol-relative SUPERDESK_CLIENT_URL.
    client_url_app.config["CLIENT_URL"] = "http://lb.example.com"
    code = build_embed_code(
        {"public_url": "https://cdn.example.com/blogs/1/index.html"}
    )
    assert code.startswith(
        '<script src="https://lb.example.com/embed.js" defer></script>\n'
    )


@pytest.mark.parametrize("blog", [{}, {"public_url": None}, {"public_url": ""}])
def test_build_embed_code_without_public_url(client_url_app, blog):
    assert build_embed_code(blog) is None
    assert build_embed_url(blog) is None


def test_build_embed_url():
    assert (
        build_embed_url({"public_url": "http://cdn.example.com/b/1"})
        == "https://cdn.example.com/b/1"
    )
    assert (
        build_embed_url({"public_url": "https://cdn.example.com/b/1"})
        == "https://cdn.example.com/b/1"
    )
