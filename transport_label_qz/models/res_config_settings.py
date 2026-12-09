# -*- coding: utf-8 -*-

from odoo import api, fields, models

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
    # Text fields can't use config_parameter (Odoo only allows it on
    # scalar types), so the PEMs are read and written in get/set_values.
    qz_certificate = fields.Text(
        string="QZ Tray Certificate",
        help="PEM certificate. Install the same file on each PC as QZ "
             "Tray's override.crt so prints don't ask to be allowed.",
    )
    qz_private_key = fields.Text(
        string="QZ Tray Private Key",
        help="PEM private key matching the certificate. Used on the server "
             "to sign print requests; never sent to the browser.",
    )

    @api.model
    def get_values(self):
        res = super().get_values()
        params = self.env["ir.config_parameter"].sudo()
        res.update(
            qz_certificate=params.get_param(qz.PARAM_CERTIFICATE, ""),
            qz_private_key=params.get_param(qz.PARAM_PRIVATE_KEY, ""),
        )
        return res

    def set_values(self):
        super().set_values()
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(qz.PARAM_CERTIFICATE, self.qz_certificate or False)
        params.set_param(qz.PARAM_PRIVATE_KEY, self.qz_private_key or False)
