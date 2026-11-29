# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_spc_bill')
class TestCertificateBill(SubcontractBillingCase):
    """An approved certificate makes the bill the accountant used to type."""

    def _bill(self, certificate):
        action = certificate.action_create_bill()
        bill = self.env['account.move'].browse(action['res_id'])
        self.assertEqual(bill.construction_request_id, certificate)
        return bill

    def _line(self, bill, account):
        return bill.invoice_line_ids.filtered(lambda l: l.account_id == account)

    def _assert_matches(self, bill, certificate):
        self.assertEqual(bill.state, 'draft')
        self.assertEqual(bill.move_type, 'in_invoice')
        self.assertAlmostEqual(bill.amount_untaxed, certificate.certificate_subtotal, 2)
        self.assertAlmostEqual(bill.amount_tax, certificate.certificate_vat, 2)
        self.assertAlmostEqual(bill.amount_total, certificate.certificate_net, 2)

    def test_unit_price_certificate(self):
        contract = self._contract(
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_amount=5000.0,
            advance_recovery_percent=20.0)
        blockwork, plaster = contract.item_ids.sorted('id')
        certificate = self._certificate(
            contract, [(blockwork, 40.0), (plaster, 2.5)],
            tax_invoice_date='2026-11-04')
        self.assertAlmostEqual(certificate.certificate_net, 3307.5, 2)
        messages = self._messages(certificate)

        bill = self._bill(certificate)
        order = contract.purchase_order_id
        self.assertEqual(order.state, 'purchase')
        by_item = {line.construction_item_id: line for line in order.order_line}
        self.assertEqual(by_item[blockwork].qty_received, 40.0)
        self.assertEqual(by_item[plaster].qty_received, 2.5)
        self.assertEqual(by_item[blockwork].qty_invoiced, 40.0)

        self._assert_matches(bill, certificate)
        self.assertEqual(bill.partner_id, self.partner)
        # the subcontractor's tax invoice date, not the certificate's
        self.assertEqual(str(bill.invoice_date), '2026-11-04')
        self.assertEqual(bill.ref, certificate.invoice_ref)
        self.assertEqual(bill.invoice_origin, certificate.name)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertIn(bill, order.invoice_ids)
        work = bill.invoice_line_ids.filtered('purchase_line_id').sorted('id')
        self.assertEqual(work.mapped('quantity'), [40.0, 2.5])
        self.assertEqual(work.mapped('price_unit'), [50.0, 1000.0])
        self.assertEqual(work[0].account_id, self.expense_account)
        for line in work:
            self.assertEqual(line.analytic_distribution,
                             {str(self.analytic.id): 100.0})
            self.assertEqual(line.tax_ids, self.vat)
        retention = self._line(bill, self.retention_account)
        self.assertAlmostEqual(retention.credit, 450.0, 2)
        self.assertEqual(retention.tax_ids, self.vat)
        recovery = self._line(bill, self.advance_account)
        self.assertAlmostEqual(recovery.credit, 900.0, 2)
        # no rounding to adjust: the lines are the certificate
        self.assertEqual(len(bill.invoice_line_ids), 4)

        certificate.invalidate_recordset()
        self.assertTrue(certificate.construction_has_bill)
        self.assertEqual(certificate.construction_bill_payment_state, 'not_paid')
        self.assertEqual(certificate.purchase_bill_count, 1)
        # the certificate says nothing; the bill and the order are Odoo's own
        self.assertEqual(self._messages(certificate), messages)

    def test_progress_contract_receives_the_grossed_up_work(self):
        contract = self._contract(
            on_progressive=True, progressive_percent=0.65,
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_recovery_percent=20.0,
            advance_amount=100000.0,
            items=[{'name': "Doors", 'quantity': 46.0, 'unit_price': 7080.0,
                    'account_id': self.expense_account.id}])
        doors = contract.item_ids
        certificate = self._certificate(contract, [
            {'item': doors, 'quantity': 46.0, 'percent': 11.0}])
        self.assertAlmostEqual(certificate.certificate_payable, 55115.08, 2)
        self.assertAlmostEqual(certificate.certificate_subtotal, 40509.58, 2)
        self.assertAlmostEqual(certificate.certificate_net, 42535.06, 2)

        bill = self._bill(certificate)
        # 46 doors x 11% / 0.65 = 7.7846: the doors' worth of what is billed
        order_line = contract.purchase_order_id.order_line
        self.assertEqual(order_line.qty_received, 7.78)
        self.assertEqual(certificate.certificate_line_ids.construction_qty_received, 7.78)
        work = bill.invoice_line_ids.filtered('purchase_line_id')
        self.assertEqual(work.quantity, 7.78)
        self.assertEqual(work.price_unit, 7080.0)
        # the cents the rounded quantity leaves, on the item's account
        adjustment = bill.invoice_line_ids.filtered(
            lambda l: not l.purchase_line_id and l.account_id == self.expense_account)
        self.assertAlmostEqual(adjustment.price_unit, 32.68, 2)
        self.assertEqual(adjustment.analytic_distribution,
                         {str(self.analytic.id): 100.0})
        self.assertAlmostEqual(
            sum((work | adjustment).mapped('price_subtotal')),
            certificate.certificate_payable, 2)
        self._assert_matches(bill, certificate)

    def test_advance_payment_certificate(self):
        contract = self._contract(
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_amount=10000.0,
            advance_recovery_percent=20.0)
        contract.action_create_purchase_order()
        certificate = self._certificate(contract, [
            {'item': contract.item_ids[0], 'quantity': 1.0,
             'price': 10000.0, 'advance': True}])
        bill = self._bill(certificate)
        self.assertEqual(len(bill.invoice_line_ids), 1)
        line = bill.invoice_line_ids
        self.assertEqual(line.account_id, self.advance_account)
        self.assertAlmostEqual(line.debit, 10000.0, 2)
        self.assertEqual(line.tax_ids, self.vat)
        self.assertFalse(line.purchase_line_id)
        self.assertEqual(
            contract.purchase_order_id.order_line.mapped('qty_received'), [0.0, 0.0])
        self.assertAlmostEqual(bill.amount_total, 10500.0, 2)
        self._assert_matches(bill, certificate)

    def test_recovery_never_takes_the_advance_account_past_nothing(self):
        # 10,000 drawn and recovered at 50%: the second certificate takes
        # 7,500, and the third's 50% of 15,000 would be 7,500 more, of which
        # 2,500 is left. The advance account ends at nothing instead of 5,000
        # in credit.
        contract = self._contract(
            has_advance=True, advance_recovery_percent=50.0,
            items=[{'name': "Blockwork", 'quantity': 1000.0, 'unit_price': 50.0,
                    'account_id': self.expense_account.id}])
        blockwork = contract.item_ids
        advance = self._certificate(contract, [
            {'item': blockwork, 'quantity': 1.0, 'price': 10000.0,
             'advance': True}], tax_invoice_date='2026-10-01')
        certificates = advance | self._certificate(
            contract, [(blockwork, 300.0)], tax_invoice_date='2026-10-15')
        last = self._certificate(contract, [(blockwork, 300.0)],
                                 tax_invoice_date='2026-10-31')
        certificates |= last
        self.assertAlmostEqual(last.certificate_advance_recovery, 2500.0, 2)
        for certificate in certificates:
            bill = self._bill(certificate)
            self._assert_matches(bill, certificate)
            bill.action_post()
        self.assertAlmostEqual(
            self._line(bill, self.advance_account).credit, 2500.0, 2)
        balance = sum(self.env['account.move.line'].search(
            [('account_id', '=', self.advance_account.id),
             ('parent_state', '=', 'posted')]).mapped('balance'))
        self.assertAlmostEqual(balance, 0.0, 2)
        contract.invalidate_recordset()
        self.assertAlmostEqual(contract.advance_balance, 0.0, 2)

    def test_terms_typed_later_leave_a_billed_certificate_as_billed(self):
        # The advance typed on the contract after a certificate was approved
        # and billed - an old contract put right - would cap its recovery at
        # 100 and move its net away from the posted bill. Approved, it is
        # locked: it stays what it was billed at.
        contract = self._contract(
            has_retention=True, retention_percent=10.0,
            has_advance=True, advance_recovery_percent=20.0)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(
            contract, [(blockwork, 40.0)], tax_invoice_date='2026-10-31')
        self.assertTrue(certificate.certificate_locked)
        self.assertAlmostEqual(certificate.certificate_advance_recovery, 400.0, 2)
        bill = self._bill(certificate)
        bill.action_post()
        figures = {name: certificate[name] for name in (
            'certificate_retention', 'certificate_advance_recovery',
            'certificate_subtotal', 'certificate_vat', 'certificate_net')}
        contract.write({'advance_amount': 100.0, 'retention_percent': 5.0})
        self.env.flush_all()
        certificate.invalidate_recordset()
        self.assertEqual(
            {name: certificate[name] for name in figures}, figures)
        self.assertAlmostEqual(bill.amount_total, certificate.certificate_net, 2)
        self.assertAlmostEqual(
            bill.amount_untaxed, certificate.certificate_subtotal, 2)
        # what was recovered already is more than the 100 now typed: the
        # next certificate recovers nothing
        later = self._certificate(contract, [(blockwork, 20.0)])
        self.assertEqual(later.certificate_advance_recovery, 0.0)

    def test_locked_certificate_bills_its_certified_figures(self):
        contract = self._contract(has_retention=True, retention_percent=10.0)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(contract, [(blockwork, 20.0)])
        # what an old rule certified: not what the lines come to today
        certificate.with_context(tracking_disable=True, mail_notrack=True).write({
            'certificate_gross': 1000.0, 'certificate_payable': 1012.5,
            'certificate_retention': 77.0, 'certificate_advance_recovery': 33.0,
            'certificate_subtotal': 902.5, 'certificate_vat': 45.13,
            'certificate_net': 947.63, 'certificate_locked': True,
        })
        bill = self._bill(certificate)
        work = bill.invoice_line_ids.filtered('purchase_line_id')
        self.assertEqual((work.quantity, work.price_unit), (20.0, 50.0))
        adjustment = bill.invoice_line_ids.filtered(
            lambda l: not l.purchase_line_id and l.account_id == self.expense_account)
        self.assertAlmostEqual(adjustment.price_unit, 12.5, 2)
        self.assertAlmostEqual(self._line(bill, self.retention_account).credit, 77.0, 2)
        self.assertAlmostEqual(self._line(bill, self.advance_account).credit, 33.0, 2)
        self.assertAlmostEqual(bill.amount_untaxed, 902.5, 2)
        self.assertAlmostEqual(bill.amount_total, 947.63, 2)

    def test_locked_figures_that_do_not_add_up_are_refused(self):
        contract = self._contract()
        certificate = self._certificate(contract, [(contract.item_ids[0], 20.0)])
        certificate.with_context(tracking_disable=True, mail_notrack=True).write({
            'certificate_payable': 1000.0, 'certificate_subtotal': 700.0,
            'certificate_vat': 35.0, 'certificate_net': 735.0,
            'certificate_locked': True,
        })
        self._refused(UserError, "do not add up",
                      certificate.action_create_bill)
        self.assertFalse(self.env['account.move'].search_count(
            [('construction_request_id', '=', certificate.id)]))

    def test_rate_only_contract(self):
        contract = self._contract(contract_type='rate_only', items=[
            {'name': "Crane hire", 'quantity': 0.0, 'unit_price': 9000.0,
             'account_id': self.expense_account.id}])
        certificate = self._certificate(contract, [(contract.item_ids, 1.196)])
        self.assertAlmostEqual(certificate.certificate_gross, 10764.0, 2)
        bill = self._bill(certificate)
        order_line = contract.purchase_order_id.order_line
        self.assertEqual(order_line.product_qty, 0.0)
        self.assertEqual(order_line.qty_received, 1.2)
        self.assertEqual(order_line.qty_invoiced, 1.2)
        self._assert_matches(bill, certificate)

    def test_second_certificate_bills_only_its_own_work(self):
        contract = self._contract()
        blockwork = contract.item_ids.sorted('id')[0]
        first = self._bill(self._certificate(contract, [(blockwork, 40.0)]))
        second_certificate = self._certificate(contract, [(blockwork, 30.0)])
        second = self._bill(second_certificate)
        order_line = contract.purchase_order_id.order_line.filtered(
            lambda l: l.construction_item_id == blockwork)
        self.assertEqual(order_line.qty_received, 70.0)
        self.assertEqual(order_line.qty_invoiced, 70.0)
        self.assertEqual(first.invoice_line_ids.quantity, 40.0)
        self.assertEqual(second.invoice_line_ids.quantity, 30.0)
        self._assert_matches(second, second_certificate)
        self.assertEqual(len(contract.purchase_order_id.invoice_ids), 2)

    def test_billed_again_after_cancel_receives_nothing_more(self):
        contract = self._contract()
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(contract, [(blockwork, 40.0)])
        self._bill(certificate).button_cancel()
        certificate.invalidate_recordset()
        self.assertFalse(certificate.construction_has_bill)
        bill = self._bill(certificate)
        order_line = contract.purchase_order_id.order_line.filtered(
            lambda l: l.construction_item_id == blockwork)
        self.assertEqual(order_line.qty_received, 40.0)
        self.assertEqual(order_line.qty_invoiced, 40.0)
        self.assertEqual(bill.invoice_line_ids.quantity, 40.0)

    def test_penalty(self):
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)],
            has_penalty=True, certificate_penalty=150.0,
            penalty_reason="Late handover")
        self._refused(UserError, "penalties",
                      certificate.action_create_bill)
        self.company.construction_penalty_account_id = self.penalty_account
        bill = self._bill(certificate)
        penalty = self._line(bill, self.penalty_account)
        self.assertAlmostEqual(penalty.credit, 150.0, 2)
        self.assertEqual(penalty.analytic_distribution,
                         {str(self.analytic.id): 100.0})
        self._assert_matches(bill, certificate)

    def test_penalty_on_a_balance_sheet_account_has_no_analytic(self):
        # Only a cost or income line slices the job's profit and loss.
        payable = self.env['account.account'].create({
            'code': '203901', 'name': "Penalties withheld",
            'account_type': 'liability_current'})
        self.company.construction_penalty_account_id = payable
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)],
            has_penalty=True, certificate_penalty=150.0,
            penalty_reason="Late handover")
        bill = self._bill(certificate)
        penalty = self._line(bill, payable)
        self.assertAlmostEqual(penalty.credit, 150.0, 2)
        self.assertFalse(penalty.analytic_distribution)
        self._assert_matches(bill, certificate)

    def test_no_tax_invoice_date_leaves_the_bill_undated(self):
        # The certificate date is when the work was measured, not a tax
        # point: without the tax invoice's date the accountant dates the
        # bill, and Odoo refuses to post it until he has.
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)])
        self.assertFalse(certificate.tax_invoice_date)
        bill = self._bill(certificate)
        self.assertFalse(bill.invoice_date)
        self._assert_matches(bill, certificate)
        self._refused(UserError, "date", bill.action_post)
        self.assertEqual(bill.state, 'draft')
        bill.invoice_date = '2026-11-02'
        bill.action_post()
        self.assertEqual(bill.state, 'posted')
        self.assertEqual(str(bill.invoice_date), '2026-11-02')
        # the accounting date is Odoo's: never before the bill's own date
        self.assertGreaterEqual(bill.date, bill.invoice_date)

    def test_tax_lock_date_moves_the_accounting_date_only(self):
        # A late tax invoice of a quarter already filed: the bill keeps the
        # invoice's date, and Odoo posts it in the first open period.
        self.company.tax_lock_date = '2026-10-31'
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)],
            tax_invoice_date='2026-10-20')
        bill = self._bill(certificate)
        self.assertEqual(str(bill.invoice_date), '2026-10-20')
        self.assertGreater(str(bill.date), '2026-10-31')

    def test_payment_state(self):
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)],
            tax_invoice_date='2026-10-31')
        bill = self._bill(certificate)
        bill.action_post()
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({'amount': 1000.0})._create_payments()
        certificate.invalidate_recordset()
        self.assertEqual(certificate.construction_bill_payment_state, 'partial')
        self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({})._create_payments()
        certificate.invalidate_recordset()
        self.assertEqual(certificate.construction_bill_payment_state, 'paid')

    def test_vat_rounded_per_line_is_the_certificate_vat(self):
        # three lines of 10.10: 0.505 VAT each rounds to 0.51, while the
        # certificate charges 5% of 30.30 once: 1.52
        contract = self._contract(items=[
            {'name': name, 'quantity': 10.0, 'unit_price': 10.10}
            for name in ("Lintel", "Sill", "Coping")])
        certificate = self._certificate(
            contract, [(item, 1.0) for item in contract.item_ids])
        self.assertAlmostEqual(certificate.certificate_vat, 1.52, 2)
        bill = self._bill(certificate)
        per_line = sum(round(line.price_subtotal * 0.05 + 1e-9, 2)
                       for line in bill.invoice_line_ids)
        self.assertAlmostEqual(per_line, 1.53, 2)
        self._assert_matches(bill, certificate)

    def test_retention_released_is_debited_back(self):
        contract = self._contract(has_retention=True, retention_percent=10.0)
        blockwork, plaster = contract.item_ids.sorted('id')
        # 300 + 200 held on an earlier certificate, for this one to release
        self._certificate(contract, [(blockwork, 60.0), (plaster, 2.0)])
        certificate = self._certificate(contract, [
            (blockwork, 40.0),
            {'item': blockwork, 'quantity': 1.0, 'price': 500.0,
             'release': True}])
        self.assertAlmostEqual(certificate.certificate_subtotal, 2300.0, 2)
        bill = self._bill(certificate)
        # the release is money, not work: nothing more is received
        order_line = contract.purchase_order_id.order_line.filtered(
            lambda l: l.construction_item_id == blockwork)
        self.assertEqual(order_line.qty_received, 40.0)
        retention = self._line(bill, self.retention_account).sorted('balance')
        self.assertAlmostEqual(retention[0].credit, 200.0, 2)
        self.assertAlmostEqual(retention[1].debit, 500.0, 2)
        self.assertEqual(retention[1].tax_ids, self.vat)
        self.assertFalse(retention.purchase_line_id)
        self._assert_matches(bill, certificate)

    def test_retention_released_alone(self):
        contract = self._contract(has_retention=True, retention_percent=10.0)
        blockwork, plaster = contract.item_ids.sorted('id')
        # 500 + 600 held on an earlier certificate, for two releases of 500
        self._certificate(contract, [(blockwork, 100.0), (plaster, 6.0)])
        certificate = self._certificate(contract, [
            {'item': contract.item_ids[0], 'quantity': 1.0, 'price': 500.0,
             'release': True}])
        bill = self._bill(certificate)
        line = bill.invoice_line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.account_id, self.retention_account)
        self.assertAlmostEqual(line.debit, 500.0, 2)
        self.assertAlmostEqual(bill.amount_total, 525.0, 2)
        self._assert_matches(bill, certificate)
        contract.retention_account_id = False
        other = self._certificate(contract, [
            {'item': contract.item_ids[0], 'quantity': 1.0, 'price': 500.0,
             'release': True}])
        self._refused(UserError, "releases retention",
                      other.action_create_bill)

    def test_accountant_without_purchase_or_subcontract_rights_bills(self):
        # The accountant sees certificates and bills vendors, and has no
        # right to raise orders or to open subcontracts: the order is made
        # for him from the contract's items, and the bill is his.
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)])
        accountant = self.env['res.users'].create({
            'name': "Accountant", 'login': 'construction_accountant_bills',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('account.group_account_invoice').id,
                self.env.ref('construction_requests.group_request_approver').id])],
        })
        self.assertFalse(accountant.has_group('purchase.group_purchase_user'))
        self.assertFalse(accountant.has_group('construction_subcontract.group_subcontract_user'))
        action = certificate.with_user(accountant).action_create_bill()
        bill = self.env['account.move'].browse(action['res_id'])
        self.assertEqual(bill.create_uid, accountant)
        self.assertEqual(contract.purchase_order_id.order_line.mapped('qty_received'),
                         [40.0, 0.0])
        self._assert_matches(bill, certificate)

    # ------------------------------------------------------------------
    # refused
    # ------------------------------------------------------------------
    def test_no_retention_account_is_refused(self):
        contract = self._contract(
            has_retention=True, retention_percent=10.0,
            retention_account_id=False)
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)])
        self._refused(UserError, "no retention account",
                      certificate.action_create_bill)
        contract.invalidate_recordset()
        certificate.invalidate_recordset()
        self.assertFalse(contract.purchase_order_id)
        self.assertFalse(certificate.construction_has_bill)
        self.assertFalse(self.env['account.move'].search_count(
            [('construction_request_id', '=', certificate.id)]))

    def test_billed_once(self):
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)])
        self._bill(certificate)
        certificate.invalidate_recordset()
        self.assertTrue(certificate.construction_has_bill)
        self._refused(UserError, "billed already",
                      certificate.action_create_bill)
        self.assertEqual(self.env['account.move'].search_count(
            [('construction_request_id', '=', certificate.id)]), 1)

    def test_not_approved_is_refused(self):
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)], approve=False)
        self.assertNotEqual(certificate.state, 'approved')
        self._refused(UserError, "not approved",
                      certificate.action_create_bill)
        self.assertFalse(contract.purchase_order_id)

    def test_only_somebody_who_bills_can_bill(self):
        contract = self._contract()
        certificate = self._certificate(
            contract, [(contract.item_ids.sorted('id')[0], 40.0)])
        user = self.env['res.users'].create({
            'name': "Quantity Surveyor", 'login': 'construction_qs_no_billing',
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id,
                self.env.ref('construction_requests.group_request_approver').id])],
        })
        with self.assertRaises(AccessError):
            certificate.with_user(user).action_create_bill()
        self.assertFalse(contract.purchase_order_id)
