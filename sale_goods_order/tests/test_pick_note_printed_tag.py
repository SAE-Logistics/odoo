from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPickNotePrintedTag(TransactionCase):
    """Print on a Goods Out delivery order tags the order until validation."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.external_report_layout_id = cls.env.ref('web.external_layout_standard')
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1)
        cls.customer = cls.env['res.partner'].create({'name': 'Tag Test Customer'})
        cls.product = cls.env['product.product'].create({'name': 'Tag Test Box', 'type': 'consu'})
        cls.tag = cls.env.ref('sale_goods_order.tag_pick_note_printed')

    def _order(self, order_type='goods_out'):
        template = self.env['sale.order.template'].create({
            'name': f'Tag Test {order_type}',
            'order_type': order_type,
        })
        return self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'partner_shipping_id': self.customer.id,
            'collection_address_id': self.customer.id,
            'sale_order_template_id': template.id,
            'order_line': [(0, 0, {'product_id': self.product.id, 'product_uom_qty': 1})],
        })

    def _ready_picking(self, order, picking_type=None):
        picking_type = picking_type or self.warehouse.out_type_id
        src = picking_type.default_location_src_id
        dest = picking_type.default_location_dest_id
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'partner_id': self.customer.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'move_ids': [(0, 0, {
                'name': self.product.name,
                'product_id': self.product.id,
                'product_uom_qty': 1,
                'product_uom': self.product.uom_id.id,
                'location_id': src.id,
                'location_dest_id': dest.id,
                'sale_line_id': order.order_line.filtered(
                    lambda line: line.product_id == self.product)[:1].id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        picking.sale_id = order
        return picking

    def test_print_tags_and_notes_then_validation_clears(self):
        order = self._order()
        picking = self._ready_picking(order)
        self.assertNotIn(self.tag, order.tag_ids)

        picking.do_print_picking()
        self.assertIn(self.tag, order.tag_ids)
        self.assertTrue(order.message_ids.filtered(
            lambda m: 'Pick note printed' in (m.body or '') and picking.name in m.body))

        picking.move_ids.picked = True
        picking._action_done()
        self.assertEqual(picking.state, 'done')
        self.assertNotIn(self.tag, order.tag_ids)

    def test_cancel_clears_tag(self):
        order = self._order()
        picking = self._ready_picking(order)
        picking.do_print_picking()
        picking.action_cancel()
        self.assertNotIn(self.tag, order.tag_ids)

    def test_other_orders_not_tagged(self):
        goods_in = self._order('goods_in')
        receipt = self._ready_picking(goods_in, self.warehouse.in_type_id)
        receipt.do_print_picking()
        self.assertNotIn(self.tag, goods_in.tag_ids)
