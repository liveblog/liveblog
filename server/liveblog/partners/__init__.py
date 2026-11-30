"""
Server-to-server APIs for partners that provision Live Blog accounts.
"""

from . import airtime


def init_app(app):
    airtime.init_app(app)
