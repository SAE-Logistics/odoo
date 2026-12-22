# -*- coding: utf-8 -*-

from odoo import fields, models


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    qz_label_printer = fields.Char(
        string="Label Printer",
        help="Windows name of the printer, or part of it, that this "
             "carrier's labels print to through QZ Tray (e.g. ZD421). Leave "
             "empty to use the Label Printer in Inventory settings.",
    )
