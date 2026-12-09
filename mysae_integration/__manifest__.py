{
    "name": "SAE MySAE Integration",
    "summary": "Least-privilege group and narrow server methods for the MySAE client portal",
    "version": "18.0.1.2.0",
    "license": "LGPL-3",
    "depends": ["auth_signup", "sale_goods_order", "sae_client_reports"],
    "data": [
        "security/mysae_security.xml",
        "security/ir.model.access.csv",
        "security/mysae_rules.xml",
        "views/mysae_access_group_views.xml",
    ],
    "installable": True,
}
