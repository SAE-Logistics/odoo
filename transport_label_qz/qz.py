# -*- coding: utf-8 -*-
"""QZ Tray settings and request signing, shared by the leg action, the
settings form and the signing controller."""

import base64

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

PARAM_PRINTER = "transport_label_qz.printer"
PARAM_CERTIFICATE = "transport_label_qz.certificate"
PARAM_PRIVATE_KEY = "transport_label_qz.private_key"
DEFAULT_PRINTER = "TA210"


def _param(env, key, default=""):
    return env["ir.config_parameter"].sudo().get_param(key, default) or default


def label_printer(env, carrier=None):
    """Windows printer name (or part of it) QZ Tray should print to: the
    carrier's own label printer if set, else the global one."""
    if carrier and (carrier.qz_label_printer or "").strip():
        return carrier.qz_label_printer.strip()
    return _param(env, PARAM_PRINTER, DEFAULT_PRINTER).strip()


def certificate(env):
    """Public certificate QZ Tray checks request signatures against, or
    "" when signing is not set up (QZ Tray then asks the user to Allow)."""
    return _param(env, PARAM_CERTIFICATE).strip()


def sign(env, message):
    """Base64 RSA-SHA512 signature of ``message`` with the configured
    private key, or "" when signing is not set up."""
    key_pem = _param(env, PARAM_PRIVATE_KEY).strip()
    if not key_pem:
        return ""
    key = serialization.load_pem_private_key(key_pem.encode(), password=None)
    signature = key.sign(
        (message or "").encode(), padding.PKCS1v15(), hashes.SHA512())
    return base64.b64encode(signature).decode()
