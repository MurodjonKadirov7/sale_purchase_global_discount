# -*- coding: utf-8 -*-

from ast import literal_eval

from odoo import Command
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError
from odoo.tests import Form, tagged


@tagged('post_install', '-at_install')
class TestGlobalDiscount(AccountTestInvoicingCommon):
    """Global discount as a separate negative line on SO/PO and its journal
    items."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id = [
            Command.link(cls.env.ref('sales_team.group_sale_manager').id),
            Command.link(cls.env.ref('purchase.group_purchase_manager').id),
        ]
        cls.company = cls.env.company

        # Own taxes: the rate of the chart of accounts is not fixed.
        cls.tax_10 = cls.env['account.tax'].create({
            'name': 'Sale 10%',
            'amount_type': 'percent',
            'amount': 10.0,
            'type_tax_use': 'sale',
            'company_id': cls.company.id,
        })
        cls.tax_20 = cls.env['account.tax'].create({
            'name': 'Sale 20%',
            'amount_type': 'percent',
            'amount': 20.0,
            'type_tax_use': 'sale',
            'company_id': cls.company.id,
        })
        cls.tax_purchase_10 = cls.env['account.tax'].create({
            'name': 'Purchase 10%',
            'amount_type': 'percent',
            'amount': 10.0,
            'type_tax_use': 'purchase',
            'company_id': cls.company.id,
        })

        cls.service = cls.env['product.product'].create({
            'name': 'Service',
            'type': 'service',
            'invoice_policy': 'order',
            'list_price': 1000.0,
            'standard_price': 1000.0,
            'taxes_id': False,
            'supplier_taxes_id': False,
        })
        cls.discount_product = cls.env['product.product'].create({
            'name': 'Discount product',
            'type': 'service',
            'invoice_policy': 'order',
            'list_price': 0.0,
            'standard_price': 0.0,
            'taxes_id': False,
            'supplier_taxes_id': False,
        })

        cls.sale_discount_account = cls.copy_account(
            cls.company_data['default_account_revenue'])
        cls.purchase_discount_account = cls.copy_account(
            cls.company_data['default_account_expense'])
        cls.company.write({
            'global_discount_product_id': cls.discount_product.id,
            'sale_global_discount_account_id': cls.sale_discount_account.id,
            'purchase_global_discount_account_id':
                cls.purchase_discount_account.id,
        })

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _sale_order(self, lines):
        return self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [
                Command.create({
                    'product_id': self.service.id,
                    'name': 'line',
                    'product_uom_qty': 1.0,
                    'price_unit': price,
                    'tax_id': [Command.set(taxes.ids if taxes else [])],
                })
                for price, taxes in lines
            ],
        })

    def _purchase_order(self, lines):
        return self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [
                Command.create({
                    'product_id': self.service.id,
                    'name': 'line',
                    'product_qty': 1.0,
                    'product_uom': self.service.uom_id.id,
                    'price_unit': price,
                    'taxes_id': [Command.set(taxes.ids if taxes else [])],
                })
                for price, taxes in lines
            ],
        })

    def _discount_lines(self, order):
        return order.order_line.filtered('is_global_discount')

    # ------------------------------------------------------------------
    # amounts
    # ------------------------------------------------------------------
    def test_untaxed_order_percentage(self):
        so = self._sale_order([(1000.0, None), (500.0, None)])
        self.assertEqual(so.amount_before_discount, 1500.0)

        so.apply_global_discount(amount=150.0, percentage=10.0)

        discount_lines = self._discount_lines(so)
        self.assertEqual(len(discount_lines), 1)
        self.assertEqual(discount_lines.price_subtotal, -150.0)
        self.assertEqual(so.amount_untaxed, 1350.0)
        self.assertEqual(so.amount_before_discount, 1500.0)
        self.assertEqual(so.global_discount_amount, -150.0)
        self.assertTrue(so.has_global_discount)
        # The line prices themselves are untouched.
        self.assertEqual(
            sorted((so.order_line - discount_lines).mapped('price_unit')),
            [500.0, 1000.0],
        )

    def test_taxed_order_reaches_the_requested_untaxed_amount(self):
        """The tax engine reads a fixed amount as a tax *included* one, so a
        100 discount on a 1000 + 10% order used to take only 90.91 off the
        untaxed total."""
        so = self._sale_order([(1000.0, self.tax_10)])

        so.apply_global_discount(amount=100.0)

        self.assertEqual(so.amount_untaxed, 900.0)
        self.assertEqual(so.amount_tax, 90.0)
        self.assertEqual(so.amount_total, 990.0)
        self.assertEqual(self._discount_lines(so).price_subtotal, -100.0)

    def test_mixed_taxes_are_split_per_tax_combination(self):
        so = self._sale_order([(1000.0, self.tax_10), (500.0, self.tax_20)])

        so.apply_global_discount(amount=150.0, percentage=10.0)

        discount_lines = self._discount_lines(so)
        self.assertEqual(len(discount_lines), 2)
        self.assertEqual(
            sum(discount_lines.mapped('price_subtotal')), -150.0)
        self.assertEqual(
            discount_lines.filtered(lambda l: l.tax_id == self.tax_10)
            .price_subtotal, -100.0)
        self.assertEqual(
            discount_lines.filtered(lambda l: l.tax_id == self.tax_20)
            .price_subtotal, -50.0)
        self.assertEqual(so.amount_untaxed, 1350.0)
        # (1000 - 100) * 10% + (500 - 50) * 20%
        self.assertEqual(so.amount_tax, 180.0)
        # The taxes are named on the lines so the split is readable.
        self.assertTrue(all('%' in name for name in discount_lines.mapped('name')))

    def test_reapply_replaces_the_previous_discount(self):
        so = self._sale_order([(1000.0, None)])

        so.apply_global_discount(amount=100.0)
        so.apply_global_discount(amount=250.0)

        self.assertEqual(len(self._discount_lines(so)), 1)
        self.assertEqual(so.amount_untaxed, 750.0)
        self.assertEqual(so.amount_before_discount, 1000.0)

    def test_remove_restores_the_order(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0)

        so.remove_global_discount()

        self.assertFalse(self._discount_lines(so))
        self.assertEqual(so.amount_untaxed, 1000.0)
        self.assertFalse(so.has_global_discount)

    def test_discount_bounds(self):
        so = self._sale_order([(1000.0, None)])

        with self.assertRaises(UserError):
            so.apply_global_discount(amount=0.0)
        with self.assertRaises(UserError):
            so.apply_global_discount(amount=-10.0)
        with self.assertRaises(UserError):
            so.apply_global_discount(amount=1000.01)
        self.assertFalse(self._discount_lines(so))

        # The whole order can be discounted away.
        so.apply_global_discount(amount=1000.0)
        self.assertEqual(so.amount_untaxed, 0.0)

    def test_cancelled_order_is_refused(self):
        so = self._sale_order([(1000.0, None)])
        so.action_cancel()

        with self.assertRaises(UserError):
            so.apply_global_discount(amount=100.0)

    # ------------------------------------------------------------------
    # confirmed orders
    # ------------------------------------------------------------------
    def test_reapply_on_confirmed_order_empties_the_old_line(self):
        """Core forbids deleting a line of a confirmed order, so the previous
        discount is emptied instead of being deleted."""
        so = self._sale_order([(1000.0, None)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        so.apply_global_discount(amount=250.0)

        discount_lines = self._discount_lines(so)
        self.assertEqual(len(discount_lines), 2)
        self.assertEqual(
            sum(discount_lines.mapped('price_subtotal')), -250.0)
        self.assertEqual(so.amount_untaxed, 750.0)

    def test_remove_on_confirmed_order_empties_the_line(self):
        so = self._sale_order([(1000.0, None)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        so.remove_global_discount()

        self.assertEqual(so.amount_untaxed, 1000.0)
        self.assertFalse(so.has_global_discount)

    # ------------------------------------------------------------------
    # accounting
    # ------------------------------------------------------------------
    def test_invoice_posts_the_discount_on_its_own_account(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        invoice = so._create_invoices()

        discount_aml = invoice.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(len(discount_aml), 1)
        self.assertEqual(discount_aml.account_id, self.sale_discount_account)
        self.assertEqual(discount_aml.price_subtotal, -100.0)
        self.assertEqual(invoice.amount_untaxed, 900.0)
        self.assertEqual(invoice.amount_tax, 90.0)

    def test_credit_note_keeps_the_discount_account(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()
        invoice = so._create_invoices()
        invoice.action_post()

        reversal = invoice._reverse_moves()

        discount_aml = reversal.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(len(discount_aml), 1)
        self.assertEqual(discount_aml.account_id, self.sale_discount_account)

    def test_invoiced_discount_cannot_be_changed(self):
        so = self._sale_order([(1000.0, None)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()
        so._create_invoices()

        with self.assertRaises(UserError):
            so.apply_global_discount(amount=200.0)

    def test_purchase_bill_posts_the_discount_on_its_own_account(self):
        po = self._purchase_order([(1000.0, self.tax_purchase_10)])
        po.apply_global_discount(amount=100.0)

        self.assertEqual(po.amount_untaxed, 900.0)
        self.assertEqual(po.amount_tax, 90.0)

        po.button_confirm()
        po.action_create_invoice()
        bill = po.invoice_ids

        discount_aml = bill.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(len(discount_aml), 1)
        self.assertEqual(discount_aml.account_id, self.purchase_discount_account)
        self.assertEqual(discount_aml.price_subtotal, -100.0)
        self.assertEqual(bill.amount_untaxed, 900.0)

    def test_purchase_discount_line_keeps_the_manual_price_guard(self):
        """A later write on the discount line must not reprice it off the
        product cost: 18.0 keeps the price of a line without vendor price
        once it has one (purchase/models/purchase_order_line.py:353-359)."""
        po = self._purchase_order([(1000.0, None)])
        po.apply_global_discount(amount=100.0)
        discount_line = self._discount_lines(po)

        discount_line.product_qty = 2.0

        self.assertEqual(discount_line.price_unit, -100.0)
        self.assertEqual(po.amount_untaxed, 800.0)

    # ------------------------------------------------------------------
    # wizard
    # ------------------------------------------------------------------
    def test_wizard_keeps_both_inputs_in_sync(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        wizard_model = self.env['order.global.discount'].with_context(
            active_model='sale.order', active_id=so.id)

        with Form(wizard_model) as wizard_form:
            self.assertEqual(wizard_form.base_amount, 1000.0)
            # The dialog opens on the current amount, i.e. on no discount.
            self.assertEqual(wizard_form.new_amount, 1000.0)
            self.assertEqual(wizard_form.discount_amount, 0.0)

            wizard_form.discount_percentage = 10.0
            self.assertEqual(wizard_form.new_amount, 900.0)
            self.assertEqual(wizard_form.discount_amount, 100.0)

            wizard_form.new_amount = 750.0
            self.assertEqual(wizard_form.discount_percentage, 25.0)
            self.assertEqual(wizard_form.discount_amount, 250.0)
        wizard = wizard_form.record

        wizard.action_apply()

        self.assertEqual(so.amount_untaxed, 750.0)

    def test_wizard_new_amount_is_reached_exactly(self):
        """A percentage rounded to two digits would move a large order by far
        more than a rounding unit, so the typed amount drives the discount."""
        so = self._sale_order([(1000000.0, self.tax_10)])
        wizard = self.env['order.global.discount'].with_context(
            active_model='sale.order', active_id=so.id).create({})
        wizard.new_amount = 333333.0

        wizard.action_apply()

        self.assertEqual(so.amount_untaxed, 333333.0)

    def test_wizard_percentage_only(self):
        so = self._sale_order([(1000.0, None)])
        wizard = self.env['order.global.discount'].with_context(
            active_model='sale.order', active_id=so.id).create({
                'discount_percentage': 25.0,
            })

        self.assertEqual(wizard.base_amount, 1000.0)
        self.assertEqual(wizard.discount_amount, 250.0)

        wizard.action_apply()

        self.assertEqual(so.amount_untaxed, 750.0)
        self.assertIn('25', self._discount_lines(so).name)

    def test_wizard_without_any_input_is_refused(self):
        so = self._sale_order([(1000.0, None)])
        wizard = self.env['order.global.discount'].with_context(
            active_model='sale.order', active_id=so.id).create({})

        self.assertEqual(wizard.discount_amount, 0.0)
        with self.assertRaises(UserError):
            wizard.action_apply()

    def test_wizard_remove(self):
        so = self._sale_order([(1000.0, None)])
        so.apply_global_discount(amount=100.0)
        wizard = self.env['order.global.discount'].create(
            {'sale_order_id': so.id})

        self.assertTrue(wizard.has_discount)
        wizard.action_remove()

        self.assertFalse(self._discount_lines(so))

    def test_wizard_on_purchase_order(self):
        po = self._purchase_order([(1000.0, self.tax_purchase_10)])
        wizard = self.env['order.global.discount'].with_context(
            active_model='purchase.order', active_id=po.id).create({
                'discount_percentage': 10.0,
            })

        wizard.action_apply()

        self.assertEqual(po.amount_untaxed, 900.0)
        self.assertEqual(len(self._discount_lines(po)), 1)

    def test_wizard_keeps_the_typed_amount(self):
        # 70,000 on 80,170 is 12.6855...%: the percentage shown is rounded,
        # the amount typed must not be recomputed from that rounding.
        so = self._sale_order([(80170.0, None)])
        wizard_model = self.env['order.global.discount'].with_context(
            active_model='sale.order', active_id=so.id)

        with Form(wizard_model) as wizard_form:
            wizard_form.new_amount = 70000.0
            self.assertAlmostEqual(wizard_form.discount_percentage, 12.69, 2)
            self.assertEqual(wizard_form.new_amount, 70000.0)
            self.assertEqual(wizard_form.discount_amount, 10170.0)
        wizard = wizard_form.record

        wizard.action_apply()

        self.assertEqual(so.amount_untaxed, 70000.0)

    # ------------------------------------------------------------------
    # printed documents
    # ------------------------------------------------------------------
    def test_discount_lines_are_kept_off_the_printed_documents(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0, percentage=10.0)

        printed = so._get_order_lines_to_report()
        self.assertEqual(len(printed), 1)
        self.assertFalse(any(printed.mapped('is_global_discount')))
        self.assertTrue(so.has_global_discount)

        so.action_confirm()
        invoice = so._create_invoices()

        self.assertTrue(any(invoice.invoice_line_ids.mapped('is_global_discount')))
        printed = invoice._get_move_lines_to_report()
        self.assertFalse(any(printed.mapped('is_global_discount')))
        self.assertEqual(invoice.amount_untaxed, 900.0)

    # ------------------------------------------------------------------
    # audit regressions
    # ------------------------------------------------------------------
    def test_discount_account_domain_is_searchable(self):
        """The account fields used a 'deprecated' domain, a field account.account
        no longer has in 19: the settings dropdown crashed on open."""
        for fname in ('sale_global_discount_account_id',
                      'purchase_global_discount_account_id'):
            domain = literal_eval(self.company._fields[fname].domain)
            accounts = self.env['account.account'].search(domain)
            self.assertIn(self.sale_discount_account, accounts)
            self.assertNotIn(
                self.company_data['default_account_receivable'], accounts)

    def test_credited_discount_can_be_changed(self):
        """A credit note made from the invoice nets the invoiced quantity, so
        the discount is no longer invoiced and may be changed again."""
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()
        invoice = so._create_invoices()
        invoice.action_post()
        # Not credited yet: refused, nothing changed.
        with self.assertRaises(UserError):
            so.apply_global_discount(amount=200.0)
        self.assertEqual(so.amount_untaxed, 900.0)

        invoice._reverse_moves().action_post()
        so.apply_global_discount(amount=200.0)

        self.assertEqual(so.amount_untaxed, 800.0)
        self.assertEqual(so.global_discount_amount, -200.0)

    def test_credited_purchase_discount_can_be_changed(self):
        po = self._purchase_order([(1000.0, self.tax_purchase_10)])
        po.apply_global_discount(amount=100.0)
        po.button_confirm()
        po.action_create_invoice()
        bill = po.invoice_ids
        bill.invoice_date = bill.date
        bill.action_post()
        with self.assertRaises(UserError):
            po.remove_global_discount()

        bill._reverse_moves(
            [{'invoice_date': bill.date}]).action_post()
        po.remove_global_discount()

        self.assertFalse(po.has_global_discount)
        self.assertEqual(po.amount_untaxed, 1000.0)

    def test_discount_account_follows_the_fiscal_position(self):
        mapped_account = self.copy_account(self.sale_discount_account)
        fpos = self.env['account.fiscal.position'].create({
            'name': 'Export',
            'account_ids': [Command.create({
                'account_src_id': self.sale_discount_account.id,
                'account_dest_id': mapped_account.id,
            })],
        })
        so = self._sale_order([(1000.0, None)])
        so.fiscal_position_id = fpos
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        invoice = so._create_invoices()

        discount_aml = invoice.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(discount_aml.account_id, mapped_account)

    def test_discount_product_of_another_company_is_refused(self):
        other_company = self.setup_other_company()['company']
        foreign_product = self.env['product.product'].create({
            'name': 'Foreign discount',
            'type': 'service',
            'company_id': other_company.id,
        })
        with self.assertRaises(UserError):
            self.company.global_discount_product_id = foreign_product

    def test_tax_included_prices(self):
        tax_incl = self.env['account.tax'].create({
            'name': 'Sale 10% incl',
            'amount_type': 'percent',
            'amount': 10.0,
            'type_tax_use': 'sale',
            'price_include_override': 'tax_included',
            'company_id': self.company.id,
        })
        so = self._sale_order([(1100.0, tax_incl), (500.0, self.tax_20)])
        self.assertEqual(so.amount_untaxed, 1500.0)

        so.apply_global_discount(amount=150.0)

        self.assertEqual(len(self._discount_lines(so)), 2)
        self.assertEqual(so.amount_untaxed, 1350.0)
        # 10% off both bases: 100 * 0.9 + 100 * 0.9
        self.assertAlmostEqual(so.amount_tax, 180.0, places=2)

    def test_foreign_currency_order(self):
        currency = self.setup_other_currency('EUR')
        so = self._sale_order([(1000.0, self.tax_10)])
        so.pricelist_id = self.env['product.pricelist'].create({
            'name': 'EUR', 'currency_id': currency.id,
        })
        so.order_line.price_unit = 1000.0
        self.assertEqual(so.currency_id, currency)

        so.apply_global_discount(amount=250.0)
        so.action_confirm()
        invoice = so._create_invoices()

        self.assertEqual(invoice.currency_id, currency)
        self.assertEqual(invoice.amount_untaxed, 750.0)
        discount_aml = invoice.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(discount_aml.account_id, self.sale_discount_account)
        self.assertEqual(discount_aml.amount_currency, 250.0)
        self.assertEqual(discount_aml.balance, 125.0)

    def test_down_payment_then_final_invoice(self):
        so = self._sale_order([(1000.0, self.tax_10)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        dp_wizard = self.env['sale.advance.payment.inv'].with_context(
            active_model='sale.order', active_ids=so.ids,
        ).create({'advance_payment_method': 'percentage', 'amount': 50.0})
        dp_invoice = self.env['account.move'].browse(
            dp_wizard.create_invoices()['res_id'])
        dp_invoice.action_post()
        self.assertEqual(dp_invoice.amount_untaxed, 450.0)

        final = so._create_invoices(final=True)

        self.assertEqual(final.amount_untaxed, 450.0)
        discount_aml = final.invoice_line_ids.filtered('is_global_discount')
        self.assertEqual(discount_aml.account_id, self.sale_discount_account)
        self.assertEqual(discount_aml.price_subtotal, -100.0)

    def test_without_discount_account_falls_back_on_the_product(self):
        self.company.sale_global_discount_account_id = False
        so = self._sale_order([(1000.0, None)])
        so.apply_global_discount(amount=100.0)
        so.action_confirm()

        invoice = so._create_invoices()

        discount_aml = invoice.invoice_line_ids.filtered('is_global_discount')
        self.assertTrue(discount_aml.account_id)
        self.assertNotEqual(discount_aml.account_id, self.sale_discount_account)
        self.assertEqual(invoice.amount_untaxed, 900.0)

    # ------------------------------------------------------------------
    # 18.0: the split is computed by the module (no core engine for it)
    # ------------------------------------------------------------------
    def test_rounding_lands_on_the_requested_amount(self):
        """Three tax groups, amounts that do not divide evenly: the rounding
        of each group must not move the untaxed total off the target."""
        tax_0 = self.env['account.tax'].create({
            'name': 'Sale 0%',
            'amount_type': 'percent',
            'amount': 0.0,
            'type_tax_use': 'sale',
            'company_id': self.company.id,
        })
        so = self._sale_order([
            (333.33, self.tax_10), (333.33, self.tax_20), (333.37, tax_0),
        ])
        before = so.amount_untaxed

        so.apply_global_discount(amount=100.01)

        self.assertEqual(len(self._discount_lines(so)), 3)
        self.assertAlmostEqual(so.amount_untaxed, before - 100.01, places=2)

    def test_tax_included_rounding_lands_on_the_requested_amount(self):
        tax_incl = self.env['account.tax'].create({
            'name': 'Sale 12% incl',
            'amount_type': 'percent',
            'amount': 12.0,
            'type_tax_use': 'sale',
            'price_include_override': 'tax_included',
            'company_id': self.company.id,
        })
        so = self._sale_order([(1000.0, tax_incl), (777.77, tax_incl)])
        before = so.amount_untaxed

        so.apply_global_discount(amount=123.45)

        self.assertAlmostEqual(so.amount_untaxed, before - 123.45, places=2)
