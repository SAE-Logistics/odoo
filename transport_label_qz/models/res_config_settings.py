# -*- coding: utf-8 -*-

from odoo import fields, models

from .. import qz


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    qz_label_printer = fields.Char(
        string="Label Printer",
        config_parameter=qz.PARAM_PRINTER,
        default=qz.DEFAULT_PRINTER,
        help="Windows name of the label printer, or part of it (e.g. "
             "TA210). Matches a local or a shared printer on the user's PC.",
    )
    qz_certificate = fields.Text(
        string="QZ Tray Certificate",
        config_parameter=qz.PARAM_CERTIFICATE,
        help="PEM certificate. Install the same file on each PC as QZ "
             "Tray's override.crt so prints don't ask to be allowed.",
    )
    qz_private_key = fields.Text(
        string="QZ Tray Private Key",
        config_parameter=qz.PARAM_PRIVATE_KEY,
        help="PEM private key matching the certificate. Used on the server "
             "to sign print requests; never sent to the browser.",
    )
