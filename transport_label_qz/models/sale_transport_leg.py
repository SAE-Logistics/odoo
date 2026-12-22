# -*- coding: utf-8 -*-

from odoo import _, models
from odoo.exceptions import UserError

from .. import qz


class SaleTransportLeg(models.Model):
    _inherit = "sale.transport.leg"

    def _leg_thermal_label(self):
        """Latest ZPL label stored on this leg. A cancel-and-rebook stores a
        new label, so the latest one is the live booking's."""
        self.ensure_one()
        return self.env["ir.attachment"].search([
            ("res_model", "=", self._name),
            ("res_id", "=", self.id),
            ("name", "=ilike", "%.zpl"),
        ], order="id desc", limit=1)

    def action_leg_print_label(self):
        """Send the leg's ZPL label to the label printer via QZ Tray."""
        self.ensure_one()
        if self.booking_state != "booked":
            raise UserError(_("Book this leg before printing its label."))
        label = self._leg_thermal_label()
        if not label:
            raise UserError(_(
                "This leg has no ZPL label to print. Only carriers set to "
                "the Zebra (ZPL) label format can print to the label "
                "printer."))
        return {
            "type": "ir.actions.client",
            "tag": "transport_label_qz.print",
            "params": {
                "printer": qz.label_printer(
                    self.env, self._leg_find_delivery_carrier()),
                "data": label.datas.decode(),
                "title": label.name,
            },
        }
