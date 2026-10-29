# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sale_global_discount_account_id = fields.Many2one(
        related="company_id.sale_global_discount_account_id",
        string="Sales Discount Account",
        readonly=False,
    )
    purchase_global_discount_account_id = fields.Many2one(
        related="company_id.purchase_global_discount_account_id",
        string="Purchase Discount Account",
        readonly=False,
    )
    global_discount_product_id = fields.Many2one(
        related="company_id.global_discount_product_id",
        string="Global Discount Product",
        readonly=False,
    )
