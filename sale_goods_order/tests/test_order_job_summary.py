from lxml import etree

from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestOrderJobSummary(TransactionCase):
    """Job Summary on the order form: display-only, postcodes from the legs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env['res.partner']
        cls.customer = Partner.create({'name': 'Summary Customer'})
        cls.start = Partner.create({'name': 'Summary Start', 'street': '1 A St', 'zip': 'AA1 1AA'})
        cls.hub = Partner.create({'name': 'Summary Hub', 'street': '2 B St', 'zip': 'BB2 2BB'})
        cls.end = Partner.create({'name': 'Summary End', 'street': '3 C St', 'zip': 'CC3 3CC'})

    def _order(self, order_type, **values):
        template = self.env['sale.order.template'].create({
            'name': f'Summary {order_type}',
            'order_type': order_type,
        })
        values.update({
            'partner_id': self.customer.id,
            'sale_order_template_id': template.id,
        })
        return self.env['sale.order'].create(values)

    def _leg(self, order, from_loc, to_loc, sequence):
        line = order.order_line[:1] or self.env['sale.order.line'].create({
            'order_id': order.id,
            'name': 'Transport',
            'product_uom_qty': 1.0,
            'price_unit': 0.0,
        })
        return self.env['sale.transport.leg'].create({
            'order_line_id': line.id,
            'from_location': from_loc.id,
            'to_location': to_loc.id,
            'sequence': sequence,
        })

    def test_postcodes_fall_back_to_order_addresses_without_legs(self):
        order = self._order('transport', transport_from_id=self.start.id,
                            transport_to_id=self.end.id)
        self.assertEqual(order.summary_collection_postcode, 'AA1 1AA')
        self.assertEqual(order.summary_delivery_postcode, 'CC3 3CC')

        goods_in = self._order('goods_in', collection_address_id=self.start.id,
                               partner_shipping_id=self.end.id)
        self.assertEqual(goods_in.summary_collection_postcode, 'AA1 1AA')
        self.assertEqual(goods_in.summary_delivery_postcode, 'CC3 3CC')

    def test_postcodes_follow_first_and_last_leg(self):
        order = self._order('transport', transport_from_id=self.customer.id,
                            transport_to_id=self.customer.id)
        # Created out of order: sequence decides first and last.
        last = self._leg(order, self.hub, self.end, 2)
        self._leg(order, self.start, self.hub, 1)
        self.assertEqual(order.summary_collection_postcode, 'AA1 1AA')
        self.assertEqual(order.summary_delivery_postcode, 'CC3 3CC')

        # A changed destination shows straight away.
        last.to_location = self.hub
        self.assertEqual(order.summary_delivery_postcode, 'BB2 2BB')

    def test_summary_fields_are_display_only(self):
        arch = etree.fromstring(
            self.env['sale.order'].get_view(self.env.ref('sale.view_order_form').id, 'form')['arch'])
        summary = arch.xpath("//group[@name='order_details']//group[@name='job_summary']")
        self.assertEqual(len(summary), 1)
        fields = summary[0].xpath('./field')
        self.assertEqual(
            [f.get('name') for f in fields],
            ['commitment_date', 'order_note', 'summary_collection_postcode',
             'collect_note', 'summary_delivery_postcode', 'deliver_note'],
        )
        for field in fields:
            with self.subTest(field=field.get('name')):
                self.assertIn(field.get('readonly'), ('1', 'True'))
