from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase

REQUEST = "odoo.addons.apc_uk_shipping.models.apc_api.requests.request"


def _response(status, body):
    resp = MagicMock()
    resp.status_code = status
    resp.json.return_value = body
    resp.text = str(body)
    return resp


class TestApcTestConnection(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.carrier = cls.env.ref("apc_uk_shipping.delivery_carrier_apc")
        cls.carrier.write({"apc_email": "user@example.com", "apc_password": "x"})

    def test_valid_login_reports_success(self):
        body = {"Orders": {"AccountNumber": "ACC",
                           "Messages": {"Code": "107",
                                        "Description": "NO ORDER FOUND"}}}
        with patch(REQUEST, return_value=_response(200, body)):
            action = self.carrier.action_apc_test_connection()
        self.assertEqual(action["params"]["type"], "success")

    def test_bad_login_http_error_raises(self):
        body = {"Messages": {"Code": "Authentication Error",
                             "Description": "Authentication Failed."}}
        with patch(REQUEST, return_value=_response(419, body)):
            with self.assertRaises(ValidationError):
                self.carrier.action_apc_test_connection()

    def test_bad_login_on_http_200_raises(self):
        body = {"Messages": {"Code": "Authentication Error",
                             "Description": "Authentication Failed."}}
        with patch(REQUEST, return_value=_response(200, body)):
            with self.assertRaises(UserError):
                self.carrier.action_apc_test_connection()
