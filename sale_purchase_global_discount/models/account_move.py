# -*- coding: utf-8 -*-

from odoo import fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_move_lines_to_report(self):
        # The invoice PDF (account/views/report_invoice.xml:152) prints these
        # lines. The discount is not one of them: it is printed once, in the
        # totals.
        return super()._get_move_lines_to_report().filtered(
            lambda line: not line.is_global_discount
        )


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    is_global_discount = fields.Boolean(
        string="Is Global Discount",
        default=False,
        copy=True,
        help="Journal item coming from a global discount line of a sales or "
             "purchase order.",
    )
