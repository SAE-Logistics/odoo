from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tools import email_normalize

SERVICE_GROUP = "mysae_integration.group_mysae_service"
CLIENT_ADMIN_GROUP = "sale_goods_order.group_portal_client_admin"
PORTAL_TEMPLATE = "base.template_portal_user_id"
SIGNUP_TYPES = ("reset", "signup")
ADDRESS_FIELDS = ("name", "street", "street2", "city", "zip", "country_id", "phone", "email")


def _ilike_exact(value):
    """=ilike pattern that matches value literally (no % or _ wildcards)."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class MysaeService(models.AbstractModel):
    _name = "mysae.service"
    _description = "MySAE portal service methods"

    # ---- guards (not callable over RPC) ---------------------------------

    def _check_service_caller(self):
        if not self.env.user.has_group(SERVICE_GROUP):
            raise AccessError(_("Only the MySAE integration user may call this method."))

    def _users(self):
        # sudo: res.users reads/writes below; inputs are always checked first.
        return self.env["res.users"].sudo().with_context(active_test=False)

    def _portal_user(self, uid):
        if not isinstance(uid, int) or uid <= 0:
            return self._users().browse()
        user = self._users().browse(uid).exists()
        if (
            not user
            or not user.share
            or user.has_group("base.group_user")
            or not user.partner_id.parent_id
        ):
            return self._users().browse()
        return user

    def _client_admin(self, actor_uid):
        actor = self._portal_user(actor_uid)
        if not actor or not actor.active or not actor.has_group(CLIENT_ADMIN_GROUP):
            raise AccessError(_("Not a MySAE client admin."))
        return actor

    def _same_client(self, actor, target):
        return (
            target.partner_id.parent_id == actor.partner_id.parent_id
            and target.company_id == actor.company_id
        )

    def _template_groups(self):
        # sudo: env.ref on res.users needs read; template is archived.
        template = self.env.ref(PORTAL_TEMPLATE, raise_if_not_found=False)
        template = template and template.sudo().with_context(active_test=False)
        if not template or not template.share or template.has_group("base.group_user"):
            raise UserError(_("The portal template user is missing or is not a portal user."))
        return template.groups_id

    def _pick_warehouse(self, actor):
        """Same rule as the portal today: the admin's own Default Warehouse if
        the client owns it, else the client's lowest-id warehouse in the
        user's company."""
        company = actor.company_id
        client = actor.partner_id.parent_id
        own = actor.with_company(company).property_warehouse_id
        if own and own.commercial_partner_id == client and own.company_id == company:
            return own
        # sudo: stock.warehouse search, scoped to this client and company.
        return self.env["stock.warehouse"].sudo().search(
            [("commercial_partner_id", "=", client.id), ("company_id", "=", company.id)],
            order="id asc", limit=1,
        )

    def _note(self, partner, actor, words, warehouse=None):
        body = _("%(words)s via MySAE by %(name)s (%(login)s)",
                 words=words, name=actor.name, login=actor.login)
        if warehouse:
            body += _("; Default Warehouse: %s", warehouse.name)
        # sudo: posting on a contact needs write on res.partner, which the
        # group does not have. Author stays the integration user (sudo keeps uid).
        partner.sudo().message_post(body=body, subtype_xmlid="mail.mt_note")

    # ---- 1. invite --------------------------------------------------------

    @api.model
    def invite_portal_user(self, actor_uid, name, email):
        """Create a plain portal user for the actor's client.

        Returns {"ok": True, "user_id", "partner_id", "login", "warehouse_id"}
        or {"ok": False, "error": "invalid" | "exists_here" | "login_taken"
        | "contact_has_login"}. Sends no email (no_reset_password); the
        portal sends its own invite after prepare_portal_signup.
        """
        self._check_service_caller()
        actor = self._client_admin(actor_uid)
        login = email_normalize(email or "") or ""
        name = (name or "").strip()
        if not login or not name:
            return {"ok": False, "error": "invalid"}

        Users = self._users()
        existing = Users.search([("login", "=ilike", _ilike_exact(login))], limit=1)
        if existing:
            mine = self._portal_user(existing.id) and self._same_client(actor, existing)
            return {"ok": False, "error": "exists_here" if mine else "login_taken"}

        client = actor.partner_id.parent_id
        company = actor.company_id
        # Check the template before anything is created.
        groups = self._template_groups()
        # sudo: contact search/create under the actor's own client only.
        Partner = self.env["res.partner"].sudo().with_context(active_test=False)
        candidates = Partner.search([
            ("parent_id", "=", client.id),
            ("type", "=", "contact"),
            ("email", "=ilike", _ilike_exact(login)),
        ], order="id asc", limit=10)
        partner = candidates.filtered(lambda p: not p.user_ids)[:1]
        if candidates and not partner:
            return {"ok": False, "error": "contact_has_login"}
        if not partner:
            partner = Partner.create({
                "name": name, "email": login, "parent_id": client.id, "type": "contact",
            })

        warehouse = self._pick_warehouse(actor)
        # sudo (via _users): res.users create. Groups pinned to the template,
        # company pinned to the actor's.
        user = Users.with_company(company).with_context(no_reset_password=True).create({
            "login": login,
            "partner_id": partner.id,
            "groups_id": [Command.set(groups.ids)],
            "company_id": company.id,
            "company_ids": [Command.set([company.id])],
        })
        if warehouse:
            user.with_company(company).property_warehouse_id = warehouse

        if (
            not user.share
            or user.has_group("base.group_user")
            or user.groups_id != groups
            or user.partner_id != partner
        ):
            raise UserError(_("New user is not a plain portal user."))  # rolls back everything

        self._note(partner, actor, _("Invited"), warehouse)
        return {
            "ok": True, "user_id": user.id, "partner_id": partner.id,
            "login": user.login, "warehouse_id": warehouse.id or False,
        }

    # ---- 2. activate / deactivate ----------------------------------------

    @api.model
    def set_portal_user_active(self, actor_uid, target_uid, active):
        """Deactivate or reactivate a portal user of the actor's client.

        Returns {"ok": True, "user_id", "partner_id", "changed", "warehouse_id"}
        or {"ok": False, "error": "invalid" | "self" | "not_found" | "last_admin"}.
        Reactivate fills an empty Default Warehouse.
        """
        self._check_service_caller()
        actor = self._client_admin(actor_uid)
        if not isinstance(active, bool):
            return {"ok": False, "error": "invalid"}
        if target_uid == actor.id:
            return {"ok": False, "error": "self"}
        target = self._portal_user(target_uid)
        if not target or not self._same_client(actor, target):
            return {"ok": False, "error": "not_found"}
        result = {"ok": True, "user_id": target.id, "partner_id": target.partner_id.id,
                  "changed": False, "warehouse_id": False}
        if target.active == active:
            return result

        if not active and target.has_group(CLIENT_ADMIN_GROUP):
            admin_group = self.env.ref(CLIENT_ADMIN_GROUP)
            others = self._users().search_count([
                ("id", "!=", target.id),
                ("active", "=", True),
                ("share", "=", True),
                ("partner_id.parent_id", "=", actor.partner_id.parent_id.id),
                ("groups_id", "in", admin_group.ids),
            ])
            if not others:
                return {"ok": False, "error": "last_admin"}

        # sudo (via _users): the only res.users write besides invite.
        target.active = active
        warehouse = None
        if active:
            scoped = target.with_company(target.company_id)
            if not scoped.property_warehouse_id:
                warehouse = self._pick_warehouse(actor)
                if warehouse:
                    scoped.property_warehouse_id = warehouse
        self._note(target.partner_id, actor, _("Reactivated") if active else _("Deactivated"), warehouse)
        result.update(changed=True, warehouse_id=warehouse.id if warehouse else False)
        return result

    # ---- 3. prepare signup / reset ---------------------------------------

    @api.model
    def prepare_portal_signup(self, target_uid, signup_type="reset"):
        """Mark an active portal user's contact as having a pending reset or
        signup (writes res.partner.signup_type; Odoo sends nothing).

        Returns {"ok": True, "partner_id", "write_date"} (write_date as Odoo's
        "YYYY-MM-DD HH:MM:SS" string; the portal binds its token to it) or
        {"ok": False, "error": "invalid" | "not_found"}. No actor: forgot-password
        is unauthenticated. The portal resolves the target from the login.
        """
        self._check_service_caller()
        if signup_type not in SIGNUP_TYPES:
            return {"ok": False, "error": "invalid"}
        target = self._portal_user(target_uid)
        if not target or not target.active:
            return {"ok": False, "error": "not_found"}
        partner = target.partner_id  # sudo, from _users()
        partner.signup_prepare(signup_type=signup_type)
        partner.flush_recordset(["signup_type"])
        return {"ok": True, "partner_id": partner.id,
                "write_date": fields.Datetime.to_string(partner.write_date)}

    # ---- 4. check / complete signup (found while writing this proposal) ---

    @api.model
    def complete_portal_signup(self, target_uid, partner_write_date, login_date, password=None):
        """Check, and if password is given complete, a portal-minted reset or
        invite link.

        Valid when the target is an active portal user, its contact still has
        signup_type set, the contact's write_date equals partner_write_date,
        and its last login_date equals login_date ("" for never). With a
        password: sets it and clears signup_type in one transaction.
        Returns {"ok": True} or {"ok": False, "error": "invalid"}.
        """
        self._check_service_caller()
        target = self._portal_user(target_uid)
        if not target or not target.active:
            return {"ok": False, "error": "invalid"}
        partner = target.partner_id  # sudo, from _users()
        if (
            partner.signup_type not in SIGNUP_TYPES
            or fields.Datetime.to_string(partner.write_date) != partner_write_date
            or (fields.Datetime.to_string(target.login_date) if target.login_date else "") != login_date
        ):
            return {"ok": False, "error": "invalid"}
        if password is None:
            return {"ok": True}
        if not isinstance(password, str) or not password.strip():
            return {"ok": False, "error": "invalid"}
        target.password = password  # sudo (via _users): hashes through the inverse
        partner.signup_cancel()
        return {"ok": True}

    # ---- delivery contacts (proposal 005, G2) ----------------------------

    def _address_vals(self, vals):
        if (
            not isinstance(vals, dict)
            or set(vals) - set(ADDRESS_FIELDS)
            or not isinstance(vals.get("name"), str)
            or not vals["name"].strip()
        ):
            raise UserError(_("Invalid address."))
        return dict(vals)

    def _address_company_ok(self, parent):
        """An address-only company: never a client, SAE itself or a customer.

        Delivery and collection addresses are not tied to clients (SAE-Odoo
        PR #33), so a client's own company can't be the parent.
        """
        return bool(
            parent
            and parent.active
            and parent.is_company
            and not parent.parent_id
            and not parent.customer_rank
            # sudo: existence checks only.
            and not self.env["res.company"].sudo().search_count([("partner_id", "=", parent.id)])
            and not self._users().search_count([("partner_id.commercial_partner_id", "=", parent.id)])
        )

    @api.model
    def create_delivery_contact(self, company, contact):
        """Create a delivery contact under the recipient's company.

        company: id of an existing address-only company contact, or a dict of
        address fields for a new one (created here, in the same transaction,
        so a failure leaves no orphan company).
        contact: dict of address fields for the delivery contact.

        res.partner create with a parent_id copies the parent's commercial
        fields onto the new contact with a write, and the service group has
        no res.partner write, so only that create runs as sudo.
        Returns {"ok": True, "company_id": id, "id": id} or
        {"ok": False, "error": "bad_company"}.
        """
        self._check_service_caller()
        Partner = self.env["res.partner"]
        if isinstance(company, dict):
            vals = self._address_vals(company)
            vals.update(is_company=True, parent_id=False)
            parent = Partner.create(vals)  # plain create: the group has create
        elif type(company) is int and company > 0:
            # Read as the integration user, so the res.partner record rules apply.
            parent = Partner.browse(company).exists()
            if not self._address_company_ok(parent):
                return {"ok": False, "error": "bad_company"}
        else:
            return {"ok": False, "error": "bad_company"}
        vals = self._address_vals(contact)
        vals.update(parent_id=parent.id, type="delivery", is_company=False)
        # sudo: only for the commercial-field sync write on this new contact.
        child = Partner.sudo().create(vals)
        return {"ok": True, "company_id": parent.id, "id": child.id}

    # ---- access groups (limiting what portal users can order) -------------

    def _client_groups(self, actor):
        # Plain search as the integration user (it has full access to the
        # model); scoped to the actor's own client.
        return self.env["mysae.access.group"].search([("client_id", "=", actor.partner_id.parent_id.id)])

    def _client_ids(self, actor, product_ids, user_ids):
        """Validate id lists against the actor's client; None if any is foreign."""
        client = actor.partner_id.parent_id
        if not all(type(i) is int and i > 0 for i in list(product_ids) + list(user_ids)):
            return None
        # sudo: existence and ownership checks only.
        products = self.env["product.product"].sudo().browse(product_ids).exists()
        users = self._users().browse(user_ids).exists()
        if (
            len(products) != len(set(product_ids))
            or len(users) != len(set(user_ids))
            or any(p.goods_owner_customer_id != client for p in products)
            or any(not self._portal_user(u.id) or not self._same_client(actor, u) for u in users)
        ):
            return None
        return products, users

    @staticmethod
    def _group_dict(group):
        return {"id": group.id, "name": group.name,
                "product_ids": group.product_ids.ids, "user_ids": group.user_ids.ids}

    @api.model
    def get_access_groups(self, actor_uid):
        """The actor's client's access groups, for the client admin's groups page.

        Returns {"ok": True, "groups": [{"id", "name", "product_ids",
        "user_ids"}], "ungrouped_product_ids": [...]}.
        """
        self._check_service_caller()
        actor = self._client_admin(actor_uid)
        groups = self._client_groups(actor)
        ungrouped = self.env["mysae.access.group"]._ungrouped_products(actor.partner_id.parent_id)
        return {"ok": True, "groups": [self._group_dict(g) for g in groups],
                "ungrouped_product_ids": ungrouped.ids}

    @api.model
    def save_access_group(self, actor_uid, group_id, name, product_ids, user_ids, confirm=False):
        """Create (group_id falsy) or replace an access group of the actor's client.

        product_ids and user_ids are the full new lists. If the change would
        leave a user in no group (which means no limit) and confirm is not
        True, nothing is saved and {"ok": False, "error": "would_unlimit",
        "user_ids": [...]} is returned so MySAE can warn first.
        Other errors: "invalid", "not_found", "name_taken".
        """
        self._check_service_caller()
        actor = self._client_admin(actor_uid)
        name = (name or "").strip() if isinstance(name, str) else ""
        if not name or not isinstance(product_ids, list) or not isinstance(user_ids, list):
            return {"ok": False, "error": "invalid"}
        checked = self._client_ids(actor, product_ids, user_ids)
        if checked is None:
            return {"ok": False, "error": "invalid"}
        products, users = checked

        Group = self.env["mysae.access.group"]
        group = Group.browse()
        if group_id:
            if type(group_id) is not int:
                return {"ok": False, "error": "invalid"}
            group = self._client_groups(actor).filtered(lambda g: g.id == group_id)
            if not group:
                return {"ok": False, "error": "not_found"}
        if Group.search_count([("client_id", "=", actor.partner_id.parent_id.id),
                               ("name", "=ilike", _ilike_exact(name)), ("id", "!=", group.id)]):
            return {"ok": False, "error": "name_taken"}

        if group and confirm is not True:
            unlimited = group._users_left_unlimited(group.user_ids - users)
            if unlimited:
                return {"ok": False, "error": "would_unlimit", "user_ids": unlimited.ids}

        vals = {"name": name, "product_ids": [Command.set(products.ids)],
                "user_ids": [Command.set(users.ids)]}
        if group:
            group.write(vals)
            words = _("Access group %s changed", name)
        else:
            group = Group.create(dict(vals, client_id=actor.partner_id.parent_id.id))
            words = _("Access group %s created", name)
        self._note(actor.partner_id.parent_id, actor, words)
        return {"ok": True, "group": self._group_dict(group)}

    @api.model
    def delete_access_group(self, actor_uid, group_id, confirm=False):
        """Delete an access group of the actor's client.

        Same "would_unlimit" warning as save_access_group. Errors: "not_found".
        """
        self._check_service_caller()
        actor = self._client_admin(actor_uid)
        group = self._client_groups(actor).filtered(lambda g: g.id == group_id)
        if type(group_id) is not int or not group:
            return {"ok": False, "error": "not_found"}
        if confirm is not True:
            unlimited = group._users_left_unlimited(group.user_ids)
            if unlimited:
                return {"ok": False, "error": "would_unlimit", "user_ids": unlimited.ids}
        name = group.name
        group.unlink()
        self._note(actor.partner_id.parent_id, actor, _("Access group %s deleted", name))
        return {"ok": True}

    @api.model
    def get_allowed_products(self, actor_uid):
        """What a portal user may order, for the stock page, search and copies.

        Returns {"ok": True, "limited": False} or {"ok": True, "limited": True,
        "product_ids": [...]}. Placing the order is checked again in Odoo
        (sale.order.action_confirm), so this only shapes what MySAE shows.
        """
        self._check_service_caller()
        actor = self._portal_user(actor_uid)
        if not actor or not actor.active:
            return {"ok": False, "error": "not_found"}
        allowed = self.env["mysae.access.group"]._allowed_products(actor)
        if allowed is None:
            return {"ok": True, "limited": False}
        client = actor.partner_id.parent_id
        return {"ok": True, "limited": True,
                "product_ids": allowed.filtered(lambda p: p.goods_owner_customer_id == client).ids}
