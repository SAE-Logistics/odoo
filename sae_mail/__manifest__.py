# -*- coding: utf-8 -*-
{
    "name": "SAE Mail",
    "version": "18.0.1.1.0",
    "summary": "Outbound email guard (allowlist + redirect) and client-facing email templates that point to MySAE.",
    "author": "eartisan",
    "website": "https://eartisan.co.uk",
    "license": "LGPL-3",
    "depends": ["mail", "portal"],
    "data": [
        "data/ir_config_parameter.xml",
        "data/portal_welcome_template.xml",
    ],
    "installable": True,
    "application": False,
}
