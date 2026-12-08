from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests.common import TransactionCase, tagged

from ..models.mysae_service import CLIENT_ADMIN_GROUP, SERVICE_GROUP


@tagged("post_install", "-at_install")
class TestAccessGroups(TransactionCase):
    """Access groups: the doc's examples 1-3, client separation, warnings."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Users = cls.env["res.users"].with_context(no_reset_password=True)
        portal = cls.env.ref("base.group_portal")
        client_admin = cls.env.ref(CLIENT_ADMIN_GROUP)

        cls.client, cls.other_client = cls.env["res.partner"].create([
            {"name": "AG Test Client", "is_company": True},
            {"name": "AG Other Client", "is_company": True},
        ])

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

        cls.sam = portal_user("sam@ag.test", cls.client, admin=True)
        cls.jo = portal_user("jo@ag.test", cls.client)
        cls.priya = portal_user("priya@ag.test", cls.client)
        cls.tom = portal_user("tom@ag.test", cls.client)
        cls.lee = portal_user("lee@ag.test", cls.client)
        cls.outsider = portal_user("x@other.test", cls.other_client)

        categ, other_categ = cls.env["product.category"].create([
            {"name": "AG Client Items", "customer_id": cls.client.id},
            {"name": "AG Other Items", "customer_id": cls.other_client.id},
        ])
        Product = cls.env["product.product"]
        names = ["Brochures", "Banner stands", "Branded pens", "Product samples", "Lab kits", "Lanyards"]
        products = Product.create([{"name": n, "type": "consu", "categ_id": categ.id} for n in names])
        (cls.brochures, cls.banners, cls.pens, cls.samples, cls.labkits, cls.lanyards) = products
        cls.foreign_item = Product.create({"name": "Other's item", "type": "consu", "categ_id": other_categ.id})
        cls.service_product = Product.create({"name": "Pick fee", "type": "service"})

        cls.service = Users.create({
            "name": "AG Integration", "login": "ag-integration-test",
            "groups_id": [Command.set([
                cls.env.ref("base.group_user").id, cls.env.ref(SERVICE_GROUP).id,
            ])],
            "company_id": cls.company.id, "company_ids": [Command.set([cls.company.id])],
        })
        cls.svc = cls.env["mysae.service"].with_user(cls.service)

        Group = cls.env["mysae.access.group"]
        cls.marketing = Group.create({
            "name": "Marketing", "client_id": cls.client.id,
            "product_ids": [Command.set((cls.brochures | cls.banners | cls.pens).ids)],
            "user_ids": [Command.set((cls.priya | cls.lee).ids)],
        })
        cls.sales = Group.create({
            "name": "Sales", "client_id": cls.client.id,
            "product_ids": [Command.set((cls.samples | cls.pens).ids)],
            "user_ids": [Command.set((cls.tom | cls.lee).ids)],
        })
        cls.goods_out = cls.env["sale.order.template"].create({"name": "AG Goods Out", "order_type": "goods_out"})
        cls.goods_in = cls.env["sale.order.template"].create({"name": "AG Goods In", "order_type": "goods_in"})

    def allowed(self, user):
        return self.env["mysae.access.group"]._allowed_products(user)

    def order(self, creator, products, template=None):
        return self.env["sale.order"].create({
            "partner_id": self.client.id,
            "partner_invoice_id": self.client.id,
            "partner_shipping_id": self.client.id,
            "collection_address_id": self.client.id,
            "sale_order_template_id": (template or self.goods_out).id,
            "origin": f"MySAE:{creator.id}",
            "order_line": [Command.create({"product_id": p.id, "product_uom_qty": 1}) for p in products],
        })

    # ---- Example 1: who can order what --------------------------------------

    def test_example_1_who_can_order_what(self):
        self.assertIsNone(self.allowed(self.sam))
        self.assertIsNone(self.allowed(self.jo))
        self.assertEqual(self.allowed(self.priya), self.brochures | self.banners | self.pens)
        self.assertEqual(self.allowed(self.tom), self.samples | self.pens)
        self.assertEqual(self.allowed(self.lee), self.brochures | self.banners | self.samples | self.pens)

    def test_client_admin_in_a_group_still_unlimited(self):
        self.marketing.user_ids = [Command.link(self.sam.id)]
        self.assertIsNone(self.allowed(self.sam))

    def test_get_allowed_products(self):
        self.assertEqual(self.svc.get_allowed_products(self.jo.id), {"ok": True, "limited": False})
        res = self.svc.get_allowed_products(self.tom.id)
        self.assertTrue(res["limited"])
        self.assertCountEqual(res["product_ids"], (self.samples | self.pens).ids)

    # ---- Example 2: new stock -----------------------------------------------

    def test_example_2_new_items_listed_until_grouped(self):
        res = self.svc.get_access_groups(self.sam.id)
        self.assertIn(self.lanyards.id, res["ungrouped_product_ids"])
        self.assertIn(self.labkits.id, res["ungrouped_product_ids"])
        self.assertNotIn(self.foreign_item.id, res["ungrouped_product_ids"])
        self.assertNotIn(self.lanyards, self.allowed(self.priya))

        res = self.svc.save_access_group(
            self.sam.id, self.marketing.id, "Marketing",
            (self.marketing.product_ids | self.lanyards).ids, self.marketing.user_ids.ids,
        )
        self.assertTrue(res["ok"], res)
        self.assertIn(self.lanyards, self.allowed(self.priya))
        self.assertIn(self.lanyards, self.allowed(self.lee))
        self.assertNotIn(self.lanyards, self.allowed(self.tom))
        self.assertNotIn(self.lanyards.id, self.svc.get_access_groups(self.sam.id)["ungrouped_product_ids"])

    # ---- Example 3 and placing orders ---------------------------------------

    def test_example_3_colleague_draft_refused(self):
        draft = self.order(self.jo, self.brochures | self.labkits)
        with self.assertRaisesRegex(UserError, "Lab kits"):
            draft.with_user(self.service).with_context(mysae_actor_uid=self.priya.id).action_confirm()
        # Jo (no limit) may place it as it is; Priya may once Lab kits is gone.
        draft._mysae_check_access(self.jo)
        draft.order_line.filtered(lambda l: l.product_id == self.labkits).unlink()
        draft._mysae_check_access(self.priya)

    def test_creator_from_origin_when_no_actor_given(self):
        draft = self.order(self.tom, self.brochures)
        with self.assertRaisesRegex(UserError, "Brochures"):
            draft.with_user(self.service).action_confirm()

    def test_service_lines_and_goods_in_not_limited(self):
        self.order(self.tom, self.pens | self.service_product)._mysae_check_access(self.tom)
        self.order(self.tom, self.labkits, self.goods_in)._mysae_check_access(self.tom)

    def test_actor_from_other_client_refused(self):
        draft = self.order(self.jo, self.pens)
        with self.assertRaisesRegex(UserError, "different client"):
            draft._mysae_check_access(self.outsider)

    # ---- clients stay separate ----------------------------------------------

    def test_group_refuses_other_clients_items_and_users(self):
        with self.assertRaises(ValidationError):
            self.marketing.product_ids = [Command.link(self.foreign_item.id)]
        with self.assertRaises(ValidationError):
            self.marketing.user_ids = [Command.link(self.outsider.id)]

    def test_client_cannot_be_changed(self):
        with self.assertRaises(UserError):
            self.marketing.client_id = self.other_client

    def test_service_refuses_foreign_ids(self):
        for products, users in (
            (self.foreign_item.ids, []),
            ([], self.outsider.ids),
            ([999999999], []),
        ):
            res = self.svc.save_access_group(self.sam.id, False, "New", products, users)
            self.assertEqual(res, {"ok": False, "error": "invalid"})

    def test_other_clients_group_not_found(self):
        other = self.env["mysae.access.group"].create({"name": "Theirs", "client_id": self.other_client.id})
        self.assertEqual(self.svc.delete_access_group(self.sam.id, other.id)["error"], "not_found")
        res = self.svc.save_access_group(self.sam.id, other.id, "Mine", [], [])
        self.assertEqual(res["error"], "not_found")
        self.assertNotIn(other.id, [g["id"] for g in self.svc.get_access_groups(self.sam.id)["groups"]])

    def test_only_client_admins_manage_groups(self):
        with self.assertRaises(AccessError):
            self.svc.get_access_groups(self.jo.id)
        with self.assertRaises(AccessError):
            self.svc.save_access_group(self.priya.id, False, "Mine", [], [])
        with self.assertRaises(AccessError):
            self.env["mysae.service"].with_user(self.sam).get_allowed_products(self.sam.id)

    # ---- the "no group means no limit" warning ------------------------------

    def test_warn_before_leaving_user_with_no_group(self):
        # Priya's only group is Marketing; Lee is also in Sales.
        res = self.svc.save_access_group(
            self.sam.id, self.marketing.id, "Marketing", self.marketing.product_ids.ids, [],
        )
        self.assertEqual(res, {"ok": False, "error": "would_unlimit", "user_ids": self.priya.ids})
        self.assertIn(self.priya, self.marketing.user_ids)

        res = self.svc.save_access_group(
            self.sam.id, self.marketing.id, "Marketing", self.marketing.product_ids.ids, [], confirm=True,
        )
        self.assertTrue(res["ok"])
        self.assertIsNone(self.allowed(self.priya))
        self.assertEqual(self.allowed(self.lee), self.samples | self.pens)

    def test_warn_before_deleting_last_group(self):
        res = self.svc.delete_access_group(self.sam.id, self.sales.id)
        self.assertEqual(res, {"ok": False, "error": "would_unlimit", "user_ids": self.tom.ids})
        self.assertTrue(self.sales.exists())
        self.assertTrue(self.svc.delete_access_group(self.sam.id, self.sales.id, confirm=True)["ok"])
        self.assertFalse(self.sales.exists())
        self.assertIsNone(self.allowed(self.tom))

    def test_create_and_duplicate_name(self):
        res = self.svc.save_access_group(self.sam.id, False, " Head Office ", self.labkits.ids, self.jo.ids)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["group"]["name"], "Head Office")
        self.assertEqual(self.allowed(self.jo), self.labkits)
        res = self.svc.save_access_group(self.sam.id, False, "head office", [], [])
        self.assertEqual(res, {"ok": False, "error": "name_taken"})
