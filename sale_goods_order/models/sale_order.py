from odoo import Command, api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class PickingDoneSaleLineGrant:
    """In-process marker put in the context by stock.picking._action_done.

    It allows sale.order.line.create to run as superuser for the delivered-move
    lines sale_stock creates while warehouse users validate a picking. A
    JSON-RPC context cannot carry a Python object, so clients cannot forge it.
    """

    __slots__ = ("order_ids",)

    def __init__(self, order_ids):
        self.order_ids = frozenset(order_ids)


ORDER_TYPE = [
        ('standard', 'Standard'),
        ('goods_in', 'Goods In Order'),
        ('goods_out', 'Goods Out Order'),
        ('transport', 'Transport Order'),
        ('sundry', 'Sundry Charges'),
    ]

PICKING_TYPE = [
        ('sku', 'SKU'),
        ('qty', 'QTY'),
        ('labour', 'Labour'),
        ('emg', 'EMG'),
    ]

SERVICE_LEVEL = [
    ('1', 'Before 10:00hrs'),
    ('4', 'Before 12:00hrs'),
    ('10', 'Economy'),
    ('13', 'Nextday'),
    ('16', 'Sameday'),
    ('18', 'Sat - Before 10:00hrs'),
    ('21', 'Sat - Before 12:00hrs'),
    ('17', 'Saturday'),
    ('24', 'Timed'),
]

CUSTOMS_DIRECTION = [('import', 'Import'), ('export', 'Export')]

CUSTOMS_REASON = [
    ('other', 'Other'),
    ('document', 'Document'),
    ('product_analysis', 'Product Analysis - NOT FOR RESALE'),
    ('gift', 'Gift'),
    ('sale_of_goods', 'Sale of goods'),
    ('commercial_sample', 'Commercial Sample - NOT FOR RESALE'),
    ('returned_goods', 'Returned goods - NOT FOR RESALE'),
    ('product_exchange', 'Product Exchange - NOT FOR RESALE'),
    ('commercial_transfer', 'Commercial Transfer - NOT FOR RESALE'),
]

CUSTOMS_TERMS = [('dap', 'DAP'), ('ddp', 'DDP')]

