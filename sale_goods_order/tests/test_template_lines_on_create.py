from odoo import Command
from odoo.tests.common import TransactionCase


class TestTemplateLinesOnCreate(TransactionCase):
    """Orders created through the API get their template's lines."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env['res.partner'].create({'name': 'API Customer'})
        cls.ship_to = cls.env['res.partner'].create({
            'name': 'API Ship To', 'parent_id': cls.customer.id, 'type': 'delivery',
        })
        cls.service, cls.other = cls.env['product.product'].create([
            {'name': 'Template Service', 'type': 'service'},
            {'name': 'Caller Service', 'type': 'service'},
        ])
        cls.template = cls.env['sale.order.template'].create({
            'name': 'API Goods Out',
            'order_type': 'goods_out',
            'sale_order_template_line_ids': [
                Command.create({'display_type': 'line_section', 'name': 'Fulfillment', 'sequence': 10}),
                Command.create({'product_id': cls.service.id, 'product_uom_qty': 1, 'sequence': 11}),
                Command.create({'display_type': 'line_section', 'name': 'Transport', 'sequence': 12}),
            ],
        })

    def _layout(self, order):
        return [
            line.name if line.display_type else line.product_id.name
            for line in order.order_line.sorted(lambda l: (l.sequence, l.id))
        ]

    def test_template_lines_added_when_none_given(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'partner_shipping_id': self.ship_to.id,
            'sale_order_template_id': self.template.id,
        })
        self.assertEqual(self._layout(order), ['Fulfillment', 'Template Service', 'Transport'])
        self.assertEqual(order.order_line.sorted('sequence')[0].sequence, -99)

    def test_charge_lands_in_section_after_api_create(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'partner_shipping_id': self.ship_to.id,
            'sale_order_template_id': self.template.id,
        })
        sequence = order._section_end_sequence(('fulfillment', 'fulfilment'))
        self.assertIsNotNone(sequence)
        self.env['sale.order.line'].create({
            'order_id': order.id, 'product_id': self.other.id, 'sequence': sequence,
        })
        self.assertEqual(
            self._layout(order),
            ['Fulfillment', 'Template Service', 'Caller Service', 'Transport'],
        )

    def test_caller_lines_kept(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'partner_shipping_id': self.ship_to.id,
            'sale_order_template_id': self.template.id,
            'order_line': [Command.create({'product_id': self.other.id})],
        })
        self.assertEqual(self._layout(order), ['Caller Service'])

    def test_no_template_no_lines(self):
        order = self.env['sale.order'].create({'partner_id': self.customer.id})
        self.assertFalse(order.order_line)
