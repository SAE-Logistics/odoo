import re

from odoo import _, models
from odoo.exceptions import UserError

SERVICE_GROUP = "mysae_integration.group_mysae_service"
# Order types an access group limits. Goods In (which is also how returns come
# back) brings stock in rather than ordering it, so it is not limited.
LIMITED_ORDER_TYPES = ("goods_out", "transport")
# MySAE records who created an order as sale.order.origin "MySAE:<uid>".
ORIGIN_RE = re.compile(r"^MySAE:(\d+)$")


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def action_confirm(self):
        # Only orders MySAE places (as the integration user) are limited; SAE
        # staff confirming in Odoo are not. Checked before any other work.
        if self.env.user.has_group(SERVICE_GROUP):
            for order in self:
                order._mysae_check_access(order._mysae_actor())
        return super().action_confirm()

    def _mysae_actor(self):
        """The portal user placing this order.

        MySAE passes context mysae_actor_uid (needed when someone places a
        colleague's draft); without it the order's creator, from the origin
        token, is the one checked.
        """
        self.ensure_one()
        uid = self.env.context.get("mysae_actor_uid")
        if not uid:
            match = ORIGIN_RE.match(self.origin or "")
            uid = match and int(match.group(1))
        if type(uid) is not int or uid <= 0:
            return self.env["res.users"]
        # sudo: identify the portal user only.
        return self.env["res.users"].sudo().with_context(active_test=False).browse(uid).exists()

    def _mysae_ordered_products(self):
        """The client's own items on this order (SAE service products excluded)."""
        self.ensure_one()
        # sudo: reading this order's lines, moves and transport items only.
        order = self.sudo()
        products = (
            order.order_line.product_id
            | order.picking_ids.move_ids.product_id
            | order.product_line_ids.product_id
        )
        return products.filtered(lambda p: p.goods_owner_customer_id == order.partner_id.commercial_partner_id)

    def _mysae_check_access(self, actor):
        """Refuse the order if it holds items outside the actor's access groups."""
        self.ensure_one()
        if not actor or self.order_type not in LIMITED_ORDER_TYPES:
            return
        # sudo: compare the actor's client with the order's.
        if actor.sudo().partner_id.parent_id != self.sudo().partner_id.commercial_partner_id:
            raise UserError(_("This order belongs to a different client."))
        allowed = self.env["mysae.access.group"]._allowed_products(actor)
        if allowed is None:
            return
        refused = self._mysae_ordered_products() - allowed
        if refused:
            names = ", ".join(refused.mapped("display_name"))
            raise UserError(_(
                "%(items)s isn't in your access groups, so this order can't be placed. "
                "Remove it, or ask someone allowed to order it.",
                items=names,
            ) if len(refused) == 1 else _(
                "%(items)s aren't in your access groups, so this order can't be placed. "
                "Remove them, or ask someone allowed to order them.",
                items=names,
            ))
