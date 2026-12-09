# -*- coding: utf-8 -*-

from odoo import http
from odoo.exceptions import AccessDenied
from odoo.http import request

from .. import qz


class QzLabelController(http.Controller):
    """Certificate and signing endpoints for the QZ Tray connector.

    Internal users only: a signature from SAE's key lets the caller print
    on any PC that trusts SAE's certificate without a prompt.
    """

    def _check_internal(self):
        if not request.env.user._is_internal():
            raise AccessDenied()

    @http.route("/transport_label_qz/certificate", type="json", auth="user")
    def certificate(self):
        self._check_internal()
        return qz.certificate(request.env)

    @http.route("/transport_label_qz/sign", type="json", auth="user")
    def sign(self, message):
        self._check_internal()
        return qz.sign(request.env, message)
