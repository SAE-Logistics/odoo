# -*- coding: utf-8 -*-
{
    "name": "SAE Transport Label Printing (QZ Tray)",
    "version": "18.0.1.2.1",
    "summary": "Print thermal (ZPL, EPL, CLP) carrier and collect labels straight "
               "to a local label printer through QZ Tray.",
    "description": """
Transport Label Printing (QZ Tray)
==================================

Adds a **Print Label** button to booked transport legs. The leg's stored
thermal label (ZPL, EPL or CLP; DPD Local, APC, ...) is sent as raw printer commands to the
label printer on the user's PC through the QZ Tray desktop app.

* **Print Collect Label** on Transport orders: a 4x4 in label (also
  prints on 4x6 stock) for a return pack, showing the first leg's pickup
  address, the customer reference, customer and order number. 2 copies.
* Printer chosen in Settings by (part of) its Windows name, e.g. ``TA210``.
* Optional request signing: with a certificate and private key in
  Settings, and the certificate installed on each PC as QZ Tray's
  ``override.crt``, prints go through without the QZ "Allow" prompt.
    """,
    "author": "SAE",
    "license": "LGPL-3",
    "category": "Inventory/Delivery",
    "depends": ["transport_booking_core"],
    "data": [
        "views/sale_transport_leg_views.xml",
        "views/res_config_settings_views.xml",
        "views/sale_order_views.xml",
        "views/delivery_carrier_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "transport_label_qz/static/src/qz_print_action.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