# Order sections that code-added charge lines belong under, matched by the
# section line's name (case-insensitive). The names come from the quotation
# templates, so both spellings of Fulfil(l)ment are accepted.
FULFILLMENT_SECTION_NAMES = ('fulfillment', 'fulfilment')
TRANSPORT_SECTION_NAMES = ('transport',)
# Materials go in their own section when the order has one, else Fulfillment.
MATERIALS_SECTION_NAMES = ('materials', 'material')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    # order_type = fields.Selection(ORDER_TYPE, default=lambda self: self._context.get('order_type', 'standard'), required=True, index=True)
    order_type = fields.Selection(related='sale_order_template_id.order_type')
    picking_type = fields.Selection(related='sale_order_template_id.picking_type')
    materials_picking_count = fields.Integer(
        string="Materials",
        compute="_compute_materials_picking_count",
    )
    commercial_partner_id = fields.Many2one(related='partner_id.commercial_partner_id', store=True)
    cost_centre_id = fields.Many2one('partner.cost.centre', string='Cost Centre')
    collect_note = fields.Text(string='Collection Note')
    deliver_note = fields.Text(string='Delivery Note')

    def _prepare_invoice(self):
        self.ensure_one()
        invoice_vals = super()._prepare_invoice()
        invoice_vals["cost_centre_id"] = self.cost_centre_id.id or False
        if not invoice_vals.get("invoice_payment_term_id"):
            # SAE terms are "Strictly 30 days nett" (invoice footer). Without a term Odoo
            # makes the due date equal to the invoice date, or even earlier.
            term = self.env.ref("account.account_payment_term_30days", raise_if_not_found=False)
            if term:
                invoice_vals["invoice_payment_term_id"] = term.id
        if self.order_type in ("goods_in", "goods_out", "transport", "sundry") and self.cost_centre_id:
            invoice_vals["ref"] = self.cost_centre_id.display_name
        return invoice_vals

    product_line_ids = fields.One2many(
        "transport.product.line",
        "sale_order_id",
        string="Transport Product Lines",
        copy=True,
    )

    transport_from_id = fields.Many2one(
        "res.partner",
        string="From (Pickup Address)",
        domain="[('type', 'in', ('delivery', 'contact', 'other'))]",
        help="Pickup location for transport orders",
    )

    transport_to_id = fields.Many2one(
        "res.partner",
        string="To (Delivery Address)",
        domain="[('type', 'in', ('delivery', 'contact', 'other'))]",
        help="Drop-off location for transport orders",
    )

    collection_address_id = fields.Many2one(
        'res.partner',
        string='Collection Address',
        help='Address from which goods will be collected for Goods In orders.',
    )

    transport_state = fields.Selection(
        [
            ("pending", "Pending"),
            ("scheduled", "Scheduled"),
            ("in_transit", "In Transit"),
            ("delivered", "Delivered"),
            ("cancelled", "Cancelled"),
        ],
        string="Transport State",
        default="pending",
        tracking=True,
    )

    # rep_name = fields.Char(string="Rep Name")
    label_email = fields.Char(string="Collection Label Email")
    order_note = fields.Text(string="Order Notes")
    service_level = fields.Selection(SERVICE_LEVEL, string="Service", copy=True, tracking=True)
    customs_direction = fields.Selection(CUSTOMS_DIRECTION, string="Direction", copy=True)
    customs_reason = fields.Selection(CUSTOMS_REASON, string="Reason", copy=True)
    customs_terms = fields.Selection(CUSTOMS_TERMS, string="Terms", copy=True)
    customs_consignee_eori = fields.Char(
        string="Consignee EORI",
        compute="_compute_customs_consignee_eori",
        store=True,
        readonly=False,
        copy=True,
        help="Defaults to the customer company's EORI number; can be overridden per order.",
    )
    customs_consignee_vat = fields.Char(string="Consignee VAT", copy=True)
    customs_consignee_other_ref = fields.Char(string="Consignee Other Reference", copy=True)
    customs_required = fields.Boolean(
        string="Customs Details Required",
        compute="_compute_customs_required",
        help="True when the delivery enters or leaves the UK.",
    )
    no_transport_needed = fields.Boolean(
        string="No Transport Needed",
        copy=False,
        help="Enable this when no transport legs should be added for this goods order.",
    )
    has_transport_legs = fields.Boolean(
        string="Has Transport Legs",
        compute="_compute_has_transport_legs",
    )
    transport_all_leg_ids = fields.One2many(
        'sale.transport.leg',
        'order_id',
        string='Transport Legs',
        readonly=True,
    )
    transport_leg_tag_ids = fields.Many2many(
        'sale.transport.leg',
        string='Leg Status',
        compute='_compute_transport_leg_tag_ids',
    )
    transport_leg_status = fields.Selection(
        [
            ('to_do', 'To Do'),
            ('missing', 'Missing'),
            ('not_needed', 'Not Needed'),
            ('completed', 'Completed'),
        ],
        string='Transport Status',
        compute='_compute_transport_leg_status',
        store=True,
        index=True,
    )

    first_pickup_date = fields.Date(
        string='Pickup Date',
        compute='_compute_first_pickup_date',
        store=True,
        index=True,
        help="Earliest pickup date across the order's transport legs.",
    )

    @api.depends('transport_all_leg_ids.from_date')
    def _compute_first_pickup_date(self):
        for order in self:
            dates = order.transport_all_leg_ids.mapped('from_date')
            order.first_pickup_date = min((d for d in dates if d), default=False)

    # Display-only job summary on the form header. Not stored: always read
    # live from the legs (or the order's addresses before legs exist).
    summary_collection_postcode = fields.Char(
        string='Collection Postcode',
        compute='_compute_summary_postcodes',
    )
    summary_delivery_postcode = fields.Char(
        string='Delivery Postcode',
        compute='_compute_summary_postcodes',
    )

    @staticmethod
    def _summary_postcode(partner):
        # Same rule as the legs: a contact without its own street uses the
        # company address.
        source = partner.commercial_partner_id if partner and not partner.street else partner
        return source.zip or False

    @api.depends(
        'order_type', 'collection_address_id.zip', 'partner_shipping_id.zip',
        'warehouse_id.partner_id.zip', 'transport_from_id.zip', 'transport_to_id.zip',
        'transport_all_leg_ids.sequence', 'transport_all_leg_ids.from_postcode',
        'transport_all_leg_ids.to_postcode',
    )
    def _compute_summary_postcodes(self):
        for order in self:
            legs = order.transport_all_leg_ids.sorted(lambda leg: (leg.sequence, leg.id))
            if legs:
                order.summary_collection_postcode = legs[0].from_postcode or False
                order.summary_delivery_postcode = legs[-1].to_postcode or False
                continue
            if order.order_type == 'transport':
                start, end = order.transport_from_id, order.transport_to_id
            elif order.order_type == 'goods_in':
                start, end = order.collection_address_id, order.partner_shipping_id
            elif order.order_type == 'goods_out':
                start, end = order.warehouse_id.partner_id, order.partner_shipping_id
            else:
                start = end = self.env['res.partner']
            order.summary_collection_postcode = self._summary_postcode(start)
            order.summary_delivery_postcode = self._summary_postcode(end)

    @api.depends('transport_all_leg_ids')
    def _compute_has_transport_legs(self):
        for order in self:
            order.has_transport_legs = bool(order.transport_all_leg_ids)

    @api.depends(
        'transport_all_leg_ids',
        'transport_all_leg_ids.state',
        'transport_all_leg_ids.from_location.zip',
        'transport_all_leg_ids.to_location.zip',
    )
    def _compute_transport_leg_tag_ids(self):
        for order in self:
            order.transport_leg_tag_ids = order.transport_all_leg_ids

    @api.depends('no_transport_needed', 'transport_all_leg_ids', 'transport_all_leg_ids.state')
    def _compute_transport_leg_status(self):
        for order in self:
            legs = order.transport_all_leg_ids
            if order.no_transport_needed:
                order.transport_leg_status = 'not_needed'
            elif not legs:
                order.transport_leg_status = 'missing'
            elif any(leg.state != 'completed' for leg in legs):
                order.transport_leg_status = 'to_do'
            else:
                order.transport_leg_status = 'completed'

    def _mark_transport_leg_lines_delivered(self):
        for order in self:
            legs = order.transport_all_leg_ids
            if not legs or any(leg.state != 'completed' for leg in legs):
                continue

            lines = (
                legs.mapped('order_line_id')
                | order.order_line.filtered('transport_surcharge_charge_line')
            ).filtered(lambda line: not line.display_type)
            for line in lines:
                if hasattr(line, 'qty_delivered_method') and line.qty_delivered_method != 'manual':
                    line.qty_delivered_method = 'manual'
                if hasattr(line, 'qty_delivered_manual'):
                    line.qty_delivered_manual = line.product_uom_qty
                else:
                    line.qty_delivered = line.product_uom_qty

    def _check_no_transport_needed_allowed(self):
        for order in self:
            if order.no_transport_needed and order.has_transport_legs:
                raise ValidationError(_("You cannot enable No Transport Needed once transport legs are already linked to the sale order."))

    @api.model_create_multi
    def create(self, vals_list):
        self._set_order_type_sequence_names(vals_list)
        self._set_template_order_lines(vals_list)
        orders = super().create(vals_list)
        orders._check_no_transport_needed_allowed()
        return orders

    def _set_template_order_lines(self, vals_list):
        """Fill in the template's lines when an order is created without any.

        The form applies the template lines through an onchange, which API
        callers (n8n, MySAE, scripts) never trigger. Without them the order has
        no Fulfillment/Transport sections, so charge lines added later cannot
        be placed and all sort at the default sequence.
        """
        Template = self.env['sale.order.template']
        Partner = self.env['res.partner']
        for vals in vals_list:
            if vals.get('order_line') or not vals.get('sale_order_template_id'):
                continue
            partner = Partner.browse(vals.get('partner_id'))
            template = Template.browse(vals['sale_order_template_id']).with_context(
                lang=partner.lang or self.env.lang,
            )
            line_vals = [
                line._prepare_order_line_values()
                for line in template.sale_order_template_line_ids
            ]
            if not line_vals:
                continue
            # Same as the onchange: the first line sorts before anything
            # added later with the default sequence of 10.
            line_vals[0]['sequence'] = -99
            vals['order_line'] = [Command.create(v) for v in line_vals]

    def _set_order_type_sequence_names(self, vals_list):
        sequence_by_order_type = {
            'goods_in': 'sale.order.goods.in',
            'goods_out': 'sale.order.goods.out',
            'transport': 'sale.order.transport',
            'sundry': 'sale.order.sundry',
        }
        template_ids = [
            vals.get('sale_order_template_id')
            for vals in vals_list
            if vals.get('sale_order_template_id')
        ]
        templates = self.env['sale.order.template'].browse(template_ids)
        template_by_id = {template.id: template for template in templates}
        for vals in vals_list:
            if vals.get('name', _('New')) != _('New'):
                continue
            template = template_by_id.get(vals.get('sale_order_template_id'))
            sequence_code = sequence_by_order_type.get(template.order_type if template else False)
            if not sequence_code:
                continue
            seq_date = fields.Datetime.context_timestamp(
                self, fields.Datetime.to_datetime(vals['date_order'])
            ) if vals.get('date_order') else None
            vals['name'] = (
                self.env['ir.sequence']
                .with_company(vals.get('company_id'))
                .next_by_code(sequence_code, sequence_date=seq_date)
                or _('New')
            )

    def write(self, vals):
        if vals.get('no_transport_needed'):
            for order in self:
                if order.order_line.mapped('transport_leg_ids'):
                    raise ValidationError(_("You cannot enable No Transport Needed once transport legs are already linked to the sale order."))
        note_fields = {'collect_note', 'deliver_note'} & set(vals)
        old_notes = {
            order.id: {name: order[name] for name in note_fields}
            for order in self
        } if note_fields else {}
        res = super().write(vals)
        if 'fiscal_position_id' in vals:
            self.order_line._refresh_product_taxes_from_product()
        if note_fields:
            self._sync_leg_instructions(old_notes=old_notes)
        return res

    # Leg field <- order note, and which leg it belongs on.
    _LEG_NOTE_FIELDS = (
        ('from_instructions', 'collect_note', 'first'),
        ('to_instructions', 'deliver_note', 'last'),
    )

    def _sync_leg_instructions(self, old_notes=None, fill_only=False):
        """Copy the order's Collection / Delivery Note onto its transport legs.

        The collection note goes on the first leg's pickup instructions and the
        delivery note on the last leg's drop off instructions (a single leg
        gets both), ordered by ``sequence``.

        - ``old_notes`` ({order id: {note field: previous value}}): those notes
          just changed, so the new text replaces whatever the target leg holds,
          hand-typed text included.
        - Otherwise (legs added, removed or reordered) a target leg is filled
          only when blank or when it still holds the order's note text, so text
          typed on a leg by hand is kept.
        - A leg that is no longer the target but still holds the note text
          (e.g. the first leg kept the delivery note after a second leg was
          added) is cleared.
        - ``fill_only``: fill blank target legs, change nothing else. Used for
          the one-off backfill on upgrade.
        """
        old_notes = old_notes or {}
        for order in self:
            legs = order.transport_all_leg_ids.sorted(lambda leg: (leg.sequence, leg.id))
            if not legs:
                continue
            changed = old_notes.get(order.id, {})
            for leg_field, note_field, position in self._LEG_NOTE_FIELDS:
                note = order[note_field] or False
                if note_field in changed and (changed[note_field] or False) == note:
                    del changed[note_field]
                note_texts = {text for text in (note, changed.get(note_field)) if text}
                target = legs[:1] if position == 'first' else legs[-1:]
                for leg in legs:
                    current = leg[leg_field] or False
                    if leg == target:
                        if fill_only:
                            follow = not current
                        else:
                            follow = note_field in changed or not current or current in note_texts
                        value = note if follow else current
                    elif current and current in note_texts and not fill_only:
                        value = False
                    else:
                        value = current
                    if value != current:
                        leg.write({leg_field: value})

    def _get_warehouse_delivery_address(self, warehouse):
        self.ensure_one()
        if not warehouse.partner_id:
            return self.env["res.partner"]

        address_ids = warehouse.partner_id.address_get(["delivery", "contact"])
        shipping_partner_id = (
            address_ids.get("delivery")
            or address_ids.get("contact")
            or warehouse.partner_id.id
        )
        return self.env["res.partner"].browse(shipping_partner_id)

    @api.depends('partner_id', 'warehouse_id', 'order_type')
    def _compute_partner_shipping_id(self):
        super()._compute_partner_shipping_id()
        for order in self:
            if order.order_type == 'goods_out':
                order.partner_shipping_id = False
                continue
            if order.order_type != 'goods_in' or not order.warehouse_id.partner_id:
                continue
            order.partner_shipping_id = order._get_warehouse_delivery_address(
                order.warehouse_id
            )

    @api.onchange('order_type')
    def _onchange_order_type_set_template(self):
        if self.order_type in ['goods_in', 'goods_out'] and not self.sale_order_template_id:
            tmpl_xmlid = self.env.context.get('default_template_xmlid')
            if tmpl_xmlid:
                self.sale_order_template_id = self.env.ref(tmpl_xmlid, raise_if_not_found=False)

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        res = super()._onchange_partner_id()
        self._compute_warehouse_id()
        self._compute_partner_shipping_id()
        return res

    @api.onchange('warehouse_id', 'order_type')
    def _onchange_warehouse_id_set_goods_in_shipping(self):
        self._compute_partner_shipping_id()

    @api.constrains('sale_order_template_id', 'partner_shipping_id', 'collection_address_id')
    def _check_required_goods_addresses(self):
        for order in self:
            if order.order_type == 'goods_out' and not order.partner_shipping_id:
                raise ValidationError(_("Delivery Address is required for Goods Out orders."))
            if order.order_type == 'goods_in' and not order.collection_address_id:
                raise ValidationError(_("Collection Address is required for Goods In orders."))

    @api.depends('partner_id.commercial_partner_id.id_numbers.name',
                 'partner_id.commercial_partner_id.id_numbers.category_id')
    def _compute_customs_consignee_eori(self):
        for order in self:
            company = order.partner_id.commercial_partner_id
            number = company.id_numbers.filtered(
                lambda n: n.category_id.code == 'eori_id_number' and n.name
            )[:1]
            order.customs_consignee_eori = number.name or False

    @staticmethod
    def _customs_direction_for(from_country, to_country):
        """'export'/'import' when exactly one end is in the UK, else False.

        An unknown (blank) country never counts as crossing the border.
        """
        if not from_country or not to_country:
            return False
        from_uk = from_country.code == 'GB'
        to_uk = to_country.code == 'GB'
        if from_uk and not to_uk:
            return 'export'
        if to_uk and not from_uk:
            return 'import'
        return False

    def _get_customs_direction(self):
        """Direction of the UK border crossing for this order, or False."""
        self.ensure_one()
        uk = self.env.ref('base.uk', raise_if_not_found=False)
        if self.order_type == 'goods_out':
            return self._customs_direction_for(uk, self.partner_shipping_id.country_id)
        if self.order_type == 'goods_in':
            return self._customs_direction_for(self.collection_address_id.country_id, uk)
        if self.order_type == 'transport':
            direction = self._customs_direction_for(
                self.transport_from_id.country_id, self.transport_to_id.country_id)
            if direction:
                return direction
            for leg in self.transport_all_leg_ids:
                direction = self._customs_direction_for(leg.from_country, leg.to_country)
                if direction:
                    return direction
        return False

    @api.depends(
        'order_type',
        'partner_shipping_id.country_id',
        'collection_address_id.country_id',
        'transport_from_id.country_id',
        'transport_to_id.country_id',
        'transport_all_leg_ids.from_country',
        'transport_all_leg_ids.to_country',
    )
    def _compute_customs_required(self):
        for order in self:
            order.customs_required = bool(order._get_customs_direction())

    @api.onchange(
        'order_type', 'partner_shipping_id', 'collection_address_id',
        'transport_from_id', 'transport_to_id',
    )
    def _onchange_customs_direction(self):
        for order in self:
            if not order.customs_direction:
                order.customs_direction = order._get_customs_direction() or False

    def _check_customs_details(self):
        for order in self.filtered('customs_required'):
            required = [
                'customs_direction', 'customs_reason',
                'customs_terms', 'customs_consignee_eori',
            ]
            if order.customs_reason == 'other':
                required.append('customs_consignee_other_ref')
            missing = [order._fields[f].string for f in required if not order[f]]
            if missing:
                raise ValidationError(_(
                    "%(order)s crosses the UK border. Complete the Export/Import Details "
                    "before confirming: %(fields)s.",
                    order=order.name, fields=", ".join(missing),
                ))
            # Goods in/out declare their items on the delivery moves (checked when
            # the transfer is validated); transport orders declare them here.
            if order.order_type == 'transport':
                order._check_transport_product_lines()

    def _check_transport_product_lines(self):
        self.ensure_one()
        if not self.product_line_ids:
            raise ValidationError(_(
                "%s crosses the UK border. Add the goods being shipped to the "
                "Products tab before confirming.", self.name))
        problems = []
        for line in self.product_line_ids:
            missing = line._customs_missing_fields()
            if missing:
                problems.append("%s: %s" % (
                    line.description or line.product_id.display_name or _("(no description)"),
                    ", ".join(missing)))
        if problems:
            raise ValidationError(_(
                "%(order)s crosses the UK border. Complete the customs details for every "
                "product before confirming:\n%(items)s",
                order=self.name, items="\n".join(problems),
            ))

    def _compute_has_only_service_products(self):
        """
        Helper to determine if the sale order contains only service products.
        """
        # Check if all lines are service type, or if there are no lines
        return all(line.product_id.type == 'service' for line in self.order_line.filtered(lambda sol: not sol.display_type))

    def _ensure_procurement_group(self):
        """Return the order's procurement group, creating it if missing.

        Mirrors sale_stock: the group is stored on the order, so materials
        added later reuse it and land on the same transfer.
        """
        self.ensure_one()
        if not self.procurement_group_id:
            self.procurement_group_id = self.env['procurement.group'].create({
                'name': self.name,
                'move_type': self.picking_policy,
                'sale_id': self.id,
                'partner_id': self.partner_shipping_id.id,
            })
        return self.procurement_group_id

    def _create_picking_for_service_only(self):
        """
        Creates a stock.picking record even if the sale order contains only service products.
        This method is called after the standard picking creation process.
        """
        # Check if the standard Odoo process created any pickings
        # and if the order contains only service products (which means no pickings were created)
        if not self.picking_ids:
            # Get the default picking type for sales orders (usually 'Outgoing Shipments')
            picking_type = self.warehouse_id.out_type_id if self.order_type == 'goods_out' else self.warehouse_id.in_type_id

            # stock.picking.sale_id is related to group_id.sale_id, so without a
            # procurement group the sale_id below is silently dropped and the
            # transfer never shows on the order.
            group = self._ensure_procurement_group()

            # Prepare the values for the new stock.picking record
            picking_vals = {
                'group_id': group.id,
                'partner_id': self.partner_shipping_id.id,
                'origin': self.name,
                'company_id': self.company_id.id,
                'picking_type_id': picking_type.id,
                'location_id': picking_type.default_location_src_id.id,
                'location_dest_id': picking_type.default_location_dest_id.id,
                'sale_id': self.id,
            }

            # Create the picking record
            picking = self.env['stock.picking'].create(picking_vals)

            # Link the picking to the sale order (Odoo will do this automatically via sale_id,
            # but we can ensure it's in the picking_ids list for consistency)
            # order.write({'picking_ids': [(4, picking.id)]})

            # Log the creation for debugging/auditing
            self.message_post(body=f"Manually created Stock Picking {picking.name} for {next(value for key, value in ORDER_TYPE if key == self.order_type)}.")

    def action_confirm(self):
        """
        Overrides the standard action_confirm to ensure a picking is created
        if the order only contains service products.
        """
        self._check_required_goods_addresses()
        self._check_customs_details()
        # 1. Execute the standard Odoo confirmation logic
        res = super(SaleOrder, self).action_confirm()
        # 2. After confirmation, check if we need to create a manual picking
        for order in self:
            if order.state == 'sale' and order._compute_has_only_service_products() and order.order_type in ['goods_in', 'goods_out']:
                order._create_picking_for_service_only()

        return res

    def _compute_materials_picking_count(self):
        Picking = self.env["stock.picking"]
        for order in self:
            count = Picking.search_count([
                ("sale_id", "=", order.id),
                ("is_material_picking", "=", True),
            ])
            order.materials_picking_count = count

    def action_view_materials_pickings(self):
        self.ensure_one()
        action = self.env.ref("stock.action_picking_tree_all").read()[0]
        action["domain"] = [
            ("sale_id", "=", self.id),
            ("is_material_picking", "=", True),
        ]
        action["context"] = {
            "default_sale_id": self.id,
            "default_is_material_picking": True,
        }
        return action

    @api.depends('picking_ids')
    def _compute_picking_ids(self):
        for order in self:
            order.delivery_count = len(order.picking_ids.filtered(lambda p: not p.is_material_picking))

    def action_view_delivery(self):
        return self._get_action_view_picking(self.picking_ids.filtered(lambda p: not p.is_material_picking))

    def _get_transport_region(self):
        """'international' if any leg starts or ends outside the UK, else 'uk'.

        A leg with no country counts as UK, the same rule the invoice PDF title
        and the batch invoice split use.
        """
        self.ensure_one()
        for leg in self.order_line.transport_leg_ids:
            for country in (leg.from_country, leg.to_country):
                if country and country.code != 'GB':
                    return 'international'
        return 'uk'

    def _refresh_transport_line_taxes(self):
        """Re-set VAT on transport lines not yet invoiced, after the legs change.

        Adding a leg abroad (or removing it) moves the whole job between 20%
        and 0%, so the lines priced before the legs existed must follow.
        """
        lines = self.filtered(lambda o: o.state != 'cancel').order_line.filtered(
            lambda l: not l.display_type
            and l.product_id
            and not l.qty_invoiced
            and (l.product_id.is_surcharge_product or l._is_transport_charge_line())
        )
        lines._refresh_product_taxes_from_product()

    def _get_zero_rated_tax(self):
        """The company's 0% sales tax, for zero-rated (T0) surcharges."""
        self.ensure_one()
        tax = self.env['account.tax'].search([
            ('type_tax_use', '=', 'sale'),
            ('amount_type', '=', 'percent'),
            ('amount', '=', 0.0),
            ('name', '=', '0%'),
            ('company_id', '=', self.company_id.id),
        ], limit=1)
        if not tax:
            raise UserError(_(
                "No sales tax named '0%%' exists for %s. Create it (Invoicing > Configuration > "
                "Taxes), because a surcharge on this order is zero-rated.",
                self.company_id.name,
            ))
        return tax

    def _get_section_line_bounds(self, section_names):
        """Return (lines, start, end) for the first section named in
        ``section_names``: ``lines`` is the order's lines in display order,
        ``lines[start]`` the section line and ``lines[start + 1:end]`` its
        content. Returns None when the order has no such section."""
        self.ensure_one()
        names = {name.lower() for name in section_names}
        lines = self.order_line.sorted(lambda line: (line.sequence, line.id))
        start = next((
            index for index, line in enumerate(lines)
            if line.display_type == 'line_section'
            and (line.name or '').strip().lower() in names
        ), None)
        if start is None:
            return None
        end = next((
            index for index in range(start + 1, len(lines))
            if lines[index].display_type == 'line_section'
        ), len(lines))
        return lines, start, end

    def _section_end_sequence(self, section_names):
        """Sequence that sorts a new line last inside the named section.

        Charge lines added by code (package cartons/pallets, transport
        charges, surcharges) otherwise get the default sequence of 10, which
        ties with the first template section and drops them under whatever
        section happens to come first. Lines after the section are shifted
        down when needed so the new line never sorts past the next section.
        Returns None when the order has no such section, leaving the default
        placement unchanged.
        """
        self.ensure_one()
        bounds = self._get_section_line_bounds(section_names)
        if not bounds:
            return None
        lines, start, end = bounds
        sequence = lines[end - 1].sequence + 1
        following = lines[end:]
        if following and following[0].sequence <= sequence:
            shift = sequence - following[0].sequence + 1
            for line in following:
                line.sequence += shift
        return sequence

    def _line_in_section(self, line, section_names):
        self.ensure_one()
        bounds = self._get_section_line_bounds(section_names)
        if not bounds:
            return False
        lines, start, end = bounds
        return line in lines[start + 1:end]

    def _place_lines_in_section(self, lines, section_names):
        """Move ``lines`` (of this order) to the end of the named section,
        skipping any already inside it. No-op without such a section."""
        self.ensure_one()
        for line in lines:
            if self._line_in_section(line, section_names):
                continue
            sequence = self._section_end_sequence(section_names)
            if sequence is None:
                return
            line.sequence = sequence

    def _place_material_lines(self, lines):
        """Put material lines in the Materials section, or Fulfillment when
        the order has no Materials section."""
        self.ensure_one()
        if self._get_section_line_bounds(MATERIALS_SECTION_NAMES):
            self._place_lines_in_section(lines, MATERIALS_SECTION_NAMES)
        else:
            self._place_lines_in_section(lines, FULFILLMENT_SECTION_NAMES)

    def _sync_transport_surcharge_sale_lines(self):
        for order in self:
            if not order:
                continue
            surcharge_lines = self.env['sale.transport.leg.surcharge.line'].search([
                ('order_id', '=', order.id),
                ('surcharge_product_id', '!=', False),
            ])
            totals_by_product = {}
            for surcharge_line in surcharge_lines:
                product = surcharge_line.surcharge_product_id
                if product.id not in totals_by_product:
                    totals_by_product[product.id] = {
                        'product': product,
                        'buy_rate': 0.0,
                        'sell_rate': 0.0,
                    }
                totals_by_product[product.id]['buy_rate'] += surcharge_line.buy_rate
                totals_by_product[product.id]['sell_rate'] += surcharge_line.sell_rate

            existing_lines = order.order_line.filtered(
                lambda line: line.transport_surcharge_charge_line and not line.display_type
            )
            existing_by_product = {line.product_id.id: line for line in existing_lines if line.product_id}

            obsolete_lines = existing_lines.filtered(lambda line: line.product_id.id not in totals_by_product)
            if obsolete_lines:
                confirmed_obsolete_lines = obsolete_lines.filtered(lambda line: line.order_id.state in ('sale', 'done'))
                draft_obsolete_lines = obsolete_lines - confirmed_obsolete_lines
                if confirmed_obsolete_lines:
                    confirmed_obsolete_lines.write({
                        'product_uom_qty': 0.0,
                        'price_unit': 0.0,
                        'purchase_price': 0.0,
                    })
                if draft_obsolete_lines:
                    draft_obsolete_lines.unlink()

            for product_id, totals in totals_by_product.items():
                product = totals['product']
                line_vals = {
                    'name': product.get_product_multiline_description_sale() or product.display_name,
                    'product_uom_qty': 1.0,
                    'price_unit': totals['sell_rate'],
                    'purchase_price': totals['buy_rate'],
                    'transport_surcharge_charge_line': True,
                    'invoice_service_type': 'transport',
                }
                if product.uom_id:
                    line_vals['product_uom'] = product.uom_id.id
                existing_line = existing_by_product.get(product_id)
                if existing_line:
                    line_vals['tax_id'] = [(6, 0, existing_line._get_product_sale_tax_ids(
                        product, order, is_transport=True,
                    ))]
                    existing_line.write(line_vals)
                else:
                    line_vals.update({
                        'order_id': order.id,
                        'product_id': product_id,
                    })
                    sequence = order._section_end_sequence(TRANSPORT_SECTION_NAMES)
                    if sequence is not None:
                        line_vals['sequence'] = sequence
                    self.env['sale.order.line']._add_product_taxes_to_vals(line_vals)
                    self.env['sale.order.line'].create(line_vals)

    @api.constrains("sale_order_template_id", "order_line")
    def _check_transport_order_has_no_stock_moves(self):
        """
        Transport and Sundry Charges orders have no pickings, so their lines
        must be services. This stops stockable/consumable items sneaking in.
        """
        for order in self:
            if order.order_type not in ("transport", "sundry"):
                continue
            bad = order.order_line.filtered(lambda l: l.product_id and l.product_id.type != "service")
            if bad:
                raise ValidationError(_(
                    "Transport and Sundry Charges orders must not contain stockable/consumable products.\n"
                    "Please use only Service products in order_line."
                ))

    @api.depends('user_id', 'company_id')
    def _compute_warehouse_id(self):
        super(SaleOrder, self)._compute_warehouse_id()
        for order in self:
            if order.commercial_partner_id:
                default_warehouse_id = self.env['stock.warehouse'].search([('commercial_partner_id', '=', order.commercial_partner_id.id)], limit=1)
                if default_warehouse_id:
                    order.warehouse_id = default_warehouse_id


