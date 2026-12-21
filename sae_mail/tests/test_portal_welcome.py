import re

from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPortalWelcome(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.template = cls.env.ref("portal.mail_template_data_portal_welcome")
        partner = cls.env["res.partner"].create({
            "name": "Client Person", "email": "client.person@customer.example",
        })
        wizard = cls.env["portal.wizard"].create({
            "partner_ids": [partner.id],
            "welcome_message": "Ask us anything.",
        })
        cls.line = wizard.user_ids
        # Create the portal user without sending the invite.
        cls.line.with_context(no_reset_password=True)._create_user()
        cls.line.invalidate_recordset()

    def _render(self):
        subject = self.template._render_field("subject", self.line.ids)[self.line.id]
        body = self.template._render_field("body_html", self.line.ids)[self.line.id]
        return subject, str(body)

    def test_points_to_mysae_and_never_mentions_odoo(self):
        subject, body = self._render()
        self.assertEqual(subject, "Your MySAE account is ready")
        self.assertIn("https://portal.mysae.net/forgot-password", body)
        self.assertIn("client.person@customer.example", body)
        self.assertIn("Ask us anything.", body)
        self.assertNotRegex(subject + body, re.compile("odoo", re.IGNORECASE))
        self.assertNotIn("/web/signup", body)
        self.assertNotIn("/web/login", body)

    def test_shows_company_logo(self):
        self.env.company.logo = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=="  # 1x1 png: not the default logo
        _subject, body = self._render()
        self.assertIn("/logo.png?company=%s" % self.env.company.id, body)

    def test_portal_upgrade_keeps_override(self):
        data = self.env["ir.model.data"].search([
            ("module", "=", "portal"), ("name", "=", "mail_template_data_portal_welcome"),
        ])
        self.assertTrue(data.noupdate)
