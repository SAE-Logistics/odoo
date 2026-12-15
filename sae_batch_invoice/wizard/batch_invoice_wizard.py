from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from ..models.account_move import FAMILY_SELECTION


class SaeBatchInvoiceWizard(models.TransientModel):
    """Batch invoicing of goods and transport orders.

    Replaces the original Bulk Invoice Orders wizard (``sale.bulk.invoice.wizard``
    in sale_goods_order), which has been removed. How it works:

    * an order is billed once its job is finished: transport orders when all
      legs are completed, goods orders when the warehouse has validated the
      goods out/in (SAE's decision, Oct 2026). The job's finish date decides
      the period, not the order confirmation date;
    * every finished order still "to invoice" up to the cut-off date is picked
      up, so late charges on earlier jobs are billed in the next run. There is
      no start date: invoice_status already stops a line being billed twice;
    * invoice lines are prepared straight from the sale order lines (no
      temporary per-order invoices), keeping section and note lines;
    * period bounds are worked out in the user's timezone;
    * a preview lists what will be invoiced and which orders are skipped;
    * orders with nothing to charge are skipped, not billed at zero;
    * no rental/storage lines are added: SAE invoice storage space outside
      Odoo for now;
    * invoices follow SAE's split, line by line, so a goods order can land on
      two invoices: warehouse charges such as handling and receiving, transport
      charges on goods orders, and transport-only orders. Each is split by cost
      centre where the order has one.
    """

    _name = "sae.batch.invoice.wizard"
    _description = "Batch Invoice Goods and Transport Orders"

    state = fields.Selection(
        [("setup", "Setup"), ("preview", "Preview")],
        default="setup",
        required=True,
    )
    date_to = fields.Date(
        string="Invoice Up To",
        required=True,
        default=fields.Date.context_today,
        help="Jobs finished on or before this day are invoiced, including late charges on "
             "earlier jobs. Jobs finished after it are left for a later run.",
    )
    invoice_date = fields.Date(required=True, default=fields.Date.context_today)
    partner_id = fields.Many2one("res.partner", string="Customer")
    order_family = fields.Selection(
        [
            ("all", "Goods and Transport"),
            ("goods", "Goods and Sundry Only"),
            ("transport", "Transport Only"),
        ],
        required=True,
        default="all",
    )
    group_line_ids = fields.One2many(
        "sae.batch.invoice.wizard.group",
        "wizard_id",
        string="Invoices to Create",
    )
    skipped_line_ids = fields.One2many(
        "sae.batch.invoice.wizard.skipped",
        "wizard_id",
        string="Skipped Orders",
    )
    group_count = fields.Integer(compute="_compute_counts")
    skipped_count = fields.Integer(compute="_compute_counts")

    def _compute_counts(self):
        for wizard in self:
            wizard.group_count = len(wizard.group_line_ids)
            wizard.skipped_count = len(wizard.skipped_line_ids)

    # ------------------------------------------------------------------
    # Order selection
    # ------------------------------------------------------------------

    def _get_order_types(self):
        self.ensure_one()
        if self.order_family == "goods":
            return ["goods_in", "goods_out", "sundry"]
        if self.order_family == "transport":
            return ["transport"]
        return ["goods_in", "goods_out", "transport", "sundry"]

    def _get_line_family(self, line):
        # Set from the product's "Invoice As" (e.g. sundry charges added to a
        # transport job): goes on the warehouse invoice whatever the order type.
        if line.invoice_service_type == "warehouse":
            return "warehouse"
        if line.order_id.order_type == "transport":
            return "transport"
        if (
            line.invoice_service_type == "transport"
            or line.transport_leg_ids
            or line.goods_delivery_transport_charge_line
            or line.transport_surcharge_charge_line
        ):
            return "goods_transport"
        return "warehouse"

    def _local_day_start_utc(self, day):
        """Return the UTC datetime of local midnight at the start of ``day``."""
        tz = pytz.timezone(self.env.user.tz or "Europe/London")
        local_start = tz.localize(datetime.combine(day, time.min))
        return local_start.astimezone(pytz.utc).replace(tzinfo=None)

    def _get_leg_completion(self, leg):
        """Return ``(completion datetime, estimated)`` for a completed leg.

        Legs completed before this module was installed have no completion
        time unless a carrier supplied one, so fall back to the planned drop
        off date (midday, to stay on the same UK day). The datetime is False
        if the leg has neither: its last edit says nothing, as bulk changes
        stamp old legs with today's date.
        """
        if leg.date_completion:
            return leg.date_completion, False
        if leg.to_date:
            return datetime.combine(leg.to_date, time(12)), True
        return False, True

    def _get_transport_billing_date(self, order):
        legs = self.env["sale.transport.leg"].search([("order_id", "=", order.id)])
        if not legs:
            return False, False, _("No transport legs on this order.")
        open_legs = legs.filtered(lambda leg: leg.state != "completed")
        if open_legs:
            return False, False, _(
                "Waiting for delivery: %(done)s of %(total)s legs completed.",
                done=len(legs) - len(open_legs),
                total=len(legs),
            )
        completions = [self._get_leg_completion(leg) for leg in legs]
        dates = [completion[0] for completion in completions if completion[0]]
        return (
            max(dates) if dates else order.date_order,
            any(completion[1] for completion in completions),
            False,
        )

    def _get_goods_billing_date(self, order):
        # Only pickings in the order's own direction count: goods out orders
        # also carry return receipts, and material (consumables) pickings can
        # be validated weeks after the goods have moved.
        picking_code = "outgoing" if order.order_type == "goods_out" else "incoming"
        pickings = order.picking_ids.filtered(
            lambda picking: not picking.is_material_picking
            and picking.picking_type_code == picking_code
            and picking.state != "cancel"
        )
        if not pickings:
            return False, False, _("No warehouse delivery or receipt on this order.")
        open_pickings = pickings.filtered(lambda picking: picking.state != "done")
        if open_pickings:
            return False, False, _(
                "Waiting for warehouse validation: %s.",
                ", ".join(open_pickings.mapped("name")),
            )
        return max(pickings.mapped("date_done")), False, False

    def _get_order_billing_date(self, order):
        """Return ``(billing datetime, estimated, waiting reason)``.

        The UTC datetime the job finished decides which period the order is
        billed in. ``estimated`` is True when it had to be inferred. While
        the job is unfinished the datetime is False and the reason says why.
        """
        if order.order_type == "transport":
            return self._get_transport_billing_date(order)
        if order.order_type == "sundry":
            # No picking or legs to finish: the order date is the day of the work.
            return order.date_order, False, False
        return self._get_goods_billing_date(order)

    def _get_order_domain(self):
        self.ensure_one()
        domain = [
            ("order_type", "in", self._get_order_types()),
            ("state", "=", "sale"),
            ("invoice_status", "=", "to invoice"),
            ("company_id", "in", self.env.companies.ids),
        ]
        if self.partner_id:
            domain.append(("commercial_partner_id", "=", self.partner_id.commercial_partner_id.id))
        return domain

    def _get_candidate_orders(self):
        self.ensure_one()
        return self.env["sale.order"].search(
            self._get_order_domain(), order="commercial_partner_id,date_order,id"
        )

    def _get_order_invoice_lines(self, order):
        """Lines to invoice for ``order``, including their section/note lines."""
        lines = order._get_invoiceable_lines().filtered(lambda line: not line.is_downpayment)
        if not lines.filtered(lambda line: not line.display_type):
            return self.env["sale.order.line"]
        return lines

    def _get_line_amount(self, line):
        return line.price_unit * line.qty_to_invoice * (1 - (line.discount or 0.0) / 100.0)

    def _get_order_families(self, order):
        """Invoice families ``order`` has something to charge on."""
        totals = defaultdict(float)
        for line in self._get_order_invoice_lines(order).filtered(lambda line: not line.display_type):
            totals[self._get_line_family(line)] += self._get_line_amount(line)
        return [family for family, total in totals.items() if not order.currency_id.is_zero(total)]

    def _get_family_invoice_lines(self, order, family):
        """Lines of ``order`` for one invoice family, each section with the line after it.

        Lines of a family with nothing to charge go on the order's first
        invoice. Left unbilled, they would hold the order at "to invoice".
        """
        charged_families = self._get_order_families(order)
        family_lines = self.env["sale.order.line"]
        pending = self.env["sale.order.line"]
        for line in self._get_order_invoice_lines(order):
            if line.display_type:
                pending |= line
                continue
            line_family = self._get_line_family(line)
            if line_family not in charged_families and charged_families:
                line_family = charged_families[0]
            if line_family == family:
                family_lines |= pending | line
            pending = self.env["sale.order.line"]
        return family_lines

    def _get_skip_reason(self, order):
        if order.invoice_ids.filtered(
            lambda move: move.move_type == "out_invoice" and move.state == "draft"
        ):
            return _("Already has a draft invoice. Post or delete it, then run again.")
        if not self._get_order_invoice_lines(order):
            return _("Nothing left to invoice.")
        billing_date, estimated, waiting_reason = self._get_order_billing_date(order)
        if waiting_reason:
            return waiting_reason
        if billing_date >= self._local_day_start_utc(self.date_to + timedelta(days=1)):
            local_date = fields.Datetime.context_timestamp(self, billing_date)
            return _("Finished after the cut-off date (%s).", local_date.strftime("%d/%m/%Y"))
        # A posted line counts as invoiced, so a price added later would never bill.
        if order.currency_id.is_zero(self._estimate_untaxed(order)):
            return _("Nothing to charge: the lines to invoice total zero. Add the price, then run again.")
        return False

    def _split_orders(self, orders):
        """Return ``(ready_orders, [(order, reason), ...])``."""
        ready = self.env["sale.order"]
        skipped = []
        for order in orders:
            reason = self._get_skip_reason(order)
            if reason:
                skipped.append((order, reason))
            else:
                ready |= order
        return ready, skipped

    def _get_order_region(self, order, family):
        """Return "uk" or "international" for transport invoices, else False.

        SAE no longer separate EU from rest of world (the UK left the EU), so
        every non-UK job is "international". An order with any leg that
        starts or ends outside the UK counts as international. A leg with no
        country is treated as UK, as on the invoice PDF title.
        """
        if family == "warehouse":
            return False
        for leg in order.order_line.transport_leg_ids:
            for country in (leg.from_country, leg.to_country):
                if country and country.code != "GB":
                    return "international"
        return "uk"

    def _get_bucket_key(self, order, family):
        return (
            family,
            self._get_order_region(order, family),
            order.company_id.id,
            order.commercial_partner_id.id,
            order.cost_centre_id.id,
            order.currency_id.id,
        )

    def _sort_orders(self, orders):
        return orders.sorted(key=lambda so: (so.date_order or fields.Datetime.now(), so.id))

    def _bucket_orders(self, orders):
        buckets = defaultdict(lambda: self.env["sale.order"])
        for order in self._sort_orders(orders):
            for family in self._get_order_families(order):
                buckets[self._get_bucket_key(order, family)] |= order
        return buckets

    # ------------------------------------------------------------------
    # Preview
    # ------------------------------------------------------------------

    def _estimate_untaxed(self, orders, family=False):
        total = 0.0
        for order in orders:
            lines = (
                self._get_family_invoice_lines(order, family)
                if family
                else self._get_order_invoice_lines(order)
            )
            for line in lines.filtered(lambda sol: not sol.display_type):
                total += self._get_line_amount(line)
        return total

    def _prepare_group_line_vals(self, orders, family, region=False):
        month_start = self._local_day_start_utc(self.date_to.replace(day=1))
        base_order = orders[0]
        billing_dates = [self._get_order_billing_date(order) for order in orders]
        return {
            "partner_id": base_order.commercial_partner_id.id,
            "cost_centre_id": base_order.cost_centre_id.id,
            "family": family,
            "region": region,
            "currency_id": base_order.currency_id.id,
            "order_ids": [Command.set(orders.ids)],
            "earlier_order_count": sum(1 for billing_date in billing_dates if billing_date[0] < month_start),
            "estimated_date_count": sum(1 for billing_date in billing_dates if billing_date[1]),
            "amount_untaxed": self._estimate_untaxed(orders, family),
        }

    def _reopen(self):
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
            "name": _("Batch Invoice"),
        }

    def action_preview(self):
        self.ensure_one()
        ready, skipped = self._split_orders(self._get_candidate_orders())
        if not ready and not skipped:
            raise UserError(_("No orders with something to invoice."))

        group_vals = [
            Command.create(self._prepare_group_line_vals(orders, key[0], key[1]))
            for key, orders in self._bucket_orders(ready).items()
        ]
        skipped_vals = [
            Command.create({"order_id": order.id, "reason": reason})
            for order, reason in skipped
        ]
        self.write({
            "state": "preview",
            "group_line_ids": [Command.clear()] + group_vals,
            "skipped_line_ids": [Command.clear()] + skipped_vals,
        })
        return self._reopen()

    def action_back(self):
        self.ensure_one()
        self.write({
            "state": "setup",
            "group_line_ids": [Command.clear()],
            "skipped_line_ids": [Command.clear()],
        })
        return self._reopen()

    # ------------------------------------------------------------------
    # Invoice creation
    # ------------------------------------------------------------------

    def _prepare_bucket_invoice_vals(self, orders, family):
        base_order = orders[0].with_company(orders[0].company_id)
        invoice_vals = base_order._prepare_invoice()
        cost_centre = base_order.cost_centre_id

        line_vals = []
        sequence = 10
        for order in orders:
            for line in self._get_family_invoice_lines(order, family):
                line_vals.append(
                    line.with_company(order.company_id)._prepare_invoice_line(sequence=sequence)
                )
                sequence += 1

        client_refs = list(dict.fromkeys(filter(None, orders.mapped("client_order_ref"))))
        payment_refs = set(filter(None, orders.mapped("reference")))
        ref = cost_centre.display_name
        if not ref and family != "warehouse":
            ref = ", ".join(client_refs)[:2000]
        invoice_vals.update({
            "invoice_date": self.invoice_date,
            "invoice_origin": ", ".join(orders.mapped("name")),
            # One invoice covers many jobs, so no single job's delivery address applies.
            "partner_shipping_id": invoice_vals["partner_id"],
            "cost_centre_id": cost_centre.id,
            "ref": ref or False,
            "payment_reference": payment_refs.pop() if len(payment_refs) == 1 else False,
            "invoice_period_end": self.date_to,
            "sae_batch_invoice": True,
            "sae_invoice_family": family,
            "invoice_line_ids": [Command.create(vals) for vals in line_vals],
        })
        return invoice_vals

    def _create_bucket_invoice(self, orders, family):
        invoice_vals = self._prepare_bucket_invoice_vals(orders, family)
        invoice = (
            self.env["account.move"]
            .with_company(orders[0].company_id)
            .with_context(default_move_type="out_invoice")
            .create(invoice_vals)
        )
        invoice.message_post_with_source(
            "mail.message_origin_link",
            render_values={"self": invoice, "origin": orders},
            subtype_xmlid="mail.mt_note",
        )
        return invoice

    def action_create_invoices(self):
        self.ensure_one()
        if self.state != "preview":
            raise UserError(_("Preview the run before creating invoices."))

        # Re-check once, up front: an order may have been invoiced since the
        # preview, and the draft from an order's first invoice must not make
        # the order skip its second.
        ready_orders = self.group_line_ids.order_ids.filtered(
            lambda order: order.invoice_status == "to invoice" and not self._get_skip_reason(order)
        )

        invoices = self.env["account.move"]
        for group in self.group_line_ids:
            orders = (group.order_ids & ready_orders).filtered(
                lambda order: self._get_family_invoice_lines(order, group.family)
            )
            if orders:
                # order_ids reads back newest first, so restore the invoice's row order.
                invoices |= self._create_bucket_invoice(self._sort_orders(orders), group.family)

        if not invoices:
            raise UserError(_("No invoices were created. The previewed orders have been invoiced or changed since."))

        action = self.env["ir.actions.act_window"]._for_xml_id("account.action_move_out_invoice_type")
        if len(invoices) == 1:
            action["views"] = [(False, "form")]
            action["res_id"] = invoices.id
        else:
            action["domain"] = [("id", "in", invoices.ids)]
        return action


