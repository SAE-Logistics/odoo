from odoo.tests.common import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval, time


@tagged('post_install', '-at_install')
class TestPrintFileNames(TransactionCase):
    """Transfer slip PDF names lead with the sales order number."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env['res.partner'].create({'name': 'File Name Customer'})
        cls.out_type = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1).out_type_id

    def _picking(self, **vals):
        return self.env['stock.picking'].create({
            'picking_type_id': self.out_type.id,
            'partner_id': self.customer.id,
            'location_id': self.out_type.default_location_src_id.id,
            'location_dest_id': self.out_type.default_location_dest_id.id,
            **vals,
        })

    def _file_name(self, xmlid, picking):
        report = self.env.ref(xmlid)
        return safe_eval(report.print_report_name, {'object': picking, 'time': time})

    def test_names_use_sale_order_number(self):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'partner_shipping_id': self.customer.id,
        })
        picking = self._picking(origin='SRC-1')
        picking.sale_id = order
        expected = {
            'stock.action_report_delivery': 'Delivery Slip',
            'stock.action_report_picking': 'Picking Slip',
            'sale_goods_order.action_report_picking_and_delivery': 'Picking and Delivery Slip',
        }
        for xmlid, title in expected.items():
            self.assertEqual(
                self._file_name(xmlid, picking),
                f'{title} - {order.name} - File Name Customer',
            )

    def test_names_fall_back_without_sale_order(self):
        with_origin = self._picking(origin='MANUAL-REF')
        self.assertEqual(
            self._file_name('stock.action_report_delivery', with_origin),
            'Delivery Slip - MANUAL-REF - File Name Customer',
        )
        bare = self._picking()
        self.assertEqual(
            self._file_name('stock.action_report_delivery', bare),
            f'Delivery Slip - {bare.name} - File Name Customer',
        )
