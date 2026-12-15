# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = "product.template"

    is_surcharge_product = fields.Boolean(
        string="Surcharge",
        help="An extra charge on a transport job (fuel, congestion, late charge, etc.). "
             "Extra charges are always 0% VAT on international jobs.",
    )
    surcharge_vat_rule = fields.Selection(
        [
            ("standard", "Standard on UK jobs (product's customer tax)"),
            ("zero", "Zero-rated (T0, 0%) on all jobs"),
        ],
        string="Surcharge VAT",
        default="standard",
        required=True,
        help="VAT on this extra charge for UK jobs. On international jobs (any leg starts "
             "or ends outside the UK) every extra charge is 0%, whatever this rule says.",
    )

    invoice_service_type = fields.Selection(
        [
            ("warehouse", "Warehouse"),
            ("transport", "Transport"),
        ],
        string="Invoice As",
        help="Which invoice this charge goes on, whatever the order type. Leave empty "
             "to follow the order (transport legs and transport orders go on the "
             "transport invoice, everything else on the warehouse invoice).",
    )
