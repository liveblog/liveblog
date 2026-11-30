"""
Airtime provisioning API: Airtime provisions, suspends, resumes and cancels
a station's blog and asks for editor login links, which the client exchanges
for a session at `login.LOGIN_PATH`.
"""

from .endpoints import airtime_blueprint
from .login import airtime_login_blueprint, init_resource
from . import tasks  # noqa: F401 (registers the purge task)


def init_app(app):
    if airtime_blueprint.name in app.blueprints:
        return
    init_resource(app)
    app.register_blueprint(airtime_blueprint)
    app.register_blueprint(airtime_login_blueprint)
