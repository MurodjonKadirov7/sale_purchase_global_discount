# -*- coding: utf-8 -*-

from odoo import fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _get_move_lines_to_report(self):
        """The lines the invoice PDF prints (views/report_templates.xml).

        18.0 has no such hook (19.0 added it): the report sorts
        invoice_line_ids inline (account/views/report_invoice.xml:137), so the
        same sort is used here. The discount is not one of the lines: it is
        printed once, in the totals."""
        self.ensure_one()
        return self.invoice_line_ids.sorted(
            key=lambda line: (-line.sequence, line.date, line.move_name, -line.id),
            reverse=True,
        ).filtered(lambda line: not line.is_global_discount)


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    is_global_discount = fields.Boolean(
        string="Is Global Discount",
        default=False,
        copy=True,
        help="Journal item coming from a global discount line of a sales or "
             "purchase order.",
    )
