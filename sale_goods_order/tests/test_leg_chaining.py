from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestLegChaining(TransactionCase):
    """Changing a leg's destination moves the next leg's start with it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env['res.partner']
        cls.customer = Partner.create({'name': 'Chain Customer'})
        cls.a = Partner.create({'name': 'Chain A', 'zip': 'AA1 1AA'})
        cls.b = Partner.create({'name': 'Chain B', 'zip': 'BB2 2BB'})
        cls.c = Partner.create({'name': 'Chain C', 'zip': 'CC3 3CC'})
        cls.x = Partner.create({'name': 'Chain X', 'zip': 'XX9 9XX'})
        template = cls.env['sale.order.template'].create({
            'name': 'Chain Transport',
            'order_type': 'transport',
        })
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.customer.id,
            'sale_order_template_id': template.id,
            'transport_from_id': cls.a.id,
            'transport_to_id': cls.c.id,
        })
        cls.line = cls.env['sale.order.line'].create({
            'order_id': cls.order.id,
            'name': 'Transport',
            'product_uom_qty': 1.0,
            'price_unit': 0.0,
        })

    def _leg(self, from_loc, to_loc, sequence, **extra):
        values = {
            'order_line_id': self.line.id,
            'from_location': from_loc.id if from_loc else False,
            'to_location': to_loc.id,
            'sequence': sequence,
        }
        values.update(extra)
        return self.env['sale.transport.leg'].create(values)

    def _option(self, leg):
        return self.env['sale.carrier.service.option'].create({
            'name': 'Quote',
            'transport_leg_id': leg.id,
        })

    def _notes(self):
        return self.order.message_ids.mapped('body')

    def test_next_leg_follows_new_destination(self):
        leg1 = self._leg(self.a, self.b, 1, to_contact='Bob')
        leg2 = self._leg(self.b, self.c, 2, from_contact='Bob')
        quote = self._option(leg2)

        leg1.write({'to_location': self.x.id, 'to_contact': 'Xena'})

        self.assertEqual(leg2.from_location, self.x)
        self.assertEqual(leg2.from_postcode, 'XX9 9XX')
        self.assertEqual(leg2.from_contact, 'Xena')
        self.assertFalse(quote.exists(), 'Quotes for the old start must be dropped.')
        self.assertTrue(any('now follows the new destination' in b for b in self._notes()))

    def test_empty_next_start_is_filled(self):
        leg1 = self._leg(self.a, self.b, 1)
        leg2 = self._leg(False, self.c, 2)
        leg1.to_location = self.x
        self.assertEqual(leg2.from_location, self.x)

    def test_next_leg_starting_elsewhere_is_left_alone(self):
        leg1 = self._leg(self.a, self.b, 1)
        leg2 = self._leg(self.c, self.a, 2)
        notes_before = len(self.order.message_ids)
        leg1.to_location = self.x
        self.assertEqual(leg2.from_location, self.c)
        self.assertEqual(len(self.order.message_ids), notes_before)

    def test_committed_next_leg_is_skipped_with_a_note(self):
        cases = {
            'carrier': lambda leg: leg.write({'carrier_service_id': self._option(leg).id}),
            'internal': lambda leg: leg.write({'is_internal': True}),
            'completed': lambda leg: leg.write({'state': 'completed'}),
        }
        for label, commit in cases.items():
            with self.subTest(label):
                leg1 = self._leg(self.a, self.b, 1)
                leg2 = self._leg(self.b, self.c, 2)
                commit(leg2)
                leg1.to_location = self.x
                self.assertEqual(leg2.from_location, self.b)
                self.assertTrue(any('was not updated' in b for b in self._notes()))
                (leg1 | leg2).with_context(skip_leg_chaining=True).write({'state': 'scheduled'})
                (leg1 | leg2).unlink()

    def test_follows_route_order_not_creation_order(self):
        leg2 = self._leg(self.b, self.c, 2)
        leg1 = self._leg(self.a, self.b, 1)
        leg1.to_location = self.x
        self.assertEqual(leg2.from_location, self.x)
        leg2.to_location = self.a  # last leg: nothing after it
        self.assertEqual(leg1.from_location, self.a)

    def test_merge_does_not_chain(self):
        leg1 = self._leg(self.a, self.b, 1)
        leg2 = self._leg(self.b, self.c, 2)
        leg3 = self._leg(self.c, self.a, 3)
        (leg1 | leg2).merge_transport_legs(leg1)
        self.assertEqual(leg1.to_location, self.c)
        self.assertEqual(leg3.from_location, self.c)
        self.assertFalse(any('next leg' in b or 'now follows' in b for b in self._notes()))