class SaleOrderTemplate(models.Model):
    _inherit = 'sale.order.template'

    order_type = fields.Selection(ORDER_TYPE, default='standard', required=True)
    picking_type = fields.Selection(PICKING_TYPE, default='sku', required=True)


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    order_type = fields.Selection(related='order_id.order_type')
    invoice_service_type = fields.Selection(
        [
            ('transport', 'Transport'),
            ('warehouse', 'Warehouse / Picking Service'),
        ],
        string='Invoice Service Type',
        copy=True,
        index=True,
    )
    container_charge_line = fields.Boolean(string='Container Charge Line', copy=False)
    goods_delivery_transport_charge_line = fields.Boolean(string='Goods Delivery Transport Charge Line', copy=False)
    transport_surcharge_charge_line = fields.Boolean(string='Transport Surcharge Charge Line', copy=False)
    package_type_id = fields.Many2one('stock.package.type', string='Package Type')
    package_qty = fields.Integer(string='Package Qty')
    total_weight = fields.Float(string='Total Weight')
    transport_leg_ids = fields.One2many('sale.transport.leg', 'order_line_id', string='Transport Legs')
    package_ids = fields.One2many('sale.package.line', 'order_line_id', string='Package Details')
    fs_unit_price = fields.Monetary(string='F/S')

    @api.model
    def _get_product_sale_tax_ids(self, product, order, is_transport=False):
        """Customer taxes for ``product`` on ``order``.

        International jobs (any leg starts or ends outside the UK, export or
        import) are 0% on every transport charge, UK legs included, and on
        every extra charge (SAE, 17 and 20 Nov 2026). Warehouse charges keep
        the product tax. On UK jobs a surcharge's own rule decides.
        """
        if not product or not order:
            return []
        taxes = product.taxes_id._filter_taxes_by_company(order.company_id)
        zero_rated = product.is_surcharge_product and product.surcharge_vat_rule == 'zero'
        if not zero_rated and (is_transport or product.is_surcharge_product):
            zero_rated = order._get_transport_region() == 'international'
        if zero_rated:
            taxes = order._get_zero_rated_tax()
        if not taxes:
            return []
        return order.fiscal_position_id.map_tax(taxes).ids

    @api.model
    def _add_product_taxes_to_vals(self, vals):
        if 'tax_id' in vals or not vals.get('product_id') or not vals.get('order_id'):
            return vals
        order = self.env['sale.order'].browse(vals['order_id'])
        product = self.env['product.product'].browse(vals['product_id'])
        vals['tax_id'] = [(6, 0, self._get_product_sale_tax_ids(
            product, order, is_transport=self._is_transport_charge_vals(vals, order),
        ))]
        return vals

    @api.model
    def _is_transport_charge_vals(self, vals, order):
        """Same test as ``_is_transport_charge_line``, for a line not created yet."""
        service_type = vals.get('invoice_service_type')
        if service_type:
            return service_type == 'transport'
        return bool(
            vals.get('goods_delivery_transport_charge_line')
            or vals.get('transport_surcharge_charge_line')
            or order.order_type == 'transport'
        )

    def _is_transport_charge_line(self):
        """True for a transport charge, false for a warehouse one.

        Follows the split the invoices use (``_prepare_invoice_line``): the
        line's service type when set, otherwise transport legs, transport
        flags, or a transport-only order.
        """
        self.ensure_one()
        if self.invoice_service_type:
            return self.invoice_service_type == 'transport'
        return bool(
            self.transport_leg_ids
            or self.goods_delivery_transport_charge_line
            or self.transport_surcharge_charge_line
            or self.order_id.order_type == 'transport'
        )

    @api.model
    def _add_product_service_type_to_vals_list(self, vals_list):
        """Default a new line's invoice service type from its product.

        A product with "Invoice As" set (e.g. sundry waste/labour charges set to
        Warehouse) keeps that split on any order, including Transport jobs.
        """
        for vals in vals_list:
            if vals.get('invoice_service_type') or not vals.get('product_id'):
                continue
            product = self.env['product.product'].browse(vals['product_id'])
            if product.invoice_service_type:
                vals['invoice_service_type'] = product.invoice_service_type
        return vals_list

    @api.model
    def _add_product_taxes_to_vals_list(self, vals_list):
        for vals in vals_list:
            self._add_product_taxes_to_vals(vals)
        return vals_list

    def _refresh_product_taxes_from_product(self):
        for line in self.filtered(lambda sol: not sol.display_type and sol.product_id):
            line.tax_id = [(6, 0, line._get_product_sale_tax_ids(
                line.product_id, line.order_id, is_transport=line._is_transport_charge_line(),
            ))]

    def _prepare_invoice_line(self, **optional_values):
        self.ensure_one()
        values = super()._prepare_invoice_line(**optional_values)
        service_type = self.invoice_service_type
        if not service_type:
            if (
                self.transport_leg_ids
                or self.goods_delivery_transport_charge_line
                or self.transport_surcharge_charge_line
            ):
                service_type = 'transport'
            elif self.order_id.order_type in ('goods_in', 'goods_out', 'sundry'):
                service_type = 'warehouse'
        if service_type:
            values['invoice_service_type'] = service_type
        return values

    def _recompute_transport_cost_sell_from_legs(self):
        """Server-side recalculation of cost from transport legs (no computed field)."""
        for line in self:
            legs = self.env['sale.transport.leg'].search([('order_line_id', '=', line.id)])
            total_buy_rate = sum((leg.base_buy_rate or leg.buy_rate or 0.0) for leg in legs)
            total_sell_rate = sum((leg.base_sell_rate or leg.sell_rate or 0.0) for leg in legs)
            vals = {
                'purchase_price': total_buy_rate,
                'price_unit': total_sell_rate,
            }
            if legs:
                vals['product_uom_qty'] = 1.0
            line.write(vals)

    def _recompute_package_count_weight(self):
        """Server-side recalculation of cost from transport legs (no computed field)."""
        for line in self:
            packages = self.env['sale.package.line'].search([('order_line_id', '=', line.id)])
            total_weight = sum(packages.mapped('weight') or [0.0])
            total_quantity = sum(packages.mapped('quantity') or [0.0])
            line.write({'total_weight': total_weight, 'package_qty': total_quantity})


    @api.onchange('package_type_id')
    def onchange_package_type_id(self):
        for record in self:
            if record.package_type_id:
                record.product_id = record.package_type_id.product_id
                record.tax_id = [(6, 0, record._get_product_sale_tax_ids(
                    record.product_id, record.order_id, is_transport=record._is_transport_charge_line(),
                ))]
            else:
                record.product_id = False
                record.tax_id = False

    @api.model_create_multi
    def create(self, vals_list):
        # If nothing to create, just return empty recordset
        if not vals_list:
            return self.env["sale.order.line"]

        # 1) Check if ANY of the vals has `move_ids`
        contains_move_ids = any(vals.get("move_ids") for vals in vals_list)
        if not contains_move_ids:
            # No special handling → normal behavior
            self._add_product_service_type_to_vals_list(vals_list)
            self._add_product_taxes_to_vals_list(vals_list)
            return super(SaleOrderLine, self).create(vals_list)

        # Delivered-move lines come from sale_stock during picking validation,
        # which warehouse users may run without create rights on SO lines.
        # Only elevate for lines on the orders of the pickings being validated.
        grant = self.env.context.get("sae_picking_done")
        if (
            isinstance(grant, PickingDoneSaleLineGrant)
            and not self.env.su
            and all(
                vals.get("move_ids") and vals.get("order_id") in grant.order_ids
                for vals in vals_list
            )
        ):
            return self.sudo().create(vals_list)

        # 2) We are in the "material consumption" flow → load template
        material_ids = []
        template = self.env["material.picking.wizard"]._get_template()
        if template:
            material_ids = set(template.line_ids.mapped("product_id").ids)

        lines_to_create = []

        for vals in vals_list:
            # Case A: material-flow lines (non-empty move_ids)
            if vals.get("move_ids"):
                vals.setdefault('invoice_service_type', 'warehouse')
                product_id = vals.get("product_id")
                order_id = vals.get("order_id")

                # If we don't have product or order, fall back to normal create
                if not product_id or not order_id:
                    lines_to_create.append(vals)
                    continue

                # If this product is not part of the materials template, ignore it
                if product_id not in material_ids:
                    # neither update nor create a line for this vals
                    continue

                # Look for an existing SO line with same order + product
                existing_line = self.env["sale.order.line"].search([
                    ("order_id", "=", order_id),
                    ("product_id", "=", product_id),
                ], limit=1)

                material_qty = vals.get("qty_delivered") or vals.get("product_uom_qty") or 0.0
                if existing_line:
                    # Add extra material quantity to existing line.
                    if material_qty:
                        current_material_qty = max(
                            existing_line.product_uom_qty,
                            existing_line.qty_delivered,
                        )
                        existing_line.write({
                            "product_uom_qty": current_material_qty + material_qty,
                            "qty_delivered": existing_line.qty_delivered + material_qty,
                        })
                    # Do NOT create a new line for this vals
                else:
                    # No existing SO line with this product: create a new one
                    if material_qty and not vals.get("product_uom_qty"):
                        vals["product_uom_qty"] = material_qty
                    lines_to_create.append(vals)

            # Case B: non-material lines (no move_ids key or empty move_ids)
            else:
                # Just create as usual
                lines_to_create.append(vals)

        # 3) If nothing left to create, return empty recordset
        if not lines_to_create:
            return self.env["sale.order.line"]

        # 4) Create remaining lines normally
        self._add_product_service_type_to_vals_list(lines_to_create)
        self._add_product_taxes_to_vals_list(lines_to_create)
        return super(SaleOrderLine, self).create(lines_to_create)

    def write(self, vals):
        if vals.get('product_id') and 'invoice_service_type' not in vals:
            product_service_type = self.env['product.product'].browse(vals['product_id']).invoice_service_type
            if product_service_type:
                vals = dict(vals, invoice_service_type=product_service_type)
        if vals.get('product_id') and 'tax_id' not in vals and not self.env.context.get('skip_sale_goods_order_tax_write'):
            product = self.env['product.product'].browse(vals['product_id'])
            for line in self:
                order = self.env['sale.order'].browse(vals.get('order_id')) if vals.get('order_id') else line.order_id
                if vals.get('invoice_service_type'):
                    is_transport = vals['invoice_service_type'] == 'transport'
                else:
                    is_transport = line._is_transport_charge_line()
                line.with_context(skip_sale_goods_order_tax_write=True).write({
                    'tax_id': [(6, 0, self._get_product_sale_tax_ids(
                        product, order, is_transport=is_transport,
                    ))]
                })
        return super().write(vals)

    def action_open_transport_legs(self):
        self.ensure_one()
        if self.order_id.order_type == 'transport' and (not self.order_id.transport_from_id or not self.order_id.transport_to_id):
            raise ValidationError(_("Please specify the Pickup and Dropoff locations in 'Transport Products' tab"))
        if not self.transport_leg_ids:
            default_address_id = int(self.env['ir.config_parameter'].sudo().get_param('sale_gto.transport_address_id', 0))
            if self.order_id.order_type == 'transport':
                self.transport_leg_ids.create([
                    {
                        'from_location': self.order_id.transport_from_id.id,
                        'to_location': default_address_id,
                        'sequence': 1,
                        'order_line_id': self.id
                    },
                    {
                        'sequence': 2,
                        'from_location': default_address_id,
                        'to_location': self.order_id.transport_to_id.id,
                        'order_line_id': self.id
                    }

                ])

        domain = [('id', 'in', self.transport_leg_ids.ids)]
        ctx = dict(self.env.context or {})
        # Optional defaults if you create from this screen
        # ctx.update({
        #     "default_sale_line_id": self.id,
        #     "default_order_id": self.order_id.id,
        # })



        return {
            "type": "ir.actions.act_window",
            "name": _("Transport Legs"),
            "res_model": "sale.transport.leg",
            "view_mode": "list,form",
            "domain": domain,
            "context": ctx,
            "target": "current",
        }

    def add_view_package_details(self):
        domain = [('id', 'in', self.package_ids.ids)]
        ctx = dict(self.env.context or {})
        ctx['default_order_line_id'] = self.id
        return {
            "type": "ir.actions.act_window",
            "name": _("Package Details"),
            "res_model": "sale.package.line",
            "view_mode": "list,form",
            "domain": domain,
            "context": ctx,
            "target": "new",
        }
