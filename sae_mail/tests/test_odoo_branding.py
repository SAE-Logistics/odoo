from datetime import datetime
from email import policy
from email import message_from_bytes
from unittest.mock import patch

from odoo.tests.common import TransactionCase, new_test_user, tagged

from odoo.addons.mail.models.mail_thread import MailThread as BaseMailThread

STRIP = (
    '<table><tr><td>Hello client</td></tr>'
    '<tr><td align="center"><table style="background-color: #F1F1F1;"><tr><td>'
    'Powered by <a href="https://www.odoo.com?utm_source=db">Odoo</a>'
    '</td></tr></table></td></tr></table>'
)


@tagged("post_install", "-at_install")
class TestOdooBranding(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = cls.env["ir.mail_server"]
        cls.staff = new_test_user(cls.env, login="sae_staff", groups="base.group_user",
                                  email="staff@saelogistics.com", notification_type="email")
        cls.client_user = new_test_user(cls.env, login="client@customer.example",
                                        groups="base.group_portal", email="client@customer.example")
        cls.customer = cls.env["res.partner"].create({
            "name": "Customer", "email": "customer@customer.example"})

    def test_strip_removes_whole_powered_by_strip(self):
        cleaned = self.server._sae_strip_odoo_branding(STRIP)
        self.assertIn("Hello client", cleaned)
        self.assertNotIn("odoo", cleaned.lower())
        self.assertNotIn("Powered by", cleaned)
        self.assertNotIn("#F1F1F1", cleaned)  # the grey strip itself is gone

    def test_strip_inline_link_keeps_neighbours(self):
        cleaned = self.server._sae_strip_odoo_branding(
            '<div>Powered by <a href="https://www.odoo.com">Odoo</a> | <a href="/x">Other</a></div>')
        self.assertNotIn("Powered by", cleaned)
        self.assertNotIn("odoo", cleaned.lower())
        self.assertIn("Other", cleaned)

    def test_strip_leaves_other_bodies_alone(self):
        body = "<p>No branding here</p>"
        self.assertIs(self.server._sae_strip_odoo_branding(body), body)

    def test_build_email_scrubs_html_and_plain_text(self):
        msg = self.server.build_email(
            "notifications@saelogistics.com", ["x@saelogistics.com"], "Hi", STRIP,
            subtype="html", body_alternative="Hello client\nPowered by Odoo [1]")
        parsed = message_from_bytes(msg.as_bytes(), policy=policy.default)
        html = parsed.get_body(("html",)).get_content()
        plain = parsed.get_body(("plain",)).get_content()
        self.assertIn("Hello client", html)
        self.assertIn("Hello client", plain)
        for part in (html, plain):
            self.assertNotIn("odoo", part.lower())

    def _post(self):
        message = self.customer.with_context(mail_notify_force_send=False).message_post(
            body="Your goods have arrived.", message_type="comment",
            subtype_xmlid="mail.mt_comment",
            partner_ids=[self.customer.id, self.staff.partner_id.id])
        mails = self.env["mail.mail"].search([("mail_message_id", "=", message.id)])
        by_partner = {p: m.body_html for m in mails for p in m.recipient_ids}
        return by_partner[self.customer], by_partner[self.staff.partner_id]

    def test_layout_has_no_powered_by_or_unfollow(self):
        client_body, staff_body = self._post()
        for body in (client_body, staff_body):
            self.assertNotIn("Powered by", body)
            self.assertNotIn("/mail/unfollow", body)

    def test_layout_shows_company_logo(self):
        self.env.company.logo = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg=="  # 1x1 png: not the default logo
        client_body, _staff_body = self._post()
        self.assertIn("/logo.png?company=%s" % self.env.company.id, client_body)

    def test_view_button_only_for_internal_users(self):
        original = BaseMailThread._notify_get_recipients_groups

        def every_group_gets_button(thread, *args, **kwargs):
            groups = original(thread, *args, **kwargs)
            for _name, _func, data in groups:
                data["has_button_access"] = True
            return groups

        with patch.object(BaseMailThread, "_notify_get_recipients_groups", every_group_gets_button):
            client_body, staff_body = self._post()
        self.assertNotIn("/mail/view", client_body)
        self.assertIn("/mail/view", staff_body)

    def _reset_email(self, user):
        body = self.env["mail.render.mixin"]._render_template(
            self.env.ref("auth_signup.reset_password_email"), "res.users", user.ids,
            engine="qweb_view", options={"post_process": True})[user.id]
        return self.server._sae_strip_odoo_branding(str(body))

    def test_portal_reset_email_points_to_mysae(self):
        body = self._reset_email(self.client_user)
        self.assertIn("https://portal.mysae.net/forgot-password", body)
        self.assertNotIn("odoo", body.lower())
        self.assertNotIn("/web/", body)

    def test_staff_reset_email_keeps_odoo_link(self):
        self.staff.partner_id.signup_prepare(signup_type="reset")
        body = self._reset_email(self.staff)
        self.assertNotIn("portal.mysae.net", body)
        self.assertIn("Change password", body)
        self.assertNotIn("Powered by", body)

    def _security_alert(self, user):
        return str(self.env["ir.qweb"]._render("mail.account_security_setting_update", {
            "user": user,
            "security_update_text": "Your account login has been updated",
            "update_datetime": datetime(2026, 12, 21, 16, 19),
            "suggest_password_reset": True,
            "password_reset_url": "https://odoo.example/web/reset_password",
            "suggest_2fa": True,
        }))

    def test_portal_security_alert_points_to_mysae(self):
        body = self._security_alert(self.client_user)
        self.assertIn("https://portal.mysae.net/forgot-password", body)
        self.assertNotIn("odoo", body.lower())
        self.assertNotIn("Two-factor", body)

    def test_staff_security_alert_keeps_odoo_reset(self):
        body = self._security_alert(self.staff)
        self.assertIn("https://odoo.example/web/reset_password", body)
        self.assertNotIn("Two-factor", body)