class SaeBatchInvoiceWizardGroup(models.TransientModel):
    _name = "sae.batch.invoice.wizard.group"
    _description = "Batch Invoice Preview: Invoice to Create"

    wizard_id = fields.Many2one("sae.batch.invoice.wizard", required=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", string="Customer", readonly=True)
    cost_centre_id = fields.Many2one("partner.cost.centre", string="Cost Centre", readonly=True)
    family = fields.Selection(FAMILY_SELECTION, string="Type", readonly=True)
    region = fields.Selection(
        [("uk", "UK"), ("international", "International")],
        readonly=True,
        help="Transport invoices are split into UK and International (EU and rest of world "
             "together). Warehouse invoices have no region.",
    )
    order_ids = fields.Many2many("sale.order", string="Orders", readonly=True)
    order_count = fields.Integer(compute="_compute_order_count")
    earlier_order_count = fields.Integer(
        string="From Earlier Months",
        readonly=True,
        help="Orders finished before the month of the cut-off date that still had something "
             "to invoice, e.g. late surcharges.",
    )
    estimated_date_count = fields.Integer(
        string="Estimated Dates",
        readonly=True,
        help="Orders with a leg that has no recorded completion time, so the finish date was "
             "taken from the planned drop off date or the order date. "
             "Check these fell in the right month.",
    )
    currency_id = fields.Many2one("res.currency", readonly=True)
    amount_untaxed = fields.Monetary(string="Untaxed (est.)", readonly=True)

    def _compute_order_count(self):
        for group in self:
            group.order_count = len(group.order_ids)


class SaeBatchInvoiceWizardSkipped(models.TransientModel):
    _name = "sae.batch.invoice.wizard.skipped"
    _description = "Batch Invoice Preview: Skipped Order"
    _order = "reason, id"

    wizard_id = fields.Many2one("sae.batch.invoice.wizard", required=True, ondelete="cascade")
    order_id = fields.Many2one("sale.order", string="Order", readonly=True)
    partner_id = fields.Many2one(related="order_id.partner_id", string="Customer")
    reason = fields.Char(readonly=True)
