"""
Airtime provisioning API: Airtime provisions, suspends, resumes and cancels
a station's blog and asks for editor login links, which the client exchanges
for a session at `login.LOGIN_PATH`.
"""

from flask import request
from werkzeug.exceptions import default_exceptions

from .endpoints import airtime_blueprint, http_error_response, is_partner_path
from .login import airtime_login_blueprint, init_resource
from . import tasks  # noqa: F401 (registers the purge task)


def _scope_routing_error_to_prefix(app, code):
    # Unknown URLs and wrong methods fail in routing, before Flask knows the
    # blueprint, so only app-level handlers see them (Eve's, which answer in
    # its own shape with CORS). Answer in the contract shape under the
    # prefix and leave every other path to the handler already registered.
    exc_class = default_exceptions[code]
    previous = app.error_handler_spec.get(None, {}).get(code, {}).get(exc_class)

    def handler(error):
        if is_partner_path(request.path):
            return http_error_response(error)
        if previous is not None:
            return previous(error)
        return error

    app.register_error_handler(code, handler)


def init_app(app):
    if airtime_blueprint.name in app.blueprints:
        return
    init_resource(app)
    app.register_blueprint(airtime_blueprint)
    app.register_blueprint(airtime_login_blueprint)
    for code in (404, 405):
        _scope_routing_error_to_prefix(app, code)
