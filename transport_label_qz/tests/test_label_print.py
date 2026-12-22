# -*- coding: utf-8 -*-

import base64
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.transport_label_qz import qz

ZPL = b"^XA^FO50,50^FDleg label^FS^XZ"


@tagged("post_install", "-at_install")
class TestLabelPrint(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        customer, loc_a, loc_b = cls.env["res.partner"].create([
            {"name": "QZ Customer"},
            {"name": "QZ Location A"},
            {"name": "QZ Location B"},
        ])
        template = cls.env["sale.order.template"].create({
            "name": "QZ Transport", "order_type": "transport"})
        order = cls.env["sale.order"].create({
            "partner_id": customer.id,
            "sale_order_template_id": template.id,
        })
        line = cls.env["sale.order.line"].create({
            "order_id": order.id, "name": "Transport",
            "product_uom_qty": 1.0, "price_unit": 0.0,
        })
        cls.leg = cls.env["sale.transport.leg"].create({
            "order_line_id": line.id,
            "from_location": loc_a.id,
            "to_location": loc_b.id,
        })

    def _store(self, name, content):
        return self.env["ir.attachment"].create({
            "name": name,
            "datas": base64.b64encode(content),
            "res_model": self.leg._name,
            "res_id": self.leg.id,
        })

    # -- leg action -----------------------------------------------------
    def test_unbooked_leg_refuses(self):
        self._store("label.zpl", ZPL)
        with self.assertRaises(UserError):
            self.leg.action_leg_print_label()

    def test_booked_leg_without_zpl_refuses(self):
        self.leg.booking_state = "booked"
        self._store("label.pdf", b"%PDF-1.4")
        with self.assertRaises(UserError):
            self.leg.action_leg_print_label()

    def test_prints_latest_zpl_to_configured_printer(self):
        self.leg.booking_state = "booked"
        self._store("old.zpl", b"^XAold^XZ")
        self._store("DPD-Local-Label-1.ZPL", ZPL)
        self._store("copy.pdf", b"%PDF-1.4")
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRINTER, "GK420d")
        action = self.leg.action_leg_print_label()
        self.assertEqual(action["tag"], "transport_label_qz.print")
        self.assertEqual(action["params"]["printer"], "GK420d")
        self.assertEqual(action["params"]["title"], "DPD-Local-Label-1.ZPL")
        self.assertEqual(base64.b64decode(action["params"]["data"]), ZPL)

    def test_prints_epl_and_clp_labels(self):
        self.leg.booking_state = "booked"
        self._store("DPD-Local-Label-1.zpl", ZPL)
        self._store("DPD-Local-Label-2.epl", b"N\nA50,50,0,3,1,1,N,\"epl\"\nP1\n")
        action = self.leg.action_leg_print_label()
        self.assertEqual(action["params"]["title"], "DPD-Local-Label-2.epl")
        self._store("DPD-Local-Label-3.CLP", b"clp label")
        action = self.leg.action_leg_print_label()
        self.assertEqual(action["params"]["title"], "DPD-Local-Label-3.CLP")
        self.assertEqual(
            base64.b64decode(action["params"]["data"]), b"clp label")

    def test_carrier_printer_overrides_global(self):
        self.leg.booking_state = "booked"
        self._store("APC-Label-1.zpl", ZPL)
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRINTER, "TA210")
        carrier = self.env["delivery.carrier"].search([], limit=1)
        leg_cls = type(self.leg)
        with patch.object(leg_cls, "_leg_find_delivery_carrier",
                          lambda leg: carrier):
            carrier.qz_label_printer = "  ZD421 "
            action = self.leg.action_leg_print_label()
            self.assertEqual(action["params"]["printer"], "ZD421")
            # No carrier printer: falls back to the global one.
            carrier.qz_label_printer = False
            action = self.leg.action_leg_print_label()
            self.assertEqual(action["params"]["printer"], "TA210")

    def test_default_printer(self):
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRINTER, False)
        self.assertEqual(qz.label_printer(self.env), qz.DEFAULT_PRINTER)

    # -- signing --------------------------------------------------------
    def test_sign_without_key_is_unsigned(self):
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRIVATE_KEY, False)
        self.assertEqual(qz.sign(self.env, "request"), "")

    def test_sign_verifies_with_public_key(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        self.env["ir.config_parameter"].set_param(qz.PARAM_PRIVATE_KEY, pem)
        signature = qz.sign(self.env, "request to sign")
        key.public_key().verify(
            base64.b64decode(signature), b"request to sign",
            padding.PKCS1v15(), hashes.SHA512())

    def test_settings_round_trip_pem_fields(self):
        # Regression: Text fields with config_parameter broke the whole
        # Settings form (default_get raised on res.config.settings).
        pem = "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----"
        settings = self.env["res.config.settings"].create({
            "qz_certificate": pem,
            "qz_private_key": "key\nlines",
        })
        settings.execute()
        params = self.env["ir.config_parameter"]
        self.assertEqual(params.get_param(qz.PARAM_CERTIFICATE), pem)
        self.assertEqual(params.get_param(qz.PARAM_PRIVATE_KEY), "key\nlines")
        values = self.env["res.config.settings"].default_get(
            ["qz_certificate", "qz_private_key", "qz_label_printer"])
        self.assertEqual(values["qz_certificate"], pem)
        self.assertEqual(values["qz_private_key"], "key\nlines")
