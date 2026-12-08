from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests.common import TransactionCase, tagged

from ..models.mysae_service import CLIENT_ADMIN_GROUP, SERVICE_GROUP


@tagged("post_install", "-at_install")
class TestMysaeService(TransactionCase):
    """Proposal 004 (SEC-3): the mysae.service methods and the group's rules."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        portal = cls.env.ref("base.group_portal")
        client_admin = cls.env.ref(CLIENT_ADMIN_GROUP)

        cls.client, cls.other_client = cls.env["res.partner"].create([
            {"name": "MySAE Test Client", "is_company": True},
            {"name": "MySAE Other Client", "is_company": True},
        ])
        cls.warehouse = cls.env["stock.warehouse"].create({
            "name": "MySAE Test WH", "code": "MSTW",
            "commercial_partner_id": cls.client.id, "company_id": cls.company.id,
        })

        def portal_user(login, client, admin=False):
            groups = portal | client_admin if admin else portal
            partner = cls.env["res.partner"].create({
                "name": login, "email": login, "parent_id": client.id, "type": "contact",
            })
            return Users.create({
                "login": login, "partner_id": partner.id,
                "groups_id": [Command.set(groups.ids)],
                "company_id": cls.company.id, "company_ids": [Command.set([cls.company.id])],
            })

        cls.admin = portal_user("admin@mysae.test", cls.client, admin=True)
        cls.member = portal_user("member@mysae.test", cls.client)
        cls.other_admin = portal_user("admin@other.test", cls.other_client, admin=True)

        cls.service = Users.create({
            "name": "MySAE Integration", "login": "mysae-integration-test",
            "groups_id": [Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref(SERVICE_GROUP).id,
            ])],
            "company_id": cls.company.id, "company_ids": [Command.set([cls.company.id])],
        })
        cls.staff = Users.create({
            "name": "MySAE Staff", "login": "mysae-staff-test",
            "groups_id": [Command.set([cls.env.ref("sales_team.group_sale_manager").id])],
            "company_id": cls.company.id, "company_ids": [Command.set([cls.company.id])],
        })
        cls.svc = cls.env["mysae.service"].with_user(cls.service)

    # ---- 1. callers -----------------------------------------------------

    def test_only_service_group_may_call(self):
        for user in (self.staff, self.member):
            svc = self.env["mysae.service"].with_user(user)
            calls = (
                lambda: svc.invite_portal_user(self.admin.id, "X", "x@mysae.test"),
                lambda: svc.set_portal_user_active(self.admin.id, self.member.id, False),
                lambda: svc.prepare_portal_signup(self.member.id, "reset"),
                lambda: svc.complete_portal_signup(self.member.id, "", "", "pw"),
            )
            for call in calls:
                with self.assertRaises(AccessError):
                    call()

    # ---- 2/3. invite ------------------------------------------------------

    def test_invite_creates_plain_portal_user(self):
        res = self.svc.invite_portal_user(self.admin.id, "New Person", "New@MySAE.test")
        self.assertTrue(res["ok"], res)
        user = self.env["res.users"].browse(res["user_id"])
        template = self.env.ref("base.template_portal_user_id").with_context(active_test=False)
        self.assertTrue(user.share)
        self.assertEqual(user.login, "new@mysae.test")
        self.assertEqual(user.groups_id, template.groups_id)
        self.assertFalse(user.has_group(CLIENT_ADMIN_GROUP))
        self.assertEqual(user.company_id, self.company)
        self.assertEqual(user.partner_id.parent_id, self.client)
        self.assertEqual(user.with_company(self.company).property_warehouse_id, self.warehouse)
        self.assertEqual(res["warehouse_id"], self.warehouse.id)
        self.assertIn("Invited", user.partner_id.message_ids[:1].body)

    def test_invite_refuses_bad_actors(self):
        for actor in (self.member, self.staff, self.service):
            with self.assertRaises(AccessError):
                self.svc.invite_portal_user(actor.id, "X", "x@mysae.test")
        self.admin.active = False
        with self.assertRaises(AccessError):
            self.svc.invite_portal_user(self.admin.id, "X", "x@mysae.test")

    def test_invite_existing_logins(self):
        res = self.svc.invite_portal_user(self.admin.id, "M", "MEMBER@mysae.test")
        self.assertEqual(res, {"ok": False, "error": "exists_here"})
        res = self.svc.invite_portal_user(self.admin.id, "O", "admin@other.test")
        self.assertEqual(res, {"ok": False, "error": "login_taken"})
        res = self.svc.invite_portal_user(self.admin.id, "S", "mysae-staff-test")
        self.assertEqual(res, {"ok": False, "error": "invalid"})  # not an email
        self.assertEqual(self.svc.invite_portal_user(self.admin.id, "", "a@b.test"),
                         {"ok": False, "error": "invalid"})

    def test_invite_contact_with_login(self):
        self.member.partner_id.email = "shared@mysae.test"
        res = self.svc.invite_portal_user(self.admin.id, "Shared", "shared@mysae.test")
        self.assertEqual(res, {"ok": False, "error": "contact_has_login"})

    def test_invite_reuses_free_contact(self):
        contact = self.env["res.partner"].create({
            "name": "Free", "email": "free@mysae.test", "parent_id": self.client.id, "type": "contact",
        })
        res = self.svc.invite_portal_user(self.admin.id, "Free", "free@mysae.test")
        self.assertEqual(res["partner_id"], contact.id)

    def test_invite_refuses_internal_template(self):
        template = self.env.ref("base.template_portal_user_id").with_context(active_test=False)
        template.groups_id = [
            Command.unlink(self.env.ref("base.group_portal").id),
            Command.link(self.env.ref("base.group_user").id),
        ]
        users = self.env["res.users"].with_context(active_test=False).search_count([])
        partners = self.env["res.partner"].with_context(active_test=False).search_count([])
        with self.assertRaises(UserError):
            self.svc.invite_portal_user(self.admin.id, "Drift", "drift@mysae.test")
        self.assertEqual(self.env["res.users"].with_context(active_test=False).search_count([]), users)
        self.assertEqual(self.env["res.partner"].with_context(active_test=False).search_count([]), partners)

    # ---- 4. activate / deactivate -----------------------------------------

    def test_set_active_errors(self):
        call = self.svc.set_portal_user_active
        self.assertEqual(call(self.admin.id, self.admin.id, False)["error"], "self")
        self.assertEqual(call(self.admin.id, self.other_admin.id, False)["error"], "not_found")
        self.assertEqual(call(self.admin.id, self.staff.id, False)["error"], "not_found")
        self.assertEqual(call(self.admin.id, self.member.id, "no")["error"], "invalid")
        with self.assertRaises(AccessError):
            call(self.member.id, self.admin.id, False)

    def test_admin_may_deactivate_other_admin(self):
        # The acting admin is always an active admin of the client, so the
        # last_admin guard can't be reached through this method; it stays as
        # a backstop. Deactivating another admin works.
        self.member.groups_id = [Command.link(self.env.ref(CLIENT_ADMIN_GROUP).id)]
        res = self.svc.set_portal_user_active(self.admin.id, self.member.id, False)
        self.assertTrue(res["ok"] and res["changed"])

    def test_deactivate_and_reactivate(self):
        res = self.svc.set_portal_user_active(self.admin.id, self.member.id, False)
        self.assertTrue(res["ok"] and res["changed"])
        self.assertFalse(self.member.active)
        self.assertIn("Deactivated", self.member.partner_id.message_ids[:1].body)
        res = self.svc.set_portal_user_active(self.admin.id, self.member.id, False)
        self.assertFalse(res["changed"])

        self.member.with_company(self.company).property_warehouse_id = False
        res = self.svc.set_portal_user_active(self.admin.id, self.member.id, True)
        self.assertTrue(self.member.active)
        self.assertEqual(res["warehouse_id"], self.warehouse.id)
        self.assertEqual(self.member.with_company(self.company).property_warehouse_id, self.warehouse)

    def test_reactivate_keeps_set_warehouse(self):
        other_wh = self.env["stock.warehouse"].create({
            "name": "MySAE Second WH", "code": "MSW2",
            "commercial_partner_id": self.client.id, "company_id": self.company.id,
        })
        self.member.with_company(self.company).property_warehouse_id = other_wh
        self.member.active = False
        res = self.svc.set_portal_user_active(self.admin.id, self.member.id, True)
        self.assertFalse(res["warehouse_id"])
        self.assertEqual(self.member.with_company(self.company).property_warehouse_id, other_wh)

    # ---- 5. signup / reset ----------------------------------------------

    def test_prepare_refuses_non_portal_or_archived(self):
        self.assertEqual(self.svc.prepare_portal_signup(self.staff.id)["error"], "not_found")
        self.member.active = False
        self.assertEqual(self.svc.prepare_portal_signup(self.member.id)["error"], "not_found")
        self.assertEqual(self.svc.prepare_portal_signup(self.admin.id, "bogus")["error"], "invalid")

    def test_reset_flow(self):
        prep = self.svc.prepare_portal_signup(self.member.id, "reset")
        self.assertTrue(prep["ok"])
        self.assertEqual(self.member.partner_id.signup_type, "reset")
        wd, ld = prep["write_date"], ""
        complete = self.svc.complete_portal_signup
        self.assertEqual(complete(self.member.id, "2000-01-01 00:00:00", ld)["error"], "invalid")
        self.assertEqual(complete(self.member.id, wd, "2000-01-01 00:00:00")["error"], "invalid")
        self.assertEqual(complete(self.staff.id, wd, ld)["error"], "invalid")
        self.assertEqual(complete(self.member.id, wd, ld), {"ok": True})  # check only
        self.assertEqual(complete(self.member.id, wd, ld, "  ")["error"], "invalid")

        self.assertEqual(complete(self.member.id, wd, ld, "N3w-pass-word!"), {"ok": True})
        self.assertFalse(self.member.partner_id.signup_type)
        self.member.with_user(self.member)._check_credentials(
            {"login": self.member.login, "password": "N3w-pass-word!", "type": "password"},
            {"interactive": False},
        )
        self.assertEqual(complete(self.member.id, wd, ld, "again")["error"], "invalid")


    # ---- delivery contacts (proposal 005) --------------------------------

    def _addr(self, name):
        return {"name": name, "street": "1 Test St", "city": "Leeds", "zip": "LS1 1AA"}

    def test_delivery_contact_new_company(self):
        res = self.svc.create_delivery_contact(self._addr("Acme Ltd"), self._addr("John Smith"))
        self.assertTrue(res["ok"])
        child = self.env["res.partner"].browse(res["id"])
        self.assertEqual(child.parent_id.id, res["company_id"])
        self.assertEqual(child.type, "delivery")
        self.assertTrue(child.parent_id.is_company)

    def test_delivery_contact_existing_address_company(self):
        acme = self.env["res.partner"].create({"name": "Acme Ltd", "is_company": True})
        res = self.svc.create_delivery_contact(acme.id, self._addr("Jane Doe"))
        self.assertTrue(res["ok"])
        self.assertEqual(res["company_id"], acme.id)

    def test_delivery_contact_refuses_client_sae_and_customers(self):
        customer = self.env["res.partner"].create({
            "name": "Customer Co", "is_company": True, "customer_rank": 1,
        })
        for company in (self.client.id, self.company.partner_id.id, customer.id, True, 0, "5"):
            res = self.svc.create_delivery_contact(company, self._addr("Jane Doe"))
            self.assertEqual(res, {"ok": False, "error": "bad_company"}, company)

    def test_delivery_contact_whitelist(self):
        with self.assertRaises(UserError):
            self.svc.create_delivery_contact(self._addr("Acme Ltd"), dict(self._addr("X"), user_ids=[1]))
        with self.assertRaises(UserError):
            self.svc.create_delivery_contact(self._addr("Acme Ltd"), {"name": " "})

    def test_delivery_contact_only_service_group(self):
        for user in (self.staff, self.member):
            with self.assertRaises(AccessError):
                self.env["mysae.service"].with_user(user).create_delivery_contact(
                    self._addr("Acme Ltd"), self._addr("John Smith"))

    def test_service_still_cannot_write_partners(self):
        acme = self.env["res.partner"].create({"name": "Acme Ltd", "is_company": True})
        with self.assertRaises(AccessError):
            acme.with_user(self.service).write({"name": "Hacked"})


@tagged("post_install", "-at_install")
class TestMysaeRules(TransactionCase):
    """Record rules: delete only draft orders' records, write only client products."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env["res.users"].with_context(no_reset_password=True).create({
            "name": "MySAE Integration", "login": "mysae-integration-rules",
            "groups_id": [Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref(SERVICE_GROUP).id,
            ])],
        })
        cls.client = cls.env["res.partner"].create({"name": "Rules Client", "is_company": True})
        cls.client_categ = cls.env["product.category"].create({
            "name": "Rules Client Goods", "customer_id": cls.client.id,
        })
        cls.sae_categ = cls.env["product.category"].create({"name": "Rules SAE Services"})
        cls.client_product = cls.env["product.template"].create({
            "name": "Client Widget", "categ_id": cls.client_categ.id, "list_price": 1.0,
        })
        cls.sae_product = cls.env["product.template"].create({
            "name": "SAE Pallet", "categ_id": cls.sae_categ.id, "type": "service", "list_price": 25.0,
        })
        cls.picking_type = cls.env.ref("stock.picking_type_out")

    def _order(self, state):
        order = self.env["sale.order"].create({"partner_id": self.client.id})
        line = self.env["sale.order.line"].create({
            "order_id": order.id, "name": "Transport", "product_uom_qty": 1.0, "price_unit": 0.0,
        })
        leg = self.env["sale.transport.leg"].create({"order_line_id": line.id, "sequence": 1})
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.picking_type.id, "partner_id": self.client.id,
            "sale_id": order.id,
        })
        if state != "draft":
            order.state = state
            picking.state = "assigned"
        return order, leg, picking

    def test_client_product_value_writable(self):
        self.client_product.with_user(self.service).write({"list_price": 42.0, "weight": 1.5})
        self.assertEqual(self.client_product.list_price, 42.0)

    def test_sae_product_not_writable(self):
        with self.assertRaises(AccessError):
            self.sae_product.with_user(self.service).write({"list_price": 0.0})
        with self.assertRaises(AccessError):
            self.sae_product.product_variant_id.with_user(self.service).write({"weight": 9.0})

    def test_confirmed_order_records_not_deletable(self):
        order, leg, picking = self._order("sale")
        for record in (leg, picking):
            with self.assertRaises(AccessError):
                record.with_user(self.service).unlink()
        # Odoo itself refuses (UserError); AccessError subclasses it.
        with self.assertRaises(UserError):
            order.with_user(self.service).unlink()

    def test_draft_order_records_deletable(self):
        order, leg, picking = self._order("draft")
        leg.with_user(self.service).unlink()
        picking.with_user(self.service).unlink()
        order.with_user(self.service).unlink()
        self.assertFalse(order.exists())

    def test_draft_picking_without_order_deletable(self):
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.picking_type.id, "partner_id": self.client.id,
        })
        picking.with_user(self.service).unlink()
        self.assertFalse(picking.exists())

    def test_package_level_only_on_open_transfers(self):
        def level(state):
            picking = self.env["stock.picking"].create({
                "picking_type_id": self.picking_type.id, "partner_id": self.client.id,
            })
            package = self.env["stock.quant.package"].create({"name": "MySAE PKG %s" % state})
            lvl = self.env["stock.package_level"].create({
                "package_id": package.id, "picking_id": picking.id,
                "location_dest_id": picking.location_dest_id.id,
                "company_id": picking.company_id.id,
            })
            picking.state = state
            return lvl

        done = level("done")
        with self.assertRaises(AccessError):
            done.with_user(self.service).unlink()
        with self.assertRaises(AccessError):
            done.with_user(self.service).write({"is_done": False})
        open_level = level("assigned")
        open_level.with_user(self.service).unlink()
        self.assertFalse(open_level.exists())
