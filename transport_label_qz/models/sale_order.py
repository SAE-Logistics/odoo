# -*- coding: utf-8 -*-

import base64

from odoo import _, models
from odoo.exceptions import UserError

from .. import qz

# The label is laid out for 4x4 in stock at 203 dpi (812 x 812 dots). No
# label length (^LL) is sent, so the printer feeds to the gap it calibrated
# for: the same label prints on 4x4 or 4x6 stock (blank bottom on 4x6).
COLLECT_LABEL_COPIES = 2
LABEL_WIDTH = 812
MARGIN = 30


def _zpl_text(value, max_chars):
    """One line of field data: flattened, cut to fit, and ZPL control
    characters hex-escaped for ^FH_ so customer text can't break the label."""
    text = " ".join((value or "").split())[:max_chars]
    return "".join("_%02X" % ord(c) if c in "^~_" else c for c in text)


def _text(x, y, size, value, max_chars, reverse=False):
    return "^FO%d,%d^A0N,%d,%d%s^FH_^FD%s^FS" % (
        x, y, size, size, "^FR" if reverse else "", _zpl_text(value, max_chars))


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _collect_label_leg(self):
        self.ensure_one()
        return self.transport_all_leg_ids.sorted(
            lambda leg: (leg.sequence, leg.id))[:1]

    def _collect_label_zpl(self):
        """ZPL for the label stuck on a return pack so the recipient knows
        where it was collected from and the job's reference."""
        self.ensure_one()
        leg = self._collect_label_leg()
        site = leg.from_location
        company = self.company_id
        website = (company.website or "").split("://")[-1].rstrip("/")

        address = [
            leg.from_contact,
            site.commercial_company_name or site.name,
            site.street,
            site.street2,
            site.city,
            site.zip,
        ]
        parts = ["^XA^CI28^PW%d^LH0,0" % LABEL_WIDTH]
        parts.append(_text(MARGIN, 30, 64, _("Collect From"), 30))
        y = 115
        for line in filter(None, address):
            parts.append(_text(MARGIN, y, 36, line, 40))
            y += 42
        parts.append("^FO%d,380^GB%d,3,3^FS" % (MARGIN, LABEL_WIDTH - 2 * MARGIN))
        parts.append(_text(MARGIN, 405, 42, "Ref : %s" % (self.client_order_ref or ""), 32))
        # Customer name in white on a black bar.
        parts.append("^FO%d,470^GB%d,56,56^FS" % (MARGIN, LABEL_WIDTH - 2 * MARGIN))
        parts.append(_text(MARGIN + 12, 480, 40, self.partner_id.commercial_partner_id.name, 34, reverse=True))
        parts.append(_text(MARGIN, 545, 32, self.name, 40))
        parts.append(_text(MARGIN, 690, 30, website, 40))
        parts.append(_text(MARGIN, 730, 30, company.phone, 40))
        parts.append(_text(560, 630, 110, "SAE", 3))
        parts.append(_text(565, 735, 38, "Logistics", 9))
        parts.append("^PQ%d^XZ" % COLLECT_LABEL_COPIES)
        return "".join(parts)

    def action_print_collect_label(self):
        """Send the collect label to the label printer via QZ Tray."""
        self.ensure_one()
        if not self._collect_label_leg().from_location:
            raise UserError(_(
                "Add a transport leg with a pickup address before printing "
                "the collect label."))
        zpl = self._collect_label_zpl()
        return {
            "type": "ir.actions.client",
            "tag": "transport_label_qz.print",
            "params": {
                "printer": qz.label_printer(self.env),
                "data": base64.b64encode(zpl.encode()).decode(),
                "title": _("Collect label %s", self.name),
            },
        }
