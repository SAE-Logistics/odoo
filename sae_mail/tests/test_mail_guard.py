from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.base.models.ir_mail_server import IrMailServer as BaseIrMailServer


@tagged("post_install", "-at_install")
class TestMailGuard(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.params = cls.env["ir.config_parameter"].sudo()
        cls.params.set_param("sae_mail.mode", "allowlist")
        cls.params.set_param("sae_mail.allowlist", "staff@saelogistics.com, @pilot.example")
        cls.params.set_param("sae_mail.redirect_to", "Redirect@SAElogistics.com")
        cls.server = cls.env["ir.mail_server"]

    def _build(self, to, cc=None, subject="Your order"):
        return self.server.build_email(
            "notifications@saelogistics.com", to, subject, "<p>body</p>",
            email_cc=cc, subtype="html",
        )

    def _send(self, message):
        """Run send_email; capture what reaches the base SMTP layer."""
        sent = []

        def capture(server, msg, *args, **kwargs):
            sent.append((msg, server.env.context.get("send_validated_to")))
            return msg["Message-Id"]

        with patch.object(BaseIrMailServer, "send_email", autospec=True, side_effect=capture):
            result = self.server.send_email(message)
        return result, [msg for msg, _ctx in sent], [ctx for _msg, ctx in sent]

    def test_off_mode_passes_through(self):
        self.params.set_param("sae_mail.mode", "off")
        message = self._build(["client@customer.example"])
        _result, sent, _ctx = self._send(message)
        self.assertEqual(sent, [message])

    def test_missing_mode_param_keeps_guard_on(self):
        self.params.search([("key", "=", "sae_mail.mode")]).unlink()
        _result, sent, _ctx = self._send(self._build(["client@customer.example"]))
        self.assertEqual([m["To"] for m in sent], ["redirect@saelogistics.com"])

    def test_allowed_recipients_pass_through_unchanged(self):
        message = self._build(["Staff@SAElogistics.com"], cc=["anyone@pilot.example"])
        _result, sent, _ctx = self._send(message)
        self.assertEqual(sent, [message])

    def test_blocked_recipient_redirected(self):
        message = self._build(['"Client" <client@customer.example>'], cc=["other@customer.example"])
        result, sent, ctx = self._send(message)
        self.assertEqual(len(sent), 1)
        redirected = sent[0]
        self.assertEqual(redirected["To"], "redirect@saelogistics.com")
        self.assertIsNone(redirected["Cc"])
        self.assertEqual(
            str(redirected["Subject"]),
            "[Redirected from client@customer.example, other@customer.example] Your order",
        )
        self.assertEqual(
            redirected["X-SAE-Original-Recipients"],
            "client@customer.example, other@customer.example",
        )
        self.assertNotEqual(redirected["Message-Id"], message["Message-Id"])
        self.assertEqual(result, redirected["Message-Id"])
        self.assertEqual(ctx, [False])
        self.assertEqual(message["To"], '"Client" <client@customer.example>', "original untouched")

    def test_mixed_recipients_split(self):
        message = self._build(["client@customer.example", "staff@saelogistics.com"], cc=["a@pilot.example"])
        _result, sent, _ctx = self._send(message)
        self.assertEqual(len(sent), 2)
        allowed_copy, redirected = sent
        self.assertEqual(allowed_copy["To"], "staff@saelogistics.com")
        self.assertEqual(allowed_copy["Cc"], "a@pilot.example")
        self.assertEqual(str(allowed_copy["Subject"]), "Your order")
        self.assertNotIn("customer.example", allowed_copy.as_string())
        self.assertEqual(redirected["To"], "redirect@saelogistics.com")
        self.assertEqual(redirected["X-SAE-Original-Recipients"], "client@customer.example")

    def test_no_redirect_drops_blocked(self):
        self.params.set_param("sae_mail.redirect_to", False)
        message = self._build(["client@customer.example"])
        result, sent, _ctx = self._send(message)
        self.assertEqual(sent, [])
        self.assertEqual(result, message["Message-Id"])

    def test_validated_to_limits_guarded_recipients(self):
        # mail.mail pre-validates the envelope; header addresses outside it
        # are not sent to by Odoo, so they must not be redirected either.
        message = self._build(["staff@saelogistics.com"], cc=["client@customer.example"])
        sent = []

        def capture(server, msg, *args, **kwargs):
            sent.append(msg)
            return msg["Message-Id"]

        with patch.object(BaseIrMailServer, "send_email", autospec=True, side_effect=capture):
            self.server.with_context(send_validated_to=["staff@saelogistics.com"]).send_email(message)
        self.assertEqual(sent, [message])

    def test_allowlist_parsing(self):
        addresses, domains = self.server._sae_mail_allowlist(
            " A@X.com; @Pilot.example\nother.example ,, bad@ ")
        self.assertEqual(addresses, {"a@x.com"})
        self.assertEqual(domains, {"pilot.example", "other.example"})
