import json
import logging
from urllib.parse import quote_plus

import requests

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from .sale_order import TRANSPORT_SECTION_NAMES


_logger = logging.getLogger(__name__)

class SaleTransportLeg(models.Model):
    _name = 'sale.transport.leg'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Sale Transport Leg'

    name = fields.Char(string='Name')
    sequence = fields.Integer(string='Sequence', default=1)
    preferred_service_id = fields.Many2one('sale.transport.service', string='Service Type')
    order_line_id = fields.Many2one('sale.order.line', string='Sale Order Line')
    picking_id = fields.Many2one('stock.picking', string='Delivery')
    order_id = fields.Many2one(
        'sale.order',
        string='Sale Order',
        compute='_compute_order_id',
        store=True,
    )
    customer_id = fields.Many2one(related='order_id.partner_id', string='Company Name')
    from_location = fields.Many2one('res.partner', string='Company (Pickup)')
    from_date = fields.Date(string='Date (Pickup)')
    from_postcode = fields.Char(string='Post Code (Pickup)', compute='_compute_from_partner_address', store=True, readonly=True)
    from_street = fields.Char(string='Street (Pickup)', compute='_compute_from_partner_address', store=True, readonly=True)
    from_street2 = fields.Char(string='Street 2 (Pickup)', compute='_compute_from_partner_address', store=True, readonly=True)
    from_address = fields.Char(string='Address (Pickup)', compute='_compute_from_address', store=True)
    from_town = fields.Char(string='Collection Town', compute='_compute_from_partner_address', store=True, readonly=True)
    from_county = fields.Many2one('res.country.state', string='County (Pickup)', compute='_compute_from_partner_address', store=True, readonly=True)
    from_country = fields.Many2one('res.country', string='Country (Pickup)', compute='_compute_from_partner_address', store=True, readonly=True)
    from_tel = fields.Char(related='from_location.phone', string='Collection Phone', readonly=True)
    from_contact = fields.Char(string='Contact (Pickup)')
    from_email = fields.Char(related='from_location.email', string='Collection Email', readonly=True)
    from_instructions = fields.Text(string='Instructions (Pickup)')

    to_location = fields.Many2one('res.partner', string='Company (Drop Off)')
    to_date = fields.Date(string='Date (Drop Off)')
    to_postcode = fields.Char(string='Post Code (Drop Off)', compute='_compute_to_partner_address', store=True, readonly=True)
    to_street = fields.Char(string='Street (Drop Off)', compute='_compute_to_partner_address', store=True, readonly=True)
    to_street2 = fields.Char(string='Street 2 (Drop Off)', compute='_compute_to_partner_address', store=True, readonly=True)
    to_address = fields.Char(string='Address (Drop Off)', compute='_compute_to_address', store=True)
    to_town = fields.Char(string='Delivery Town', compute='_compute_to_partner_address', store=True, readonly=True)
    to_county = fields.Many2one('res.country.state', string='County (Drop Off)', compute='_compute_to_partner_address', store=True, readonly=True)
    to_country = fields.Many2one('res.country', string='Country (Drop Off)', compute='_compute_to_partner_address', store=True, readonly=True)
    to_tel = fields.Char(related='to_location.phone', string='Delivery Phone', readonly=True)
    to_contact = fields.Char(string='Contact (Drop Off)')
    to_email = fields.Char(related='to_location.email', string='Delivery Email', readonly=True)
    to_instructions = fields.Text(string='Instructions (Drop Off)')
    from_town_postcode = fields.Char(
        string='From',
        compute='_compute_town_postcode',
    )
    to_town_postcode = fields.Char(
        string='To',
        compute='_compute_town_postcode',
    )
    # service_id = fields.Many2one('sale.transport.service', string='Service')
    carrier_service_option_ids = fields.One2many('sale.carrier.service.option', 'transport_leg_id', string='Carrier Option')
    surcharge_line_ids = fields.One2many('sale.transport.leg.surcharge.line', 'transport_leg_id', string='Surcharges')
    carrier_service_id = fields.Many2one('sale.carrier.service.option', string='Carrier Service')
    carrier_id = fields.Many2one(related='carrier_service_id.carrier_id', string='Carrier')
    carrier_code = fields.Char(related='carrier_service_id.carrier_code', string='Carrier Code')
    service_id = fields.Many2one(related='carrier_service_id.service_id', string='Service')
    order_type = fields.Selection(related='order_id.order_type', string='Order Type')
    tracking_code = fields.Char(string='Tracking Code')
    carrier_tracking_ref = fields.Char(string='Carrier Tracking Reference', compute='_compute_carrier_tracking_ref')
    rate_postcode_source = fields.Selection(
        [
            ('to_location', 'To Location'),
            ('from_location', 'From Location'),
        ],
        string='Rate Postcode Source',
        default='to_location',
        required=True,
    )
    rate_carrier_id = fields.Many2one(
        'delivery.carrier',
        string='Carrier Filter',
        help='Optional delivery method/carrier filter to send as carrier_code.',
    )
    rate_service_code = fields.Char(
        string='Service Code Filter',
        help='Optional service_code to send to the carrier rate API.',
    )
    rate_request_json = fields.Text(string='Last Rate Request', readonly=True, copy=False)
    rate_response_json = fields.Text(string='Last Rate Response', readonly=True, copy=False)
    rate_queried_at = fields.Datetime(string='Rates Queried At', readonly=True, copy=False)
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id.id)
    base_buy_rate = fields.Monetary(string='Base Buy')
    base_sell_rate = fields.Monetary(string='Base Sell')
    buy_rate = fields.Monetary(string='Buy')
    fs_buy_rate = fields.Monetary(string='Surcharges Buy')
    sell_rate = fields.Monetary(string='Sell')
    fs_sell_rate = fields.Monetary(string='Surcharges Sell')
    margin = fields.Float(string='Margin %', compute='_compute_margin', store=True)
    fs_margin = fields.Float(string='Surcharges Margin %', compute='_compute_margin', store=True)
    state = fields.Selection([
        ('scheduled', 'Scheduled'),
        ('in_transit', 'In Transit'),
        ('completed', 'Completed')
    ], string='Status', default='scheduled')
    tag_color = fields.Integer(string='Tag Color', compute='_compute_tag_color')
    date_completion = fields.Datetime(string='Completion Time')
    contact = fields.Char(string='Contact')
    reference = fields.Char(string='Reference')
    is_internal = fields.Boolean(string='Is Internal')
    fleet_id = fields.Many2one('fleet.vehicle', string='Vehicle')
    driver_id = fields.Many2one('hr.employee', string='Driver')

    @api.model
    def _get_goods_delivery_default_locations(self, picking):
        sale = picking.sale_id
        if not sale or sale.order_type not in ('goods_in', 'goods_out'):
            return {}

        warehouse_address = sale._get_warehouse_delivery_address(sale.warehouse_id)
        if sale.order_type == 'goods_in':
            return {
                'from_location': sale.collection_address_id.id if sale.collection_address_id else False,
                'to_location': warehouse_address.id if warehouse_address else False,
            }

        return {
            'from_location': warehouse_address.id if warehouse_address else False,
            'to_location': sale.partner_shipping_id.id if sale.partner_shipping_id else False,
        }

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        picking_id = self.env.context.get('default_picking_id')
        if picking_id:
            picking = self.env['stock.picking'].browse(picking_id)
            defaults = self._get_goods_delivery_default_locations(picking)
            for field_name, value in defaults.items():
                if field_name in fields_list and not vals.get(field_name) and value:
                    vals[field_name] = value
        return vals

    def _get_target_sale_order(self, vals=None):
        self.ensure_one()
        vals = vals or {}
        order_line = self.order_line_id
        picking = self.picking_id
        if vals.get('order_line_id'):
            order_line = self.env['sale.order.line'].browse(vals['order_line_id'])
        if vals.get('picking_id'):
            picking = self.env['stock.picking'].browse(vals['picking_id'])
        return order_line.order_id or picking.sale_id

    @api.model
    def _check_no_transport_needed_on_vals(self, vals_list):
        for vals in vals_list:
            sale = self.env['sale.order.line'].browse(vals['order_line_id']).order_id if vals.get('order_line_id') else False
            if not sale and vals.get('picking_id'):
                sale = self.env['stock.picking'].browse(vals['picking_id']).sale_id
            if sale and sale.no_transport_needed:
                raise ValidationError(_("No transport legs can be added because No Transport Needed is enabled on the sale order."))

    def _check_no_transport_needed_on_records(self, vals=None):
        for record in self:
            sale = record._get_target_sale_order(vals=vals)
            if sale and sale.no_transport_needed:
                raise ValidationError(_("No transport legs can be added because No Transport Needed is enabled on the sale order."))

    def _get_or_create_goods_delivery_sale_line(self):
        self.ensure_one()
        sale = self.picking_id.sale_id
        if not sale or sale.order_type not in ('goods_in', 'goods_out'):
            return self.env['sale.order.line']

        existing_line = sale.order_line.filtered(
            lambda line: (
                not line.display_type
                and (
                    line.goods_delivery_transport_charge_line
                    or line.transport_leg_ids.filtered('picking_id')
                )
            )
        )[:1]
        if existing_line:
            if not existing_line.goods_delivery_transport_charge_line:
                existing_line.goods_delivery_transport_charge_line = True
            return existing_line

        product = self.env.ref('sale_goods_order.prod_transport_delivery_leg', raise_if_not_found=False)
        line_vals = {
            'order_id': sale.id,
            'name': product.get_product_multiline_description_sale() if product else _('Transport Charges'),
            'product_uom_qty': 1.0,
            'price_unit': 0.0,
            'goods_delivery_transport_charge_line': True,
            'invoice_service_type': 'transport',
        }
        if product:
            line_vals.update({
                'product_id': product.id,
                'product_uom': product.uom_id.id,
                'name': product.get_product_multiline_description_sale() or product.display_name,
            })
            self.env['sale.order.line']._add_product_taxes_to_vals(line_vals)
        sequence = sale._section_end_sequence(TRANSPORT_SECTION_NAMES)
        if sequence is not None:
            line_vals['sequence'] = sequence
        return self.env['sale.order.line'].create(line_vals)

    def _assign_goods_delivery_order_lines(self):
        for record in self:
            if not record.picking_id or not record.picking_id.sale_id:
                continue
            sale = record.picking_id.sale_id
            if sale.order_type not in ('goods_in', 'goods_out'):
                continue
            line = record._get_or_create_goods_delivery_sale_line()
            if line and not line.goods_delivery_transport_charge_line:
                line.goods_delivery_transport_charge_line = True
            if line and record.order_line_id != line:
                record.order_line_id = line.id

    @api.depends('order_line_id.order_id', 'picking_id.sale_id')
    def _compute_order_id(self):
        for record in self:
            record.order_id = record.order_line_id.order_id or record.picking_id.sale_id

    @api.depends('sell_rate', 'buy_rate', 'fs_sell_rate', 'fs_buy_rate')
    def _compute_margin(self):
        for record in self:
            if record.sell_rate:
                record.margin = ((record.sell_rate - record.buy_rate) / record.sell_rate) * 100
            else:
                record.margin = 0.0
            if record.fs_sell_rate:
                record.fs_margin = ((record.fs_sell_rate - record.fs_buy_rate) / record.fs_sell_rate) * 100
            else:
                record.fs_margin = 0.0

    @api.onchange('surcharge_line_ids', 'surcharge_line_ids.buy_rate', 'surcharge_line_ids.sell_rate')
    def _onchange_surcharge_line_ids_update_totals(self):
        for record in self:
            record._set_surcharge_totals_from_lines()

    def _get_surcharge_totals_from_lines(self):
        self.ensure_one()
        surcharge_lines = self.surcharge_line_ids.filtered(
            lambda line: (line.name or line.surcharge_product_id.name or '').strip().lower() != 'base'
        )
        return {
            'fs_buy_rate': sum(surcharge_lines.mapped('buy_rate') or [0.0]),
            'fs_sell_rate': sum(surcharge_lines.mapped('sell_rate') or [0.0]),
        }

    def _set_surcharge_totals_from_lines(self):
        for record in self:
            totals = record._get_surcharge_totals_from_lines()
            record.fs_buy_rate = totals['fs_buy_rate']
            record.fs_sell_rate = totals['fs_sell_rate']

    def _write_surcharge_totals_from_lines(self):
        for record in self:
            record.write(record._get_surcharge_totals_from_lines())

    @api.depends('tracking_code')
    def _compute_carrier_tracking_ref(self):
        for record in self:
            record.carrier_tracking_ref = record.tracking_code

    def action_open_tracking_url(self):
        self.ensure_one()
        if not self.tracking_code:
            raise UserError(_('Please enter a tracking code first.'))
        url = False
        # Carrier adapters (transport_booking_core) implement get_tracking_url
        # on their own booking-adapter class, not on delivery.carrier - try
        # that route first since it's carrier-specific and adapter-aware.
        if hasattr(self, '_leg_get_tracking_url'):
            try:
                url = self._leg_get_tracking_url()
            except Exception:
                _logger.exception('Could not build adapter tracking URL for transport leg %s', self.id)
        if not url and self.carrier_id:
            try:
                url = self.carrier_id.get_tracking_link(self)
            except Exception:
                _logger.exception('Could not build carrier tracking URL for transport leg %s', self.id)
        if url and self.tracking_code in url:
            url = url.replace(self.tracking_code, quote_plus(self.tracking_code))
        if not url and self.carrier_id.tracking_url:
            url = self.carrier_id.tracking_url.replace('<shipmenttrackingnumber>', quote_plus(self.tracking_code))
        if not url:
            url = 'https://www.google.com/search?q=%s' % quote_plus('%s tracking %s' % (
                self.carrier_code or self.carrier_id.name or '',
                self.tracking_code,
            ))
        return {
            'type': 'ir.actions.act_url',
            'url': url,
            'target': 'new',
        }

    @api.depends('state')
    def _compute_tag_color(self):
        color_by_state = {
            'scheduled': 0,
            'draft': 0,
            'in_transit': 2,
            'completed': 10,
            'done': 10,
        }
        for record in self:
            record.tag_color = color_by_state.get(record.state, 0)

    @api.depends('from_town', 'from_postcode', 'to_town', 'to_postcode')
    def _compute_town_postcode(self):
        for record in self:
            record.from_town_postcode = ', '.join(p for p in (record.from_town, record.from_postcode) if p)
            record.to_town_postcode = ', '.join(p for p in (record.to_town, record.to_postcode) if p)

    @api.depends(
        'from_location.street', 'from_location.street2', 'from_location.city',
        'from_location.state_id', 'from_location.zip', 'from_location.country_id',
        'from_location.commercial_partner_id.street', 'from_location.commercial_partner_id.street2',
        'from_location.commercial_partner_id.city', 'from_location.commercial_partner_id.state_id',
        'from_location.commercial_partner_id.zip', 'from_location.commercial_partner_id.country_id',
    )
    def _compute_from_partner_address(self):
        for record in self:
            partner = record.from_location
            source = partner.commercial_partner_id if partner and not partner.street else partner
            record.from_street = source.street
            record.from_street2 = source.street2
            record.from_town = source.city
            record.from_county = source.state_id
            record.from_postcode = source.zip
            record.from_country = source.country_id

    @api.depends(
        'to_location.street', 'to_location.street2', 'to_location.city',
        'to_location.state_id', 'to_location.zip', 'to_location.country_id',
        'to_location.commercial_partner_id.street', 'to_location.commercial_partner_id.street2',
        'to_location.commercial_partner_id.city', 'to_location.commercial_partner_id.state_id',
        'to_location.commercial_partner_id.zip', 'to_location.commercial_partner_id.country_id',
    )
    def _compute_to_partner_address(self):
        for record in self:
            partner = record.to_location
            source = partner.commercial_partner_id if partner and not partner.street else partner
            record.to_street = source.street
            record.to_street2 = source.street2
            record.to_town = source.city
            record.to_county = source.state_id
            record.to_postcode = source.zip
            record.to_country = source.country_id

    @api.depends('from_street', 'from_street2')
    def _compute_from_address(self):
        for record in self:
            record.from_address = ', '.join(p for p in (record.from_street, record.from_street2) if p)

    @api.depends('to_street', 'to_street2')
    def _compute_to_address(self):
        for record in self:
            record.to_address = ', '.join(p for p in (record.to_street, record.to_street2) if p)

    @api.depends('from_location.zip', 'to_location.zip')
    def _compute_display_name(self):
        for record in self:
            source = record.from_location.zip or '-'
            destination = record.to_location.zip or '-'
            record.display_name = '%s -> %s' % (source, destination)

    @api.onchange('fleet_id', 'driver_id')
    def _onchange_fleet_driver_set_internal(self):
        if self.fleet_id or self.driver_id:
            self.is_internal = True

    @api.model
    def _force_internal_on_vals(self, vals):
        """A leg with a vehicle or driver assigned is, by definition, an
        internal (SAE own-fleet) job - Is Internal drives real behaviour
        elsewhere (transport_booking_core skips the carrier API/adapter
        entirely for internal legs), so this can't be left to the user to
        remember to tick. Force it rather than validate-and-reject: it's
        the same outcome with one less step, and fixes the mistake instead
        of just blocking it."""
        if vals.get('fleet_id') or vals.get('driver_id'):
            vals['is_internal'] = True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('picking_id'):
                picking = self.env['stock.picking'].browse(vals['picking_id'])
                defaults = self._get_goods_delivery_default_locations(picking)
                if defaults.get('from_location') and not vals.get('from_location'):
                    vals['from_location'] = defaults['from_location']
                if defaults.get('to_location') and not vals.get('to_location'):
                    vals['to_location'] = defaults['to_location']
            self._force_internal_on_vals(vals)
        self._check_no_transport_needed_on_vals(vals_list)
        records = super().create(vals_list)
        records.filtered('surcharge_line_ids')._write_surcharge_totals_from_lines()
        records._assign_goods_delivery_order_lines()
        lines = records.mapped('order_line_id')
        if lines:
            lines._recompute_transport_cost_sell_from_legs()
        records.mapped('order_id')._refresh_transport_line_taxes()
        records.mapped('order_id')._sync_leg_instructions()
        return records

    def write(self, vals):
        self._force_internal_on_vals(vals)
        self._check_no_transport_needed_on_records(vals=vals)
        lines_before = self.mapped('order_line_id')
        orders_before = self.mapped('order_id')
        old_destinations = {}
        if 'to_location' in vals and not self.env.context.get('skip_leg_chaining'):
            old_destinations = {
                leg.id: (leg.to_location, leg.to_contact) for leg in self
            }
        res = super().write(vals)
        if old_destinations:
            self._chain_next_leg_start(old_destinations)
        self._assign_goods_delivery_order_lines()
        lines_after = self.mapped('order_line_id')

        # If sale_line_id changed, recompute both old and new lines
        (lines_before | lines_after)._recompute_transport_cost_sell_from_legs()
        affected_orders = orders_before | self.mapped('order_id')
        affected_orders._sync_transport_surcharge_sale_lines()
        if {'state', 'order_line_id', 'picking_id'} & set(vals):
            affected_orders._mark_transport_leg_lines_delivered()
        if {'from_location', 'to_location', 'order_line_id', 'picking_id'} & set(vals):
            affected_orders._refresh_transport_line_taxes()
        if {'sequence', 'order_line_id', 'picking_id'} & set(vals):
            # Which leg is first / last may have changed.
            affected_orders.exists()._sync_leg_instructions()
        return res

    def _get_next_leg(self):
        """The leg after this one on the same order, in route order."""
        self.ensure_one()
        if not self.order_id:
            return self.browse()
        legs = self.order_id.transport_all_leg_ids.sorted(
            key=lambda leg: (leg.sequence, leg.id))
        position = list(legs).index(self) if self in legs else -1
        if position < 0 or position + 1 >= len(legs):
            return self.browse()
        return legs[position + 1]

    def _leg_chaining_block_reason(self):
        """Why this leg's start must not be moved automatically, or ''.

        Only legs nobody has committed to yet are moved: once a carrier
        service is selected, the leg is an own-fleet job, or it has been
        booked or has moved on, the collection address is part of an
        arrangement made outside Odoo and must be changed by hand.
        """
        self.ensure_one()
        if self.state != 'scheduled':
            return _('it is no longer scheduled')
        if self.carrier_service_id:
            return _('a carrier service is already selected')
        if self.is_internal:
            return _('it is an internal (SAE fleet) job')
        if self._fields.get('booking_state') and self.booking_state in ('pending', 'booked'):
            return _('it is booked with a carrier')
        if self.tracking_code:
            return _('it already has a tracking code')
        return ''

    def _chain_next_leg_start(self, old_destinations):
        """Make the next leg start where this leg now ends.

        Only follows when the next leg started at this leg's old destination
        (or had no start yet): a next leg that already starts somewhere else
        was set up that way on purpose and is left alone. Rate options the
        next leg was quoted for its old start are dropped, as they no longer
        match its route; VAT is refreshed by the write itself.
        """
        for leg in self:
            old_to, old_contact = old_destinations.get(leg.id, (False, False))
            new_to = leg.to_location
            if not new_to or new_to == old_to:
                continue
            next_leg = leg._get_next_leg()
            if not next_leg or next_leg.from_location == new_to:
                continue
            if next_leg.from_location and next_leg.from_location != old_to:
                continue
            reason = next_leg._leg_chaining_block_reason()
            if reason:
                leg.order_id.message_post(body=_(
                    'The destination of %(leg)s changed to %(new)s, but the '
                    'start of the next leg %(next)s was not updated because '
                    '%(reason)s. Update it by hand if needed.'
                ) % {
                    'leg': leg.display_name,
                    'new': new_to.display_name,
                    'next': next_leg.display_name,
                    'reason': reason,
                })
                continue
            next_vals = {'from_location': new_to.id}
            if not next_leg.from_contact or next_leg.from_contact == old_contact:
                next_vals['from_contact'] = leg.to_contact
            next_leg.carrier_service_option_ids.unlink()
            next_leg.write(next_vals)
            leg.order_id.message_post(body=_(
                'The start of %(next)s now follows the new destination of '
                '%(leg)s.'
            ) % {'next': next_leg.display_name, 'leg': leg.display_name})

    def unlink(self):
        lines = self.mapped('order_line_id')
        orders = self.mapped('order_id')
        res = super().unlink()
        if lines:
            lines._recompute_transport_cost_sell_from_legs()
        orders._sync_transport_surcharge_sale_lines()
        orders.exists()._refresh_transport_line_taxes()
        orders.exists()._sync_leg_instructions()
        return res
    def action_in_transit(self):
        self._check_order_confirmed_for_state_change(_('In Transit'))
        self._check_picking_validated_for_state_change(_('In Transit'))
        self.write({'state': 'in_transit'})

    def action_open_form_view(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Transport Leg'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(self.env.ref('sale_goods_order.sale_transport_leg_form_view').id, 'form')],
            'target': 'current',
        }

    def action_completed(self):
        self._check_order_confirmed_for_state_change(_('Completed'))
        self._check_picking_validated_for_state_change(_('Completed'))
        self.write({'state': 'completed'})

    def _check_order_confirmed_for_state_change(self, target_label):
        """Refuse to move a leg's physical state forward while its sale
        order is not confirmed - applies to every order type, including
        Transport Orders which have no picking to gate on.
        """
        unconfirmed = self.filtered(
            lambda leg: leg.order_id and leg.order_id.state != 'sale')
        if unconfirmed:
            raise UserError(_(
                'Confirm the sale order before marking %(names)s as '
                '%(label)s.'
            ) % {
                'names': ', '.join(unconfirmed.mapped('display_name')),
                'label': target_label,
            })

    def _check_picking_validated_for_state_change(self, target_label):
        """Refuse to move a leg's physical state forward while its delivery
        is still unvalidated - moving freight in Odoo before the stock move
        backing it has been confirmed risks a stock/booking mismatch (see
        the picking-validated guard on action_leg_send_to_shipper in
        transport_booking_core). Only applies to Goods Out legs - Goods In
        pickings move stock the other way and Transport Order legs have no
        picking at all.
        """
        unvalidated = self.filtered(
            lambda leg: leg.picking_id and leg.order_type == 'goods_out'
            and leg.picking_id.state != 'done')
        if unvalidated:
            raise UserError(_(
                'Validate the delivery before marking %(names)s as '
                '%(label)s.'
            ) % {
                'names': ', '.join(unvalidated.mapped('display_name')),
                'label': target_label,
            })

    def _bulk_mark_status(self, target_state, action_label):
        """Bulk status change from the Transport Legs list (Action menu).

        Restricted to internal (SAE own-fleet) legs: external-carrier legs
        already have their progress tracked through booking_state/tracking
        code, so flipping their physical state by hand here would just mask
        a missing carrier update instead of fixing it. Non-internal legs in
        the selection are silently skipped and reported back via notification
        rather than raising, so a mixed selection still updates the legs it
        can.
        """
        internal_legs = self.filtered('is_internal')
        not_internal = self - internal_legs
        unconfirmed = internal_legs.filtered(
            lambda leg: leg.order_id and leg.order_id.state != 'sale')
        internal_legs -= unconfirmed
        unvalidated = internal_legs.filtered(
            lambda leg: leg.picking_id and leg.order_type == 'goods_out'
            and leg.picking_id.state != 'done')
        internal_legs -= unvalidated
        if target_state == 'in_transit':
            internal_legs.action_in_transit()
        else:
            internal_legs.action_completed()
        messages = []
        if not_internal:
            messages.append(_(
                '%(count)s leg(s) were not marked as %(label)s because they '
                'are not internal (SAE) jobs: %(names)s'
            ) % {
                'count': len(not_internal),
                'label': action_label,
                'names': ', '.join(not_internal.mapped('display_name')),
            })
        if unconfirmed:
            messages.append(_(
                '%(count)s leg(s) were not marked as %(label)s because '
                'their sale order is not confirmed: %(names)s'
            ) % {
                'count': len(unconfirmed),
                'label': action_label,
                'names': ', '.join(unconfirmed.mapped('display_name')),
            })
        if unvalidated:
            messages.append(_(
                '%(count)s leg(s) were not marked as %(label)s because '
                'their delivery has not been validated: %(names)s'
            ) % {
                'count': len(unvalidated),
                'label': action_label,
                'names': ', '.join(unvalidated.mapped('display_name')),
            })
        if messages:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'warning',
                    'title': _('Some legs were skipped'),
                    'message': '\n'.join(messages),
                    'sticky': False,
                },
            }
        return False

    def action_bulk_mark_in_transit(self):
        return self._bulk_mark_status('in_transit', _('In Transit'))

    def action_bulk_mark_completed(self):
        return self._bulk_mark_status('completed', _('Completed'))

    def _validate_merge_candidates(self):
        """Validate two legs and return them in route order."""
        legs = self.exists()
        if len(legs) != 2:
            raise UserError(_('Select exactly two transport legs to merge.'))

        if any(not leg.order_id for leg in legs) or len(legs.mapped('order_id')) != 1:
            raise UserError(_('The selected transport legs must belong to the same sale order.'))

        unsafe_states = legs.filtered(lambda leg: leg.state != 'scheduled')
        if unsafe_states:
            raise UserError(_(
                'Only scheduled transport legs can be merged. Revert these legs first: %(legs)s'
            ) % {'legs': ', '.join(unsafe_states.mapped('display_name'))})

        if 'booking_state' in self._fields:
            booked_legs = legs.filtered(
                lambda leg: leg.booking_state in ('pending', 'booked')
            )
            if booked_legs:
                raise UserError(_(
                    'Pending or booked transport legs cannot be merged: %(legs)s'
                ) % {'legs': ', '.join(booked_legs.mapped('display_name'))})

        referenced_legs = legs.filtered(
            lambda leg: leg.tracking_code
            or ('booking_ref' in self._fields and leg.booking_ref)
        )
        if referenced_legs:
            raise UserError(_(
                'Transport legs with a tracking or booking reference cannot be merged: %(legs)s'
            ) % {'legs': ', '.join(referenced_legs.mapped('display_name'))})

        attached_leg_ids = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name),
            ('res_id', 'in', legs.ids),
        ]).mapped('res_id')
        attached_legs = legs.filtered(lambda leg: leg.id in attached_leg_ids)
        if attached_legs:
            raise UserError(_(
                'Transport legs with attachments (including shipping labels) cannot be merged: %(legs)s'
            ) % {'legs': ', '.join(attached_legs.mapped('display_name'))})

        leg_a, leg_b = legs
        a_then_b = leg_a.to_location and leg_a.to_location == leg_b.from_location
        b_then_a = leg_b.to_location and leg_b.to_location == leg_a.from_location
        if not a_then_b and not b_then_a:
            raise UserError(_(
                'The selected legs are not consecutive. The destination of one leg must be the pickup location of the other.'
            ))
        if a_then_b and b_then_a:
            ordered = legs.sorted(key=lambda leg: (leg.sequence, leg.id))
            return ordered[0], ordered[1]
        return (leg_a, leg_b) if a_then_b else (leg_b, leg_a)

    def action_open_merge_wizard(self):
        first_leg, second_leg = self._validate_merge_candidates()
        wizard = self.env['sale.transport.leg.merge.wizard'].create({
            'leg_1_id': first_leg.id,
            'leg_2_id': second_leg.id,
            'eligible_leg_ids': [(6, 0, self.ids)],
            'retained_leg_id': first_leg.id,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Merge Transport Legs'),
            'res_model': 'sale.transport.leg.merge.wizard',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def merge_transport_legs(self, retained_leg):
        """Merge this pair into ``retained_leg`` and remove the other one."""
        first_leg, second_leg = self._validate_merge_candidates()
        if len(retained_leg) != 1 or retained_leg not in self:
            raise UserError(_('The retained leg must be one of the two selected legs.'))

        removed_leg = self - retained_leg
        removed_name = removed_leg.display_name
        if retained_leg == first_leg:
            merge_values = {
                'to_location': second_leg.to_location.id,
                'to_date': second_leg.to_date,
                'to_contact': second_leg.to_contact,
                'to_instructions': second_leg.to_instructions,
            }
        else:
            merge_values = {
                'sequence': first_leg.sequence,
                'from_location': first_leg.from_location.id,
                'from_date': first_leg.from_date,
                'from_contact': first_leg.from_contact,
                'from_instructions': first_leg.from_instructions,
            }

        # The merged route keeps its own ends; nothing downstream moves.
        retained_leg.with_context(skip_leg_chaining=True).write(merge_values)
        removed_leg.unlink()
        retained_leg.message_post(body=_(
            'Merged transport leg %(removed_leg)s into this leg. The resulting route is %(route)s.'
        ) % {
            'removed_leg': removed_name,
            'route': retained_leg.display_name,
        })
        return retained_leg

    def action_back(self):
        if self.state == 'completed':
            self.write({'state': 'in_transit'})
        elif self.state == 'in_transit':
            self.write({'state': 'scheduled'})

    def _is_carrier_rate_locked(self):
        """Whether the carrier figures on this leg must not be cleared.

        Once a leg is completed, or the sale order line it feeds has been
        invoiced, the rates copied onto it are the figures that were acted on
        commercially. Wiping them would silently change what was charged, so
        the reset is refused for those legs instead.

        A leg that has been booked with a carrier is locked for a different
        reason. transport_booking_core resolves the booking adapter through
        carrier_code, which is related to carrier_service_id: drop the option
        and the adapter no longer resolves, so cancelling the booking would
        quietly skip the carrier's own cancel call and leave a live shipment
        at DPD/APC with nothing in Odoo pointing at it. booking_state is
        checked softly because that module is not a dependency of this one.
        """
        self.ensure_one()
        if self.state == 'completed':
            return True
        if self._fields.get('booking_state') and self.booking_state in ('pending', 'booked'):
            return True
        return bool(self.order_line_id and self.order_line_id.qty_invoiced)

    def _clear_selected_carrier_rates(self):
        """Take the selected carrier's figures back off the leg.

        _select_option() copies the rates down onto the leg, and nothing put
        them back before this: deselecting an option or refetching rates left
        the old prices behind with no carrier attached to explain them.
        """
        for leg in self:
            if leg._is_carrier_rate_locked():
                continue
            leg.surcharge_line_ids.unlink()
            leg.write({
                'carrier_service_id': False,
                'base_buy_rate': 0.0,
                'base_sell_rate': 0.0,
                'buy_rate': 0.0,
                'sell_rate': 0.0,
            })

    def action_fetch_service_carrier_options(self):
        for leg in self:
            leg._fetch_service_carrier_options()
        return True

    def _get_rate_locations(self):
        """Return the (collection, delivery) partners for this leg.

        The pickup end is always the collection and the drop-off end always the
        delivery, whatever the order type: goods_in collects from the customer
        into the warehouse, goods_out runs the other way, and transport legs
        carry both explicitly. Each end falls back to the address held on the
        sale order when the leg itself has none.
        """
        self.ensure_one()
        collection = self.from_location or self.order_id.transport_from_id
        delivery = self.to_location or self.order_id.transport_to_id
        return collection, delivery

    def _get_rate_package_totals(self):
        self.ensure_one()
        package_lines = self.picking_id.package_ids or self.order_line_id.package_ids
        if package_lines:
            # Only pallet package types count towards the pallet quantity; a
            # Carton or an Item must not be rated as a pallet. Per SAE, every
            # pallet counts as one full pallet regardless of size, so a Half or
            # Qtr Pallet is charged as a full one. Weight is still totalled
            # across every package, as that is the chargeable weight.
            pallet_lines = package_lines.filtered(lambda line: line.package_type_id.is_pallet)
            return {
                'weight_kg': sum(package_lines.mapped('weight') or [0.0]),
                'pallet_qty': max(int(sum(pallet_lines.mapped('quantity') or [0])), 0),
                # Derived from the presence of pallet lines rather than from
                # pallet_qty, because a pallet line whose quantity was left at
                # 0 is still a pallet consignment.
                'is_pallet': bool(pallet_lines),
            }

        # No package details captured. Transport product lines describe goods, not
        # packaging, so their qty is never a pallet count; fall back to the pallet
        # count entered on the delivery.
        pallet_qty = max(int(self.picking_id.pallet_qty or 0), 0)
        transport_product_lines = self.order_id.product_line_ids
        return {
            'weight_kg': sum(transport_product_lines.mapped('weight') or [0.0]),
            'pallet_qty': pallet_qty,
            'is_pallet': bool(pallet_qty),
        }

    def _get_carrier_rate_api_url(self):
        return (
            self.env['ir.config_parameter']
            .sudo()
            .get_param('sale_gto.carrier_rate_api_url')
            or 'https://automate.eartisan.co.uk/webhook/get-rates'
        )

    def _get_carrier_code(self):
        self.ensure_one()
        carrier = self.rate_carrier_id
        if not carrier:
            return False
        code = getattr(carrier, 'sae_carrier_code', False)
        return code or (carrier.name or '').strip().upper().replace(' ', '_')

    def _prepare_rate_payload(self):
        self.ensure_one()
        if not self.picking_id and not self.order_id:
            raise UserError(_('Please link the transport leg to a sale order or delivery before fetching rates.'))

        # The pricing engine rates on the collection-to-delivery pair, so both
        # ends are required. Each is reported separately so the user knows which
        # address to go and fix.
        collection, delivery = self._get_rate_locations()
        if not collection:
            raise UserError(_('Please set the Company (Pickup) before fetching rates.'))
        if not collection.zip:
            raise UserError(
                _('Please set a postcode on the collection address %s before fetching rates.')
                % collection.display_name
            )
        if not delivery:
            raise UserError(_('Please set the Company (Drop Off) before fetching rates.'))
        if not delivery.zip:
            raise UserError(
                _('Please set a postcode on the delivery address %s before fetching rates.')
                % delivery.display_name
            )

        totals = self._get_rate_package_totals()
        if totals['weight_kg'] <= 0:
            raise UserError(_(
                'Please add weights before fetching rates. For delivery legs, use Package Details on the delivery. '
                'For transport order legs, use Package Details on the sale order line or weights on Transport Products.'
            ))

        payload = {
            'collection_postcode': collection.zip,
            'collection_country_code': collection.country_id.code or 'GB',
            'delivery_postcode': delivery.zip,
            'delivery_country_code': delivery.country_id.code or 'GB',
            'weight_kg': totals['weight_kg'],
            'pallet_qty': totals['pallet_qty'],
            # The rate API treats a consignment as palletised when
            # is_pallet is true OR pallet_qty > 0.
            'is_pallet': totals['is_pallet'],
            'order_reference': (
                self.picking_id.name
                or self.picking_id.origin
                or self.order_id.client_order_ref
                or self.order_id.name
                or ''
            ),
        }
        carrier_code = self._get_carrier_code()
        if carrier_code:
            payload['carrier_code'] = carrier_code
        if self.rate_service_code:
            payload['service_code'] = self.rate_service_code
        return payload

    def _fetch_service_carrier_options(self):
        self.ensure_one()
        payload = self._prepare_rate_payload()
        url = self._get_carrier_rate_api_url()
        try:
            response = requests.post(url, json=payload, timeout=15)
            response.raise_for_status()
            result = response.json()
        except Exception as exc:
            _logger.exception('Carrier rate API request failed for transport leg %s', self.id)
            raise UserError(_('Carrier rate query failed: %s') % exc) from exc

        request_json = json.dumps(payload, indent=2, sort_keys=True)
        response_json = json.dumps(result, indent=2, sort_keys=True)
        if not result.get('success'):
            self.write({
                'rate_request_json': request_json,
                'rate_response_json': response_json,
                'rate_queried_at': fields.Datetime.now(),
            })
            raise UserError(_('No rates returned: %s') % (result.get('error') or _('Unknown error')))

        self.carrier_service_option_ids.unlink()
        # Unlinking the options nulls carrier_service_id on its own, but the
        # rates copied onto the leg would otherwise survive the refetch.
        self._clear_selected_carrier_rates()
        carrier_rows = self._filter_rate_response_carriers(result.get('carriers', []), payload)
        option_vals = [
            self._prepare_carrier_option_values(carrier_data)
            for carrier_data in carrier_rows
        ]
        self.write({
            'rate_request_json': request_json,
            'rate_response_json': response_json,
            'rate_queried_at': fields.Datetime.now(),
        })
        if option_vals:
            self.env['sale.carrier.service.option'].create(option_vals)
        else:
            raise UserError(_('The carrier rate API returned no carrier options matching the selected filters.'))
        return True

    def _filter_rate_response_carriers(self, carrier_rows, payload):
        carrier_code = (payload.get('carrier_code') or '').upper()
        service_code = (payload.get('service_code') or '').upper()
        filtered_rows = []
        for row in carrier_rows:
            row_carrier_code = (row.get('carrier') or '').upper()
            row_service_code = (row.get('service_code') or '').upper()
            if carrier_code and row_carrier_code != carrier_code:
                continue
            if service_code and row_service_code != service_code:
                continue
            filtered_rows.append(row)
        return filtered_rows

    def _prepare_carrier_option_values(self, carrier_data):
        self.ensure_one()
        carrier_code = carrier_data.get('carrier') or ''
        service_name = carrier_data.get('service_name') or carrier_data.get('service_code') or _('Standard')
        base_rate = carrier_data.get('base_rate') or {}
        service = self.env['sale.transport.service'].search([('name', '=', service_name)], limit=1)
        if not service:
            service = self.env['sale.transport.service'].create({'name': service_name})

        delivery_carrier = self._find_delivery_carrier(carrier_code)
        return {
            'name': '%s - %s' % (carrier_code or _('Carrier'), service_name),
            'transport_leg_id': self.id,
            'carrier_id': delivery_carrier.id if delivery_carrier else False,
            'carrier_code': carrier_code,
            'service_id': service.id,
            'service_code': carrier_data.get('service_code') or False,
            'service_name': service_name,
            'zone_code': carrier_data.get('zone_code') or False,
            'zone_name': carrier_data.get('zone_name') or False,
            'base_buy_rate': base_rate.get('buy') or 0.0,
            'base_sell_rate': base_rate.get('sell') or 0.0,
            'buy_rate': carrier_data.get('buy_rate') or 0.0,
            'sell_rate': carrier_data.get('sell_rate') or 0.0,
            'margin_amount': carrier_data.get('margin') or 0.0,
            'margin_percent': carrier_data.get('margin_percent') or 0.0,
            'chargeable_weight': carrier_data.get('chargeable_weight') or 0.0,
            'service_hours': carrier_data.get('service_hours') or 0.0,
            'pallet_quantity': carrier_data.get('pallet_quantity') or 0.0,
            'currency_id': self.currency_id.id,
            'raw_response_json': json.dumps(carrier_data, indent=2, sort_keys=True),
            'surcharge_line_ids': [
                (0, 0, surcharge_values)
                for surcharge_values in self._prepare_option_surcharge_values(carrier_data)
            ],
        }

    def _prepare_option_surcharge_values(self, carrier_data):
        surcharge_totals = {}
        for surcharge_data in carrier_data.get('surcharges') or []:
            surcharge_name = (surcharge_data.get('name') or '').strip()
            if not surcharge_name:
                continue
            product = self.env['sale.transport.leg.surcharge.line']._get_or_create_surcharge_product(surcharge_name)
            key = product.id
            if key not in surcharge_totals:
                surcharge_totals[key] = {
                    'name': surcharge_name,
                    'surcharge_product_id': product.id,
                    'buy_rate': 0.0,
                    'sell_rate': 0.0,
                    'currency_id': self.currency_id.id,
                }
            surcharge_totals[key]['buy_rate'] += self._get_surcharge_amount(surcharge_data, 'buy', 'buy_rate')
            surcharge_totals[key]['sell_rate'] += self._get_surcharge_amount(surcharge_data, 'sell', 'sell_rate')
        return list(surcharge_totals.values())

    def _prepare_surcharge_line_values(self, carrier_rows):
        self.ensure_one()
        surcharge_totals = {}
        for carrier_data in carrier_rows:
            for surcharge_data in carrier_data.get('surcharges') or []:
                surcharge_name = (surcharge_data.get('name') or '').strip()
                if not surcharge_name:
                    continue
                product = self.env['sale.transport.leg.surcharge.line']._get_or_create_surcharge_product(surcharge_name)
                key = product.id
                if key not in surcharge_totals:
                    surcharge_totals[key] = {
                        'name': surcharge_name,
                        'surcharge_product_id': product.id,
                        'buy_rate': 0.0,
                        'sell_rate': 0.0,
                    }
                surcharge_totals[key]['buy_rate'] += self._get_surcharge_amount(surcharge_data, 'buy', 'buy_rate')
                surcharge_totals[key]['sell_rate'] += self._get_surcharge_amount(surcharge_data, 'sell', 'sell_rate')

        return [
            dict(values, transport_leg_id=self.id, currency_id=self.currency_id.id)
            for values in surcharge_totals.values()
        ]

    def _get_surcharge_amount(self, surcharge_data, *keys):
        for key in keys:
            value = surcharge_data.get(key)
            if value in (None, False, ''):
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                return 0.0
        return 0.0

    def _get_surcharge_carrier_rows(self, carrier_rows, result=None):
        self.ensure_one()
        if not carrier_rows:
            return []
        selected_option = self.carrier_service_id
        if selected_option:
            selected_rows = [
                row for row in carrier_rows
                if (
                    (row.get('carrier') or '') == (selected_option.carrier_code or '')
                    and (row.get('service_code') or '') == (selected_option.service_code or '')
                    and (row.get('service_name') or '') == (selected_option.service_name or '')
                )
            ]
            if selected_rows:
                return selected_rows[:1]

        recommended = (result or {}).get('recommended') or {}
        if recommended:
            recommended_rows = [
                row for row in carrier_rows
                if (
                    (not recommended.get('carrier') or row.get('carrier') == recommended.get('carrier'))
                    and (not recommended.get('service_name') or row.get('service_name') == recommended.get('service_name'))
                )
            ]
            if recommended_rows:
                return recommended_rows[:1]
        return carrier_rows[:1]

    def _find_delivery_carrier(self, carrier_code):
        if not carrier_code:
            return self.env['delivery.carrier']
        Carrier = self.env['delivery.carrier']
        carrier = Carrier.search([('sae_carrier_code', '=ilike', carrier_code)], limit=1)
        if carrier:
            return carrier
        return Carrier.search([('name', '=ilike', carrier_code)], limit=1)

    @api.constrains('from_date', 'to_date')
    def check_dates_chronology(self):
        for record in self:
            if record.from_date and record.to_date:
                if record.from_date > record.to_date:
                    raise ValidationError(_('From Date should be less or equal to the To Date'))


class SaleTransportService(models.Model):
    _name = 'sale.transport.service'
    _description = 'Sale Transport Service'

    name = fields.Char(string='Name')


class SaleTransportCarrier(models.Model):
    _name = 'sale.transport.carrier'
    _description = 'Sale Transport Carrier'

    name = fields.Char(string='Name')


class SaleTransportLegSurchargeLine(models.Model):
    _name = 'sale.transport.leg.surcharge.line'
    _description = 'Transport Leg Surcharge'

    name = fields.Char(string='Surcharge Name', required=True)
    transport_leg_id = fields.Many2one('sale.transport.leg', string='Transport Leg', required=True, ondelete='cascade')
    order_id = fields.Many2one(related='transport_leg_id.order_id', store=True, string='Sale Order')
    surcharge_product_id = fields.Many2one('product.product', string='Surcharge Product')
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id.id)
    buy_rate = fields.Monetary(string='Buy')
    sell_rate = fields.Monetary(string='Sell')

    @api.model
    def _get_or_create_surcharge_product(self, surcharge_name):
        product = self.env['product.product'].search([('name', '=ilike', surcharge_name)], limit=1)
        if product:
            return product
        vals = {
            'name': surcharge_name,
            'type': 'service',
            'categ_id': self.env.ref('product.product_category_all').id,
            'is_surcharge_product': True,
            'list_price': 0.0,
            'standard_price': 0.0,
        }
        if 'service_type' in self.env['product.product']._fields:
            vals['service_type'] = 'manual'
        return self.env['product.product'].create(vals)

    @api.onchange('name')
    def _onchange_name_set_surcharge_product(self):
        for line in self:
            if line.name:
                line.surcharge_product_id = line._get_or_create_surcharge_product(line.name)

    @api.onchange('surcharge_product_id')
    def _onchange_surcharge_product_id_set_name(self):
        for line in self:
            if line.surcharge_product_id:
                line.name = line.surcharge_product_id.display_name

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('surcharge_product_id') and not vals.get('name'):
                vals['name'] = self.env['product.product'].browse(vals['surcharge_product_id']).display_name
            if vals.get('name') and not vals.get('surcharge_product_id'):
                vals['surcharge_product_id'] = self._get_or_create_surcharge_product(vals['name']).id
        records = super().create(vals_list)
        records.mapped('transport_leg_id')._write_surcharge_totals_from_lines()
        orders = records.mapped('order_id')
        orders._sync_transport_surcharge_sale_lines()
        orders._mark_transport_leg_lines_delivered()
        records.mapped('transport_leg_id.order_line_id')._recompute_transport_cost_sell_from_legs()
        return records

    def write(self, vals):
        orders_before = self.mapped('order_id')
        lines_before = self.mapped('transport_leg_id.order_line_id')
        legs_before = self.mapped('transport_leg_id')
        if vals.get('surcharge_product_id') and 'name' not in vals:
            vals['name'] = self.env['product.product'].browse(vals['surcharge_product_id']).display_name
        if vals.get('name') and 'surcharge_product_id' not in vals:
            vals['surcharge_product_id'] = self._get_or_create_surcharge_product(vals['name']).id
        res = super().write(vals)
        (legs_before | self.mapped('transport_leg_id'))._write_surcharge_totals_from_lines()
        affected_orders = orders_before | self.mapped('order_id')
        affected_orders._sync_transport_surcharge_sale_lines()
        affected_orders._mark_transport_leg_lines_delivered()
        (lines_before | self.mapped('transport_leg_id.order_line_id'))._recompute_transport_cost_sell_from_legs()
        return res

    def unlink(self):
        orders = self.mapped('order_id')
        lines = self.mapped('transport_leg_id.order_line_id')
        legs = self.mapped('transport_leg_id')
        res = super().unlink()
        legs._write_surcharge_totals_from_lines()
        orders._sync_transport_surcharge_sale_lines()
        orders._mark_transport_leg_lines_delivered()
        lines._recompute_transport_cost_sell_from_legs()
        return res


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    sae_carrier_code = fields.Char(
        string='SAE Carrier Code',
        help='Carrier code sent to the SAE carrier rate API, for example DPD, APC, CROSSFLIGHT, MPXR, or PALLETWORKS.',
    )


class SaleCarrierServiceOption(models.Model):
    _name = 'sale.carrier.service.option'
    _description = 'Carrier Option'

    name = fields.Char(string='Name')
    transport_leg_id = fields.Many2one('sale.transport.leg', string='Transport Leg')
    carrier_id = fields.Many2one('delivery.carrier', string='Carrier')
    carrier_code = fields.Char(string='Carrier Code')
    service_id = fields.Many2one('sale.transport.service', string='Service')
    service_code = fields.Char(string='Service Code')
    service_name = fields.Char(string='Service Name')
    zone_code = fields.Char(string='Zone Code')
    zone_name = fields.Char(string='Zone Name')
    base_buy_rate = fields.Monetary(string='Base Buy')
    base_sell_rate = fields.Monetary(string='Base Sell')
    buy_rate = fields.Monetary(string='Buy')
    sell_rate = fields.Monetary(string='Sell')
    margin_amount = fields.Monetary(string='Margin')
    margin_percent = fields.Float(string='Margin %')
    chargeable_weight = fields.Float(string='Chargeable Weight')
    service_hours = fields.Float(string='Service Hours')
    pallet_quantity = fields.Float(string='Pallet Quantity')
    currency_id = fields.Many2one('res.currency', string='Currency')
    is_selected = fields.Boolean(string='Opt In')
    raw_response_json = fields.Text(string='Raw Response', readonly=True)
    surcharge_line_ids = fields.One2many(
        'sale.carrier.service.option.surcharge.line',
        'carrier_service_option_id',
        string='Surcharges',
    )

    def action_select_option(self):
        for option in self:
            option._select_option()
        return True

    def _select_option(self):
        self.ensure_one()
        leg = self.transport_leg_id
        if not leg:
            return
        other_options = leg.carrier_service_option_ids - self
        if other_options:
            # Skip the deselect handler: this is a switch, not a reset, and the
            # leg is about to be rewritten with this option's figures below.
            other_options.with_context(skip_carrier_option_select=True).write(
                {'is_selected': False}
            )
        if not self.carrier_id and self.carrier_code:
            carrier = leg._find_delivery_carrier(self.carrier_code)
            if carrier:
                self.carrier_id = carrier.id
        self.with_context(skip_carrier_option_select=True).is_selected = True
        leg.write({
            'carrier_service_id': self.id,
            'base_buy_rate': self.base_buy_rate,
            'base_sell_rate': self.base_sell_rate,
            'buy_rate': self.buy_rate,
            'sell_rate': self.sell_rate,
        })
        self._copy_surcharges_to_transport_leg()

    def _copy_surcharges_to_transport_leg(self):
        self.ensure_one()
        leg = self.transport_leg_id
        if not leg:
            return
        leg.surcharge_line_ids.unlink()
        surcharge_vals = [
            {
                'transport_leg_id': leg.id,
                'name': surcharge.name,
                'surcharge_product_id': surcharge.surcharge_product_id.id,
                'currency_id': leg.currency_id.id,
                'buy_rate': surcharge.buy_rate,
                'sell_rate': surcharge.sell_rate,
            }
            for surcharge in self.surcharge_line_ids
        ]
        if not surcharge_vals and self.raw_response_json:
            try:
                carrier_data = json.loads(self.raw_response_json)
            except json.JSONDecodeError:
                carrier_data = {}
            surcharge_vals = leg._prepare_surcharge_line_values([carrier_data])
        if surcharge_vals:
            self.env['sale.transport.leg.surcharge.line'].create(surcharge_vals)

    def write(self, vals):
        res = super().write(vals)
        if self.env.context.get('skip_carrier_option_select'):
            return res
        if vals.get('is_selected'):
            for option in self:
                option.with_context(skip_carrier_option_select=True)._select_option()
        elif 'is_selected' in vals:
            # Deselecting the option that is currently on the leg has to take
            # its figures with it, otherwise the leg keeps a price with no
            # carrier behind it.
            for option in self:
                leg = option.transport_leg_id
                if leg and leg.carrier_service_id == option:
                    leg._clear_selected_carrier_rates()
        return res


class SaleCarrierServiceOptionSurchargeLine(models.Model):
    _name = 'sale.carrier.service.option.surcharge.line'
    _description = 'Carrier Option Surcharge'

    name = fields.Char(string='Surcharge Name', required=True)
    carrier_service_option_id = fields.Many2one(
        'sale.carrier.service.option',
        string='Carrier Option',
        required=True,
        ondelete='cascade',
    )
    surcharge_product_id = fields.Many2one('product.product', string='Surcharge Product')
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id.id)
    buy_rate = fields.Monetary(string='Buy')
    sell_rate = fields.Monetary(string='Sell')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('surcharge_product_id') and not vals.get('name'):
                vals['name'] = self.env['product.product'].browse(vals['surcharge_product_id']).display_name
            if vals.get('name') and not vals.get('surcharge_product_id'):
                vals['surcharge_product_id'] = self.env[
                    'sale.transport.leg.surcharge.line'
                ]._get_or_create_surcharge_product(vals['name']).id
        return super().create(vals_list)
