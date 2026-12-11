from unittest.mock import MagicMock, patch

from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

REQUEST = "odoo.addons.dpd_local_uk_shipping.models.dpd_local_api.requests.request"


def _response(status, body):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = body
    resp.text = str(body)
    return resp


class TestDpdLocalTestConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carrier = cls.env.ref("dpd_local_uk_shipping.delivery_carrier_dpd_local")
        service = cls.env["dpd.local.service"].search(
            [("category", "=", "domestic")], limit=1)
        cls.carrier.write({
            "dpd_local_environment": "sandbox",
            "dpd_local_api_key": "sandbox-key",
            "dpd_local_api_secret": "sandbox-secret",
            "dpd_local_service_id": service.id,
            "dpd_local_label_format": cls.carrier.dpd_local_label_format or "zpl",
        })

    def _seed_tokens(self):
        self.carrier.sudo().write({
            "dpd_local_access_token": "old-access",
            "dpd_local_refresh_token": "old-refresh",
            "dpd_local_token_expiry": 9999999999,
        })

    def test_switching_environment_clears_cached_tokens(self):
        self._seed_tokens()
        self.carrier.write({"dpd_local_environment": "live"})
        carrier = self.carrier.sudo()
        self.assertFalse(carrier.dpd_local_access_token)
        self.assertFalse(carrier.dpd_local_refresh_token)
        self.assertEqual(carrier.dpd_local_token_expiry, 0)

    def test_changing_key_or_secret_clears_cached_tokens(self):
        for field in ("dpd_local_api_key", "dpd_local_api_secret"):
            self._seed_tokens()
            self.carrier.write({field: "new-value"})
            self.assertFalse(self.carrier.sudo().dpd_local_access_token, field)

    def test_unrelated_write_keeps_cached_tokens(self):
        self._seed_tokens()
        self.carrier.write({"dpd_local_account_number": "123"})
        self.assertEqual(self.carrier.sudo().dpd_local_access_token, "old-access")

    def test_test_connection_logs_in_despite_cached_token(self):
        self._seed_tokens()
        body = {"data": {"accessToken": "new-access", "refreshToken": "new-refresh"}}
        with patch(REQUEST, return_value=_response(200, body)) as req:
            action = self.carrier.action_dpd_local_test_connection()
        req.assert_called_once()
        self.assertEqual(action["params"]["type"], "success")
        self.assertEqual(self.carrier.sudo().dpd_local_access_token, "new-access")

    def test_test_connection_bad_credentials_raises(self):
        self._seed_tokens()
        body = {"error": {"statusCode": 401, "message": "Unauthorized"}}
        with patch(REQUEST, return_value=_response(401, body)):
            with self.assertRaises(ValidationError):
                self.carrier.action_dpd_local_test_connection()
