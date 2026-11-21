# -*- coding: utf-8 -*-

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestGlobalDiscountInput(AccountTestInvoicingCommon):
    """Nonsense values sent to the entry points (RPC, dialog, settings) are
    refused with a clear error and leave the order untouched."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [
            Command.link(cls.env.ref('sales_team.group_sale_manager').id),
            Command.link(cls.env.ref('purchase.group_purchase_manager').id),
        ]
        cls.company = cls.env.company
        cls.service = cls.env['product.product'].create({
            'name': 'Service',
            'type': 'service',
            'invoice_policy': 'order',
            'list_price': 1000.0,
            'taxes_id': False,
            'supplier_taxes_id': False,
        })
        cls.discount_product = cls.env['product.product'].create({
            'name': 'Discount product',
            'type': 'service',
            'invoice_policy': 'order',
            'taxes_id': False,
            'supplier_taxes_id': False,
        })
        cls.company.global_discount_product_id = cls.discount_product

    def _sale_order(self, price=1000.0, lines=True):
        return self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.service.id,
                'product_uom_qty': 1.0,
                'price_unit': price,
                'tax_id': [Command.clear()],
            })] if lines else [],
        })

    def _purchase_order(self):
        return self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.service.id,
                'product_qty': 1.0,
                'price_unit': 1000.0,
                'taxes_id': [Command.clear()],
            })],
        })

    def _snapshot(self, order):
        return [
            (line.id, line.name, line.price_unit, line.price_subtotal)
            for line in order.order_line.sorted('id')
        ]

    def test_apply_refuses_non_numbers(self):
        so = self._sale_order()
        before = self._snapshot(so)
        for amount in ('abc', '100', None, False, True,
                       float('nan'), float('inf'), -float('inf')):
            with self.subTest(amount=amount), self.assertRaises(UserError):
                so.apply_global_discount(amount=amount)
        for percentage in (-5.0, 150.0, 'abc', float('nan'), True):
            with self.subTest(percentage=percentage), \
                    self.assertRaises(UserError):
                so.apply_global_discount(amount=500.0, percentage=percentage)
        self.assertEqual(self._snapshot(so), before)

    def test_apply_refuses_a_percentage_contradicting_the_amount(self):
        """The percentage only feeds the label: 10% written on a line taking
        50% off would be a lie on the invoice."""
        so = self._sale_order()
        with self.assertRaises(UserError):
            so.apply_global_discount(amount=500.0, percentage=10.0)
        self.assertFalse(so.has_global_discount)
        # A matching percentage, and no percentage at all, are fine.
        so.apply_global_discount(amount=500.0, percentage=50.0)
        self.assertEqual(so.amount_untaxed, 500.0)

    def test_apply_refuses_orders_without_amount(self):
        for order in (self._sale_order(lines=False),
                      self._sale_order(price=0.0),
                      self._sale_order(price=-100.0)):
            with self.subTest(total=order.amount_untaxed), \
                    self.assertRaises(UserError):
                order.apply_global_discount(amount=10.0)
            self.assertFalse(order.order_line.filtered('is_global_discount'))

    def test_same_discount_twice_changes_nothing(self):
        """A double click on a confirmed order must not leave one more emptied
        line and chatter message behind."""
        so = self._sale_order()
        so.action_confirm()
        so.apply_global_discount(amount=100.0)
        lines = so.order_line.filtered('is_global_discount')
        messages = len(so.message_ids)

        so.apply_global_discount(amount=100.0)

        self.assertEqual(so.order_line.filtered('is_global_discount'), lines)
        self.assertEqual(len(so.message_ids), messages)
        self.assertEqual(so.amount_untaxed, 900.0)

    def test_open_wizard_on_cancelled_order(self):
        so = self._sale_order()
        so.action_cancel()
        with self.assertRaises(UserError):
            so.action_open_global_discount_wizard()

    def test_wizard_refuses_non_numbers(self):
        so = self._sale_order()
        Wizard = self.env['order.global.discount']
        for vals in ({'discount_percentage': 'abc'},
                     {'discount_percentage': float('nan')},
                     {'new_amount': 'abc'},
                     {'new_amount': float('inf')}):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                Wizard.create(dict(vals, sale_order_id=so.id))
        wizard = Wizard.create({'sale_order_id': so.id})
        with self.assertRaises(UserError):
            wizard.write({'new_amount': float('nan')})
        for percentage in (-1.0, 101.0):
            with self.subTest(percentage=percentage), \
                    self.assertRaises(ValidationError):
                Wizard.create({
                    'sale_order_id': so.id,
                    'discount_percentage': percentage,
                })

    def test_wizard_refuses_nonsense_amounts(self):
        so = self._sale_order()
        before = self._snapshot(so)
        Wizard = self.env['order.global.discount']
        for vals in (
            {'new_amount': 2000.0},   # above the current amount
            {'new_amount': -5.0},     # below zero
            {'new_amount': 1000.0},   # unchanged
            # contradicting each other (only possible over RPC)
            {'discount_percentage': 10.0, 'new_amount': 500.0},
        ):
            with self.subTest(vals=vals), self.assertRaises(UserError):
                Wizard.create(dict(vals, sale_order_id=so.id)).action_apply()
        self.assertEqual(self._snapshot(so), before)

    def test_wizard_needs_exactly_one_order(self):
        so = self._sale_order()
        Wizard = self.env['order.global.discount']
        with self.assertRaises(UserError):
            Wizard.create({'discount_percentage': 10.0}).action_apply()
        with self.assertRaises(UserError):
            Wizard.create({}).action_remove()
        with self.assertRaises(UserError):
            Wizard.create({
                'sale_order_id': so.id,
                'purchase_order_id': self._purchase_order().id,
                'discount_percentage': 10.0,
            }).action_apply()
        self.assertFalse(so.has_global_discount)

    def test_wizard_on_order_without_lines(self):
        so = self._sale_order(lines=False)
        wizard = self.env['order.global.discount'].create({
            'sale_order_id': so.id,
            'discount_percentage': 10.0,
        })
        # No message check: it is translated when a language is loaded.
        with self.assertRaises(UserError):
            wizard.action_apply()
        self.assertFalse(so.order_line)

    def test_settings_refuse_wrong_account_and_product(self):
        receivable = self.company_data['default_account_receivable']
        with self.assertRaises(ValidationError):
            self.company.sale_global_discount_account_id = receivable
        payable = self.company_data['default_account_payable']
        with self.assertRaises(ValidationError):
            self.company.purchase_global_discount_account_id = payable
        goods = self.env['product.product'].create({
            'name': 'Goods',
            'type': 'consu',
        })
        with self.assertRaises(ValidationError):
            self.company.global_discount_product_id = goods
        bank = self.company_data['default_journal_bank'].default_account_id
        with self.assertRaises(ValidationError):
            self.company.sale_global_discount_account_id = bank
        # Nothing is delivered on a discount line: a delivery policy would
        # keep the sales discount off the invoice.
        on_delivery = self.env['product.product'].create({
            'name': 'Service invoiced on delivery',
            'type': 'service',
            'invoice_policy': 'delivery',
        })
        with self.assertRaises(ValidationError):
            self.company.global_discount_product_id = on_delivery
        self.assertEqual(
            self.company.global_discount_product_id, self.discount_product)

        other = self.setup_other_company()['company']
        other_product = self.env['product.product'].create({
            'name': 'Other company service',
            'type': 'service',
            'company_id': other.id,
        })
        with self.assertRaises(UserError):
            self.company.global_discount_product_id = other_product
