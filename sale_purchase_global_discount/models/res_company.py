# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


# Same accounts as core's product account fields
# (account/models/product.py:10 ACCOUNT_DOMAIN): 18.0 still has deprecated
# accounts, which are left out too.
EXCLUDED_ACCOUNT_TYPES = (
    "asset_receivable", "liability_payable", "asset_cash",
    "liability_credit_card", "off_balance",
)
GLOBAL_DISCOUNT_ACCOUNT_DOMAIN = (
    "['&', ('deprecated', '=', False), ('account_type', 'not in', %r)]"
    % (EXCLUDED_ACCOUNT_TYPES,)
)


class ResCompany(models.Model):
    _inherit = "res.company"

    # The account the discount is posted on. Asked for explicitly so the
    # discount is its own, recognisable line in the journal entry instead of
    # being folded into the product accounts.
    sale_global_discount_account_id = fields.Many2one(
        "account.account",
        string="Sales Discount Account",
        check_company=True,
        domain=GLOBAL_DISCOUNT_ACCOUNT_DOMAIN,
        help="Account used for the global discount lines of customer "
             "invoices. Leave empty to fall back on the account of the "
             "discount product.",
    )
    purchase_global_discount_account_id = fields.Many2one(
        "account.account",
        string="Purchase Discount Account",
        check_company=True,
        domain=GLOBAL_DISCOUNT_ACCOUNT_DOMAIN,
        help="Account used for the global discount lines of vendor bills. "
             "Leave empty to fall back on the account of the discount "
             "product.",
    )
    # The order lines still need a product to hang on; it carries no price of
    # its own and exists only so the discount can be a real order line.
    global_discount_product_id = fields.Many2one(
        "product.product",
        string="Global Discount Product",
        check_company=True,
        # Invoiced on ordered quantities: nothing is ever delivered on a
        # discount line, so a delivery policy would keep it off the invoice.
        domain=[("type", "=", "service"), ("invoice_policy", "=", "order")],
        help="Service product, invoiced on ordered quantities, carried by "
             "the generated discount lines.",
    )

    @api.constrains(
        "sale_global_discount_account_id",
        "purchase_global_discount_account_id",
        "global_discount_product_id",
    )
    def _check_global_discount_settings(self):
        # The field domains only filter the dropdowns; a write over RPC or an
        # import goes around them.
        for company in self:
            accounts = (
                company.sale_global_discount_account_id
                | company.purchase_global_discount_account_id
            )
            if any(
                account.account_type in EXCLUDED_ACCOUNT_TYPES
                for account in accounts
            ):
                raise ValidationError(_(
                    "A global discount account cannot be a receivable, "
                    "payable, bank, cash, credit card or off-balance account."
                ))
            product = company.global_discount_product_id
            if product and (
                product.type != "service" or product.invoice_policy != "order"
            ):
                raise ValidationError(_(
                    "The global discount product must be a service invoiced "
                    "on ordered quantities."
                ))

    def _get_global_discount_product(self):
        """Return (creating it once if needed) the product used on discount
        lines. Mirrors what core does for its own discount wizard
        (sale/wizard/sale_order_discount.py:_get_discount_product)."""
        self.ensure_one()
        if self.global_discount_product_id:
            return self.global_discount_product_id
        # Company-dependent values (cost, taxes) must be read and written
        # for the company the product is created for, not for the one the
        # user happens to be in.
        Product = self.env["product.product"].with_company(self)
        if not (
            Product.has_access("create")
            and self.has_access("write")
            # 18.0 has no _has_field_access; field groups are checked the
            # way check_field_access_rights does (odoo/models.py:3796)
            and self._fields["global_discount_product_id"].is_accessible(self.env)
        ):
            raise UserError(_(
                "No global discount product is configured for %(company)s "
                "yet. Ask an administrator to set one in the Sales settings.",
                company=self.display_name,
            ))
        values = {
            "name": _("Global Discount"),
            "type": "service",
            "invoice_policy": "order",
            "list_price": 0.0,
            "standard_price": 0.0,
            "purchase_ok": True,
            # Sellable too: the product ends up on sales order lines, whose
            # product domain is [('sale_ok', '=', True)]
            # (sale/models/sale_order_line.py:90).
            "sale_ok": True,
            "taxes_id": None,
            "supplier_taxes_id": None,
            "company_id": self.id,
        }
        category = self.env.ref(
            "product.product_category_services", raise_if_not_found=False
        )
        if category:
            values["categ_id"] = category.id
        self.global_discount_product_id = Product.create(values)
        return self.global_discount_product_id
