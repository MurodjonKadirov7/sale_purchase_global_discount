# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare


class OrderGlobalDiscount(models.TransientModel):
    """Dialog behind the "Global Discount" button of sales and purchase orders.

    The user types either a percentage or the amount they want the order to end
    up at; whichever is typed fills in the other one, so both readings of the
    same discount stay in front of them before they confirm.
    """

    _name = "order.global.discount"
    _description = "Global Discount Wizard"

    sale_order_id = fields.Many2one("sale.order", ondelete="cascade")
    purchase_order_id = fields.Many2one("purchase.order", ondelete="cascade")

    company_id = fields.Many2one(
        "res.company", compute="_compute_order_values"
    )
    currency_id = fields.Many2one(
        "res.currency", compute="_compute_order_values"
    )
    base_amount = fields.Monetary(
        string="Current Amount",
        compute="_compute_order_values",
        help="Untaxed amount of the order before any global discount.",
    )
    has_discount = fields.Boolean(compute="_compute_order_values")

    # Percentage in the 0-100 range (no 'percentage' widget on the field, which
    # would store it as a ratio - web/static/src/views/fields/percentage/
    # percentage_field.js:22-30, parsers.js:295-296).
    discount_percentage = fields.Float(
        string="Discount",
        digits="Discount",
    )
    new_amount = fields.Monetary(
        string="New Amount",
        currency_field="currency_id",
    )
    discount_amount = fields.Monetary(
        string="Discount Amount",
        currency_field="currency_id",
        compute="_compute_discount_amount",
        help="Amount that will be taken off the order.",
    )

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    @api.depends("sale_order_id", "purchase_order_id")
    def _compute_order_values(self):
        for wizard in self:
            order = wizard.sale_order_id or wizard.purchase_order_id
            wizard.company_id = order.company_id
            wizard.currency_id = order.currency_id
            wizard.base_amount = order.amount_before_discount if order else 0.0
            wizard.has_discount = order.has_global_discount if order else False

    @api.depends("new_amount", "base_amount", "discount_percentage")
    def _compute_discount_amount(self):
        for wizard in self:
            if wizard.new_amount:
                # Read from the amount the user ends up with rather than from
                # the percentage: the percentage is rounded to the "Discount"
                # precision, so on a large order it would shift the result by
                # far more than a rounding unit and the "New Amount" shown
                # would not be reached exactly. The dialog keeps both fields in
                # sync, so this is also the value the user is looking at.
                wizard.discount_amount = wizard.base_amount - wizard.new_amount
            else:
                # No target amount: either nothing was typed in yet (no
                # discount, an untouched dialog must not give everything away)
                # or the order is brought down to zero, and the percentage the
                # dialog synchronised is then exactly 100.
                wizard.discount_amount = (
                    wizard.base_amount * wizard.discount_percentage / 100.0
                )

    # ------------------------------------------------------------------
    # Keep the two inputs in sync
    # ------------------------------------------------------------------
    @api.onchange("discount_percentage")
    def _onchange_discount_percentage(self):
        precision = self.env["decimal.precision"].precision_get("Discount")
        for wizard in self:
            if wizard.new_amount and wizard.base_amount:
                # Typing an amount fills in the percentage, rounded to the
                # "Discount" precision, and that change lands here too (the
                # onchange re-runs the methods of the fields it modified).
                # Recomputing the amount from the rounded percentage would
                # move it - 70,000 typed came back as 69,996.43 - so when the
                # percentage is just the rounded echo of the amount, the
                # amount stays as typed.
                derived = (
                    (wizard.base_amount - wizard.new_amount)
                    / wizard.base_amount * 100.0
                )
                if float_compare(
                    derived, wizard.discount_percentage,
                    precision_digits=precision,
                ) == 0:
                    continue
            wizard.new_amount = wizard.base_amount - (
                wizard.base_amount * wizard.discount_percentage / 100.0
            )

    @api.onchange("new_amount")
    def _onchange_new_amount(self):
        for wizard in self:
            if not wizard.base_amount:
                wizard.discount_percentage = 0.0
                continue
            discount = wizard.base_amount - wizard.new_amount
            wizard.discount_percentage = discount / wizard.base_amount * 100.0

    @api.constrains("discount_percentage")
    def _check_discount_percentage(self):
        for wizard in self:
            if not 0.0 <= wizard.discount_percentage <= 100.0:
                raise ValidationError(_(
                    "The discount must be between 0 and 100%."
                ))

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _discounted_order(self):
        """The order the dialog acts on.

        Deliberately not named `_order`: that name is the model's SQL ordering
        (odoo/addons/base/models/ir_model.py:495 reads `model._order` when
        reflecting models), and shadowing it with a method makes the install
        blow up with "can't adapt type 'method'".
        """
        self.ensure_one()
        if self.sale_order_id and self.purchase_order_id:
            raise UserError(_(
                "This discount is linked to both a sales and a purchase "
                "order. Open it again from the order to discount."
            ))
        order = self.sale_order_id or self.purchase_order_id
        if not order:
            raise UserError(_("This discount is not linked to any order."))
        return order

    @api.model
    def _check_number_vals(self, vals):
        """Refuse a percentage or amount that is not a number (string, NaN,
        infinity, True) before the ORM turns it into a ValueError."""
        Mixin = self.env["global.discount.mixin"]
        for fname in ("discount_percentage", "new_amount"):
            value = vals.get(fname)
            if value in (None, False):
                continue
            if not Mixin._global_discount_is_number(value):
                raise UserError(_(
                    "The discount percentage and the new amount must be "
                    "numbers."
                ))

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        # Opened from the order form, so the active record is the order.
        active_model = self.env.context.get("active_model")
        active_id = self.env.context.get("active_id")
        if active_id and active_model == "sale.order":
            values.setdefault("sale_order_id", active_id)
        elif active_id and active_model == "purchase.order":
            values.setdefault("purchase_order_id", active_id)

        # Open on the current amount, i.e. on no discount. Left empty, the
        # dialog would depend on the order of the fields in the view: the
        # onchange of an empty amount reads as a 100% discount, and an
        # untouched "Apply" would bring the order down to nothing.
        if "new_amount" in fields_list and not values.get("new_amount"):
            order = (
                self.env["sale.order"].browse(values.get("sale_order_id"))
                or self.env["purchase.order"].browse(
                    values.get("purchase_order_id"))
            )
            if order:
                values["new_amount"] = order.amount_before_discount
        return values

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._check_number_vals(vals)
            # Created with a percentage only (RPC, import, tests): the amount
            # default_get prefills would win over it and apply no discount.
            # The dialog always sends both fields, so it is not affected.
            if vals.get("discount_percentage") and "new_amount" not in vals:
                vals["new_amount"] = 0.0
        return super().create(vals_list)

    def write(self, vals):
        self._check_number_vals(vals)
        return super().write(vals)

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------
    def action_apply(self):
        self.ensure_one()
        order = self._discounted_order()
        currency = self.currency_id or order.company_id.currency_id
        if not order._global_discount_base_lines():
            raise UserError(_("There is nothing to discount on this order."))
        if currency.compare_amounts(self.discount_amount, 0.0) < 0:
            raise UserError(_(
                "The new amount cannot be larger than the current amount."
            ))
        if currency.compare_amounts(self.discount_amount, 0.0) == 0:
            raise UserError(_(
                "Enter a discount percentage or the new amount you want to "
                "reach."
            ))
        order.apply_global_discount(
            amount=self.discount_amount,
            percentage=self.discount_percentage,
        )
        return {"type": "ir.actions.act_window_close"}

    def action_remove(self):
        self.ensure_one()
        self._discounted_order().remove_global_discount()
        return {"type": "ir.actions.act_window_close"}
