# -*- coding: utf-8 -*-
{
    "name": "SAE Mail",
    "version": "18.0.1.2.1",
    "summary": "Outbound email guard (allowlist + redirect) and client-facing email templates that point to MySAE.",
    "author": "eartisan",
    "website": "https://eartisan.co.uk",
    "license": "LGPL-3",
    "depends": ["mail", "portal", "auth_signup", "auth_totp_mail"],
    "data": [
        "data/ir_config_parameter.xml",
        "data/portal_welcome_template.xml",
        "views/mail_layouts.xml",
    ],
    "installable": True,
    "application": False,
}
