# -*- coding: utf-8 -*-
from lxml import etree

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase
from odoo.tools.safe_eval import safe_eval


class TestSundryCharges(TransactionCase):
    """Sundry Charges orders: waste, labour and other non-job charges."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env['res.partner'].create({'name': 'Sundry Customer', 'is_company': True})
        cls.template = cls.env.ref('sale_goods_order.sale_order_template_sundry')
        cls.transport_template = cls.env['sale.order.template'].create({
            'name': 'Sundry Test Transport',
            'order_type': 'transport',
        })
        cls.waste = cls.env['product.product'].create({
            'name': 'General Waste',
            'type': 'service',
            'invoice_policy': 'order',
            'list_price': 55.0,
            'invoice_service_type': 'warehouse',
        })
        cls.plain_service = cls.env['product.product'].create({
            'name': 'Plain Service',
            'type': 'service',
            'invoice_policy': 'order',
            'list_price': 10.0,
        })

    def _order(self, template=None, product=None):
        return self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'sale_order_template_id': (template or self.template).id,
            'order_line': [(0, 0, {
                'product_id': (product or self.waste).id,
                'product_uom_qty': 2,
            })],
        })

    def test_order_type_and_sc_prefix(self):
        order = self._order()
        self.assertEqual(order.order_type, 'sundry')
        self.assertTrue(order.name.startswith('SC'), order.name)

    def test_confirm_creates_no_picking(self):
        order = self._order(product=self.plain_service)
        order.action_confirm()
        self.assertEqual(order.state, 'sale')
        self.assertFalse(order.picking_ids)

    def test_stockable_product_is_refused(self):
        goods = self.env['product.product'].create({'name': 'Boxed Goods', 'type': 'consu'})
        with self.assertRaises(ValidationError):
            self._order(product=goods)

    def test_line_on_sundry_order_goes_to_warehouse_invoice(self):
        order = self._order(product=self.plain_service)
        order.action_confirm()
        invoice_line_vals = order.order_line._prepare_invoice_line()
        self.assertEqual(invoice_line_vals['invoice_service_type'], 'warehouse')

    def test_product_invoice_as_overrides_transport_order(self):
        order = self._order(template=self.transport_template)
        self.assertEqual(order.order_line.invoice_service_type, 'warehouse')
        self.assertFalse(order.order_line._is_transport_charge_line())

    def test_product_change_takes_new_product_invoice_as(self):
        order = self._order(template=self.transport_template, product=self.plain_service)
        self.assertFalse(order.order_line.invoice_service_type)
        order.order_line.product_id = self.waste
        self.assertEqual(order.order_line.invoice_service_type, 'warehouse')

    def _filter_domain(self, name):
        view = self.env.ref('sale_goods_order.sale_order_search_inherit_open_orders')
        arch = etree.fromstring(self.env['sale.order'].get_view(view.inherit_id.id, 'search')['arch'])
        return safe_eval(arch.xpath(f"//filter[@name='{name}']")[0].get('domain'))

    def _in_filter(self, name, order):
        return bool(self.env['sale.order'].search(self._filter_domain(name) + [('id', '=', order.id)]))

    def test_status_filters(self):
        order = self._order()
        self.assertFalse(self._in_filter('open_orders', order))
        order.action_confirm()
        self.assertFalse(self._in_filter('open_orders', order))
        self.assertFalse(self._in_filter('in_progress', order))
        self.assertTrue(self._in_filter('ready_to_invoice', order))
