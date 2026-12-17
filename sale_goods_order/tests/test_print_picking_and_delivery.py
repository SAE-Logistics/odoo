from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPrintPickingAndDelivery(TransactionCase):
    """Print on a ready delivery order gives picking slip + delivery slip."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Without a document layout report_action returns the layout set-up wizard.
        cls.env.company.external_report_layout_id = cls.env.ref('web.external_layout_standard')
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1)
        cls.customer = cls.env['res.partner'].create({'name': 'Print Test Customer'})
        cls.product = cls.env['product.product'].create({
            'name': 'Print Test Box',
            'type': 'consu',
        })

    def _ready_picking(self, picking_type):
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'partner_id': self.customer.id,
            'location_id': picking_type.default_location_src_id.id,
            'location_dest_id': picking_type.default_location_dest_id.id,
            'move_ids': [(0, 0, {
                'name': self.product.name,
                'product_id': self.product.id,
                'product_uom_qty': 2,
                'product_uom': self.product.uom_id.id,
                'location_id': picking_type.default_location_src_id.id,
                'location_dest_id': picking_type.default_location_dest_id.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        self.assertEqual(picking.state, 'assigned')
        return picking

    def test_delivery_order_prints_both_slips(self):
        picking = self._ready_picking(self.warehouse.out_type_id)
        action = picking.do_print_picking()
        self.assertEqual(action['report_name'], 'sale_goods_order.report_picking_and_delivery')
        self.assertTrue(picking.printed)

    def test_receipt_keeps_standard_picking_slip(self):
        picking = self._ready_picking(self.warehouse.in_type_id)
        action = picking.do_print_picking()
        self.assertEqual(action['report_name'], 'stock.report_picking')
        self.assertTrue(picking.printed)

    def test_mixed_selection_keeps_standard_picking_slip(self):
        pickings = (self._ready_picking(self.warehouse.out_type_id)
                    | self._ready_picking(self.warehouse.in_type_id))
        action = pickings.do_print_picking()
        self.assertEqual(action['report_name'], 'stock.report_picking')

    def test_combined_report_pairs_slips_per_transfer(self):
        first = self._ready_picking(self.warehouse.out_type_id)
        second = self._ready_picking(self.warehouse.out_type_id)
        html = self.env['ir.actions.report']._render_qweb_html(
            'sale_goods_order.action_report_picking_and_delivery',
            (first | second).ids,
        )[0].decode()
        first_pick = html.index('Picking Slip')
        first_delivery = html.index('Delivery Slip', first_pick)
        second_pick = html.index('Picking Slip', first_delivery)
        second_delivery = html.index('Delivery Slip', second_pick)
        self.assertLess(html.index(first.name), first_delivery)
        self.assertLess(first_delivery, html.index(second.name, first_delivery))
        self.assertLess(html.index(second.name, first_delivery), second_delivery)
