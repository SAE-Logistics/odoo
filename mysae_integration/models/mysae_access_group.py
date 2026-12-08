from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

CLIENT_ADMIN_GROUP = "sale_goods_order.group_portal_client_admin"


class MysaeAccessGroup(models.Model):
    """A client's named list of items that some of its MySAE users are limited to.

    Rules (agreed with SAE, proposal "Limiting What Portal Users Can Order"):
    a user in no group has no limit; a user in groups may order only items in
    at least one of them; client admins are never limited. Client admins manage
    groups in MySAE through mysae.service; SAE staff can view and change them
    in Odoo when a client asks for help.
    """

    _name = "mysae.access.group"
    _description = "MySAE Access Group"
    _order = "client_id, name, id"

    name = fields.Char(required=True)
    client_id = fields.Many2one(
        "res.partner", string="Client", required=True, index=True, ondelete="cascade",
        domain=[("is_company", "=", True), ("parent_id", "=", False)],
    )
    product_ids = fields.Many2many(
        "product.product", "mysae_access_group_product_rel", "group_id", "product_id",
        string="Items",
        domain="[('goods_owner_customer_id', '=', client_id)]",
    )
    user_ids = fields.Many2many(
        "res.users", "mysae_access_group_user_rel", "group_id", "user_id",
        string="Users",
        domain="[('share', '=', True), ('partner_id.parent_id', '=', client_id)]",
        context={"active_test": False},
    )

    _sql_constraints = [
        ("name_client_uniq", "unique(client_id, name)",
         "A client already has an access group with this name."),
    ]

    def write(self, vals):
        if "client_id" in vals and any(g.client_id.id != vals["client_id"] for g in self):
            raise UserError(_("An access group's client can't be changed."))
        return super().write(vals)

    @api.constrains("client_id", "product_ids", "user_ids")
    def _check_same_client(self):
        # sudo: ownership checks only; the caller may not read every user.
        for group in self.sudo():
            client = group.client_id
            if client.parent_id or not client.is_company:
                raise ValidationError(_("An access group must belong to a client company."))
            foreign = group.product_ids.filtered(lambda p: p.goods_owner_customer_id != client)
            if foreign:
                raise ValidationError(_(
                    "Access group %(group)s can only hold %(client)s's items, not: %(items)s",
                    group=group.name, client=client.name,
                    items=", ".join(foreign.mapped("display_name")),
                ))
            foreign = group.user_ids.filtered(
                lambda u: not u.share or u.partner_id.parent_id != client
            )
            if foreign:
                raise ValidationError(_(
                    "Access group %(group)s can only hold %(client)s's portal users, not: %(users)s",
                    group=group.name, client=client.name,
                    users=", ".join(foreign.mapped("name")),
                ))

    # ---- the one rule everything else uses ----------------------------------

    @api.model
    def _allowed_products(self, user):
        """Items `user` may order: None means no limit, else a product.product set.

        Client admins and users in no group have no limit. Only groups of the
        user's own client count, so a stale membership can't widen access.
        """
        # sudo: membership lookup for one known user.
        user = user.sudo()
        client = user.partner_id.parent_id
        if not client or user.has_group(CLIENT_ADMIN_GROUP):
            return None
        groups = self.sudo().search([("user_ids", "in", user.ids), ("client_id", "=", client.id)])
        if not groups:
            return None
        return groups.product_ids

    @api.model
    def _ungrouped_products(self, client):
        """The client's active items that are in none of its groups."""
        # sudo: listing one client's items for that client's admin.
        Product = self.env["product.product"].sudo()
        grouped = self.sudo().search([("client_id", "=", client.id)]).product_ids
        return Product.search([
            ("goods_owner_customer_id", "=", client.id), ("id", "not in", grouped.ids),
        ])

    def _users_left_unlimited(self, removed_users):
        """Of `removed_users` leaving the groups in self, those with no other group.

        "No group" means "no limit", so these users would gain full access.
        Client admins are ignored: they are never limited anyway.
        """
        result = self.env["res.users"]
        for user in removed_users.sudo():
            if user.has_group(CLIENT_ADMIN_GROUP):
                continue
            others = self.sudo().search_count([
                ("user_ids", "in", user.ids),
                ("client_id", "=", user.partner_id.parent_id.id),
                ("id", "not in", self.ids),
            ])
            if not others:
                result |= user
        return result
