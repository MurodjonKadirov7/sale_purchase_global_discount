# -*- coding: utf-8 -*-

import math

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_is_zero, float_repr


class GlobalDiscountMixin(models.AbstractModel):
    """Shared behaviour of the global discount for sale and purchase orders.

    Both models expose `order_line`, `company_id` and `currency_id`, so
    everything except the per-line values can be written once. The hooks
    `_global_discount_line_vals`, `_global_discount_product`,
    `_global_discount_check_editable`, `_global_discount_lines_deletable`,
    `_global_discount_zeroed_line_vals`, `_global_discount_tax_field`,
    `_global_discount_qty_field` and `_global_discount_post_create` carry the
    differences.

    The three fields fed by `_compute_global_discount_amounts` are declared on
    sale.order and purchase.order, not here: a Monetary field asserts that its
    currency field exists on the very model it is declared on
    (odoo/fields.py:1737-1745), and abstract models go through the same field
    setup as the others (odoo/models.py:3716), so a Monetary on this mixin
    would break the registry.
    """

    _name = "global.discount.mixin"
    _description = "Global Discount Mixin"

    # Sequence used for the generated discount lines: high enough to keep them
    # at the bottom of the order, mirroring core's discount wizard
    # (sale/wizard/sale_order_discount.py:63).
    _GLOBAL_DISCOUNT_SEQUENCE = 999

    @api.depends(
        "amount_untaxed",
        "order_line.price_subtotal",
        "order_line.is_global_discount",
    )
    def _compute_global_discount_amounts(self):
        for order in self:
            discount_lines = order._global_discount_lines()
            discount = sum(discount_lines.mapped("price_subtotal"))
            order.global_discount_amount = discount
            # amount_untaxed already contains the negative discount lines, so
            # the pre-discount amount is what is left once they are removed.
            order.amount_before_discount = order.amount_untaxed - discount
            currency = order.currency_id or order.company_id.currency_id
            # Lines emptied out on a confirmed order (see
            # remove_global_discount) stay on the order but no longer are a
            # discount, hence the check on the amount rather than on the lines.
            order.has_global_discount = (
                not currency.is_zero(discount) if currency else bool(discount)
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _global_discount_lines(self):
        """The generated discount lines of the order."""
        return self.order_line.filtered("is_global_discount")

    def _global_discount_base_lines(self):
        """The lines the discount is computed on: everything but the notes,
        the sections and the discount lines themselves."""
        return self.order_line.filtered(
            lambda line: not line.display_type and not line.is_global_discount
        )

    def _global_discount_line_vals(self, product, taxes, discount, description):
        """Values of one discount line taking `discount` (positive, in the
        price convention of `taxes`) off the order. Implemented per model,
        because the quantity, unit and tax fields differ."""
        raise NotImplementedError

    def _global_discount_tax_field(self):
        """Name of the taxes field of the order lines (18.0: sale tax_id,
        purchase taxes_id)."""
        raise NotImplementedError

    def _global_discount_qty_field(self):
        """Name of the ordered quantity field of the order lines."""
        raise NotImplementedError

    def _global_discount_product(self):
        """Product carried by the discount lines. Implemented per model."""
        raise NotImplementedError

    def _global_discount_check_editable(self):
        """Raise if the order may not be discounted any more. Implemented per
        model, the two of them not having the same states."""
        raise NotImplementedError

    def _global_discount_lines_deletable(self):
        """Whether core still allows deleting a line of this order."""
        raise NotImplementedError

    def _global_discount_zeroed_line_vals(self):
        """Values emptying a discount line that cannot be deleted."""
        raise NotImplementedError

    def _global_discount_post_create(self, lines):
        """Hook called with the freshly created discount lines."""
        return

    def _global_discount_lang(self):
        """Language the discount lines are written in."""
        self.ensure_one()
        return self.env.lang

    def _global_discount_description(self, percentage, taxes, split):
        """Label of a discount line. When the order mixes several tax
        combinations the discount is split, so each line says which taxes it
        belongs to - otherwise the amounts look unexplainable on the invoice."""
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get("Discount")
        if percentage:
            label = _(
                "Global Discount %(percent)s%%",
                percent=float_repr(percentage, precision),
            )
        else:
            label = _("Global Discount")
        if split and taxes:
            return _(
                "%(label)s - on products taxed with %(taxes)s",
                label=label,
                taxes=", ".join(taxes.mapped("name")),
            )
        return label

    # ------------------------------------------------------------------
    # Apply / remove
    # ------------------------------------------------------------------
    def remove_global_discount(self):
        """Drop the generated discount lines. Kept separate from applying so
        the wizard can offer it on its own."""
        uom_precision = self.env["decimal.precision"].precision_get(
            "Product Unit of Measure"
        )
        for order in self:
            discount_lines = order._global_discount_lines()
            if not discount_lines:
                continue
            order._global_discount_check_editable()
            # qty_invoiced is net of the credit notes made from the invoice
            # (sale/models/sale_order_line.py:946-963,
            # purchase/models/purchase_order_line.py:131-150), so a credited
            # discount can be changed again.
            invoiced = discount_lines.filtered(
                lambda line: not float_is_zero(
                    line.qty_invoiced, precision_digits=uom_precision
                )
            )
            if invoiced:
                raise UserError(_(
                    "The global discount of %(order)s is already invoiced. "
                    "Credit that invoice first, then change the discount.",
                    order=order.display_name,
                ))
            if order._global_discount_lines_deletable():
                order.order_line = [
                    Command.delete(line.id) for line in discount_lines
                ]
            else:
                # Core forbids deleting a line of a confirmed order and asks
                # for the quantity to be set to zero instead
                # (sale/models/sale_order_line.py:1393-1397,
                # purchase/models/purchase_order_line.py:227-231). The emptied
                # lines stay as the audit trail of the previous discount.
                discount_lines.write(order._global_discount_zeroed_line_vals())
        return True

    def apply_global_discount(self, amount, percentage=0.0):
        """Replace the discount lines by new ones totalling `amount`.

        `amount` is the positive amount to take off the *untaxed* total of the
        order. The generated lines are negative and split per tax combination
        (see _global_discount_split), so taxes stay correct whatever the mix
        of tax rates on the order.
        """
        self.ensure_one()
        self._global_discount_check_editable()

        # Called over RPC as well, so the arguments are checked before any
        # arithmetic: a string, None or NaN would otherwise end in a
        # TypeError/ValueError, and True would silently count as 1.
        if not self._global_discount_is_number(amount):
            raise UserError(_("The discount amount must be a number."))
        if percentage in (None, False):
            percentage = 0.0
        if not (
            self._global_discount_is_number(percentage)
            and 0.0 <= percentage <= 100.0
        ):
            raise UserError(_(
                "The discount percentage must be a number between 0 and 100."
            ))

        currency = self.currency_id or self.company_id.currency_id
        base_amount = self.amount_before_discount
        if not self._global_discount_base_lines():
            raise UserError(_("There is nothing to discount on this order."))
        if currency.compare_amounts(amount, 0.0) <= 0:
            raise UserError(_("The discount must be greater than zero."))
        if currency.compare_amounts(amount, base_amount) > 0:
            raise UserError(_(
                "The discount cannot be larger than the amount of the order."
            ))
        # The percentage only feeds the label of the lines; a label saying
        # 10% on a line taking 50% off would be a lie on the invoice. Both
        # roundings are tolerated: the percentage one (amount typed in the
        # dialog) and the currency one (percentage typed in the dialog).
        if percentage:
            precision = self.env["decimal.precision"].precision_get("Discount")
            if (
                abs(amount / base_amount * 100.0 - percentage)
                > 10 ** -precision
                and abs(base_amount * percentage / 100.0 - amount)
                > currency.rounding
            ):
                raise UserError(_(
                    "The discount percentage does not match the discount "
                    "amount."
                ))

        order = self.with_company(self.company_id).with_context(
            lang=self._global_discount_lang()
        )
        product = order._global_discount_product()
        ratio = amount / base_amount
        groups = order._global_discount_split(amount, ratio, currency, product)
        if not groups:
            raise UserError(_("There is nothing to discount on this order."))

        # More than one combination means the discount had to be split; the
        # label then has to name the taxes so the split is readable.
        split = len(groups) > 1
        lines_vals = [
            order._global_discount_line_vals(
                product,
                taxes,
                discount,
                order._global_discount_description(
                    percentage or ratio * 100.0, taxes, split
                ),
            )
            for taxes, discount in groups
        ]
        # Same discount asked again (double click, "Apply" on an unchanged
        # dialog): nothing to do. Replacing it anyway would, on a confirmed
        # order, leave one more emptied line and its chatter message behind.
        if order._global_discount_matches(lines_vals):
            return True

        # Validation first: the previous lines are only dropped once we know
        # the new ones can be built.
        self.remove_global_discount()
        order.order_line = [Command.create(vals) for vals in lines_vals]
        order._global_discount_post_create(order._global_discount_lines())
        return True

    def _global_discount_split(self, amount, ratio, currency, product):
        """The discount per tax combination, as [(taxes, discount)].

        18.0 has no AccountTax._prepare_global_discount_lines (it came with
        19.0), so this follows core's own discount wizard of 18.0
        (sale/wizard/sale_order_discount.py:116-126): the lines are grouped by
        taxes, fixed taxes left out, and each group is discounted on its
        prices as entered - tax included or not, like the lines themselves -
        so the untaxed amount of every group goes down by `ratio`. The amounts
        are rounded to the currency and the rounding left over is put on the
        largest group, so the untaxed total goes down by `amount` exactly.
        """
        self.ensure_one()
        tax_field = self._global_discount_tax_field()
        qty_field = self._global_discount_qty_field()
        totals = {}
        for line in self._global_discount_base_lines():
            taxes = line[tax_field].flatten_taxes_hierarchy()
            taxes -= taxes.filtered(lambda tax: tax.amount_type == "fixed")
            price = line.price_unit * (1 - (line.discount or 0.0) / 100.0)
            entered, untaxed = totals.get(taxes, (0.0, 0.0))
            totals[taxes] = (
                entered + price * line[qty_field],
                untaxed + line.price_subtotal,
            )
        groups = [
            [taxes, currency.round(entered * ratio), entered, untaxed]
            for taxes, (entered, untaxed) in totals.items()
            if not currency.is_zero(untaxed)
        ]
        if not groups:
            return []

        def untaxed_effect(taxes, discount):
            return taxes.compute_all(
                discount, currency, 1.0, product=product, partner=self.partner_id
            )["total_excluded"]

        residual = currency.round(
            amount - sum(untaxed_effect(g[0], g[1]) for g in groups)
        )
        if not currency.is_zero(residual):
            largest = max(groups, key=lambda g: abs(g[3]))
            # back to the price convention of that group (tax included or not)
            largest[1] = currency.round(largest[1] + residual * largest[2] / largest[3])
        return [(taxes, discount) for taxes, discount, _entered, _untaxed in groups]

    @api.model
    def _global_discount_is_number(self, value):
        """A real, finite number (bool is an int subclass, hence excluded)."""
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value)
        )

    def _global_discount_matches(self, lines_vals):
        """Whether the discount lines in place are exactly the ones
        `lines_vals` would create (the emptied ones left on a confirmed order
        do not count)."""
        self.ensure_one()
        currency = self.currency_id or self.company_id.currency_id
        current = self._global_discount_lines().filtered(
            lambda line: not currency.is_zero(line.price_subtotal)
        )
        if len(current) != len(lines_vals):
            return False
        keys = ("name", "product_id", "price_unit", "product_uom_qty",
                "product_qty")

        tax_field = self._global_discount_tax_field()

        # price_unit is stored unrounded (min_display_digits only,
        # sale/models/sale_order_line.py:175,
        # purchase/models/purchase_order_line.py:39), so the values written
        # come back as they were and compare exactly.
        def signature(values):
            return tuple(
                values[key] for key in keys if key in lines_vals[0]
            ) + (tuple(sorted(values["tax_ids"])),)

        wanted = sorted(
            signature(dict(vals, tax_ids=vals[tax_field][0][2]))
            for vals in lines_vals
        )
        existing = sorted(
            signature({
                "name": line.name,
                "product_id": line.product_id.id,
                "price_unit": line.price_unit,
                "product_uom_qty": line["product_uom_qty"]
                if "product_uom_qty" in line._fields else None,
                "product_qty": line["product_qty"]
                if "product_qty" in line._fields else None,
                "tax_ids": line[tax_field].ids,
            })
            for line in current
        )
        return wanted == existing

    def action_open_global_discount_wizard(self):
        self.ensure_one()
        # The button is hidden on such orders, but the method is public.
        self._global_discount_check_editable()
        return {
            "type": "ir.actions.act_window",
            "name": _("Global Discount"),
            "res_model": "order.global.discount",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_sale_order_id": (
                    self.id if self._name == "sale.order" else False
                ),
                "default_purchase_order_id": (
                    self.id if self._name == "purchase.order" else False
                ),
            },
        }
