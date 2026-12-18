# -*- coding: utf-8 -*-

import base64

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.transport_label_qz import qz


@tagged("post_install", "-at_install")
class TestCollectLabel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({
            "website": "https://www.example-logistics.com/",
            "phone": "01234 567890",
        })
        customer = cls.env["res.partner"].create({
            "name": "Optics Returns Ltd", "is_company": True})
        hospital = cls.env["res.partner"].create({
            "name": "City Hospital", "is_company": True})
        cls.site = cls.env["res.partner"].create({
            "name": "Goods In",
            "parent_id": hospital.id,
            "type": "delivery",
            "street": "PROCUREMENT GOODS IN",
            "street2": "Hills Road",
            "city": "Cambridge",
            "zip": "CB2 0QQ",
        })
        cls.second_site = cls.env["res.partner"].create({
            "name": "Depot", "city": "Leeds", "zip": "LS1 1AA"})
        cls.depot = cls.env["res.partner"].create({
            "name": "Returns Dept", "zip": "B98 9ND"})
        template = cls.env["sale.order.template"].create({
            "name": "Collect Transport", "order_type": "transport"})
        cls.order = cls.env["sale.order"].create({
            "partner_id": customer.id,
            "sale_order_template_id": template.id,
            "client_order_ref": "SG-2026-1^4~8_6",
        })
        cls.line = cls.env["sale.order.line"].create({
            "order_id": cls.order.id, "name": "Transport",
            "product_uom_qty": 1.0, "price_unit": 0.0,
        })

    def _leg(self, sequence, from_location, to_location, contact=False):
        return self.env["sale.transport.leg"].create({
            "order_line_id": self.line.id,
            "sequence": sequence,
            "from_location": from_location.id,
            "to_location": to_location.id,
            "from_contact": contact,
        })

    def test_no_leg_refuses(self):
        with self.assertRaises(UserError):
            self.order.action_print_collect_label()

    def test_label_content(self):
        self._leg(2, self.second_site, self.depot)
        self._leg(1, self.site, self.second_site, contact="Stacey Castle")
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRINTER, "GK420d")

        action = self.order.action_print_collect_label()
        self.assertEqual(action["tag"], "transport_label_qz.print")
        self.assertEqual(action["params"]["printer"], "GK420d")
        zpl = base64.b64decode(action["params"]["data"]).decode()

        # First leg by sequence is the collection point.
        for text in ("Collect From", "Stacey Castle", "City Hospital",
                     "PROCUREMENT GOODS IN", "Hills Road", "Cambridge",
                     "CB2 0QQ", "Optics Returns Ltd", self.order.name,
                     "www.example-logistics.com", "01234 567890"):
            self.assertIn("^FD%s^FS" % text, zpl)
        self.assertNotIn("Leeds", zpl)
        # Control characters in customer text are hex-escaped.
        self.assertIn("^FDRef : SG-2026-1_5E4_7E8_5F6^FS", zpl)
        # 4x4 width, no fixed length so it also prints on 4x6, 2 copies.
        self.assertTrue(zpl.startswith("^XA"))
        self.assertIn("^PW812", zpl)
        self.assertNotIn("^LL", zpl)
        self.assertTrue(zpl.endswith("^PQ2^XZ"))
