# -*- coding: utf-8 -*-
# Copyright todoo.uz. License OPL-1 (Odoo Proprietary License v1.0).
{
    "name": "Global Discount on Sales and Purchases",
    "version": "18.0.1.1.0",
    "category": "Sales/Sales",
    "summary": "Global discount on sales and purchase orders: type a percentage or the final total, taxes stay correct and the discount is posted on its own account",
    "description": """
Global Discount on Sales and Purchases
======================================
Adds a "Global Discount" button under the order lines of sales and purchase
orders. The dialog shows the current untaxed amount and lets the user enter
either a percentage or the new amount they want to end up with; the other one
is filled in automatically.

Applying the discount never rewrites the prices of the order lines. Instead a
separate negative line is added per tax combination, so the original amounts
stay visible and auditable, and the totals show the discount on its own row.
Those lines are hidden from the order line list: the discount is read in the
totals, not among the products.

For accounting, the discount account is configured explicitly in the Sales and
Purchase settings. Invoice and bill lines generated from a discount line are
posted on that account, so the discount is a distinct, clearly identifiable
journal item instead of being melted into the product accounts.
""",
    "author": "todoo.uz",
    "website": "https://todoo.uz",
    "support": "info@todoo.uz",
    "license": "OPL-1",
    "price": 5.00,
    "currency": "USD",
    "images": ["static/description/banner.png"],
    "depends": [
        "sale",
        "purchase",
        "account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/order_global_discount_views.xml",
        "views/sale_order_views.xml",
        "views/purchase_order_views.xml",
        "views/res_config_settings_views.xml",
        "views/report_templates.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "sale_purchase_global_discount/static/src/hide_global_discount_lines.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
