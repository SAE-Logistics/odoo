# -*- coding: utf-8 -*-
{
    "name": "SAE Mail",
    "version": "18.0.1.0.0",
    "summary": "Outbound email guard: only allowlisted recipients get real email; everything else is redirected to an SAE inbox.",
    "author": "eartisan",
    "website": "https://eartisan.co.uk",
    "license": "LGPL-3",
    "depends": ["mail"],
    "data": [
        "data/ir_config_parameter.xml",
    ],
    "installable": True,
    "application": False,
}
