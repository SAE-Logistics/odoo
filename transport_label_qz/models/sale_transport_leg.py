# -*- coding: utf-8 -*-

from odoo import _, models
from odoo.exceptions import UserError

from .. import qz

# Raw thermal printer languages Print Label can send: Zebra ZPL, Eltron
# EPL and Citizen CLP. QZ Tray passes the bytes through unchanged.
THERMAL_LABEL_EXTENSIONS = ("zpl", "epl", "clp")


class SaleTransportLeg(models.Model):
    _inherit = "sale.transport.leg"

    def _leg_thermal_label(self):
        """Latest thermal (ZPL/EPL/CLP) label stored on this leg. A
        cancel-and-rebook stores a new label, so the latest one is the live
        booking's."""
        self.ensure_one()
        name_domain = ["|"] * (len(THERMAL_LABEL_EXTENSIONS) - 1) + [
            ("name", "=ilike", "%%.%s" % ext)
            for ext in THERMAL_LABEL_EXTENSIONS]
        return self.env["ir.attachment"].search([
            ("res_model", "=", self._name),
            ("res_id", "=", self.id),
        ] + name_domain, order="id desc", limit=1)

    def action_leg_print_label(self):
        """Send the leg's thermal label to the label printer via QZ Tray."""
        self.ensure_one()
        if self.booking_state != "booked":
            raise UserError(_("Book this leg before printing its label."))
        label = self._leg_thermal_label()
        if not label:
            raise UserError(_(
                "This leg has no thermal label to print. Set the carrier's "
                "label format to Zebra (ZPL), Eltron (EPL) or Citizen (CLP) "
                "to print to the label printer."))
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
