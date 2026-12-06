# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_contract_money')
class TestContractMoney(SubcontractBillingCase):
    """What a contract committed, certified, billed and paid."""

    def _bill(self, certificate, post=True):
        action = certificate.action_create_bill()
        bill = self.env['account.move'].browse(action['res_id'])
        if post:
            bill.action_post()
        return bill

    def _pay(self, bill, amount=None):
        wizard = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids)
        wizard.create({'amount': amount} if amount else {})._create_payments()

    def _spc(self, contract, quantity, item=0):
        return self._certificate(
            contract, [(contract.item_ids.sorted('id')[item], quantity)],
            tax_invoice_date='2026-10-31')

    def _figures(self, contract):
        contract.invalidate_recordset()
        return {name: contract[name] for name in (
            'amount_committed', 'amount_certified_net', 'amount_billed',
            'amount_paid', 'amount_to_pay', 'amount_certified_unbilled')}

    def test_figures_follow_certificates_bills_and_payments(self):
        contract = self._contract()
        first = self._spc(contract, 40.0)
        second = self._spc(contract, 20.0)
        net = first.certificate_net + second.certificate_net
        self.assertAlmostEqual(contract.amount_committed, 15750.0, 2)
        figures = self._figures(contract)
        self.assertAlmostEqual(figures['amount_certified_net'], net, 2)
        self.assertEqual(figures['amount_billed'], 0.0)
        self.assertAlmostEqual(figures['amount_certified_unbilled'], net, 2)

        bill = self._bill(first)
        self._pay(bill, 1000.0)
        figures = self._figures(contract)
        self.assertAlmostEqual(figures['amount_billed'], first.certificate_net, 2)
        self.assertAlmostEqual(figures['amount_paid'], 1000.0, 2)
        self.assertAlmostEqual(
            figures['amount_to_pay'], first.certificate_net - 1000.0, 2)
        self.assertAlmostEqual(
            figures['amount_certified_unbilled'], second.certificate_net, 2)
        self.assertAlmostEqual(figures['amount_certified_net'], net, 2)

    def test_figures_of_several_contracts_in_one_read(self):
        one = self._contract()
        two = self._contract()
        self._bill(self._spc(one, 40.0))
        self._spc(two, 10.0)
        (one | two).invalidate_recordset()
        self.assertGreater(one.amount_billed, 0.0)
        self.assertEqual(two.amount_billed, 0.0)
        self.assertGreater(two.amount_certified_unbilled, 0.0)
        self.assertEqual(one.amount_certified_unbilled, 0.0)

    def test_draft_bill_is_not_billed(self):
        contract = self._contract()
        certificate = self._spc(contract, 40.0)
        self._bill(certificate, post=False)
        figures = self._figures(contract)
        self.assertEqual(figures['amount_billed'], 0.0)
        self.assertEqual(figures['amount_paid'], 0.0)
        self.assertAlmostEqual(
            figures['amount_certified_unbilled'], certificate.certificate_net, 2)

    def test_credit_note_by_reversal_nets_the_bill(self):
        """A credit note made with Reverse does not carry the certificate:
        it is found through the bill it reverses."""
        contract = self._contract()
        certificate = self._spc(contract, 40.0)
        bill = self._bill(certificate)
        wizard = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=bill.ids).create({
                'journal_id': bill.journal_id.id, 'reason': "Correction"})
        refund = self.env['account.move'].browse(
            wizard.refund_moves()['res_id'])
        refund.action_post()
        self.assertFalse(refund.construction_request_id)
        figures = self._figures(contract)
        self.assertAlmostEqual(figures['amount_billed'], 0.0, 2)
        self.assertAlmostEqual(figures['amount_paid'], 0.0, 2)
        self.assertAlmostEqual(figures['amount_to_pay'], 0.0, 2)
        self.assertAlmostEqual(
            figures['amount_certified_unbilled'], certificate.certificate_net, 2)

    def test_cancelled_certificate_is_not_counted(self):
        contract = self._contract()
        kept = self._spc(contract, 40.0)
        dropped = self._spc(contract, 20.0)
        self.project.user_id = self.env.user
        action = dropped.action_cancel_certificate()
        self.env[action['res_model']].with_context(**action['context']).create(
            {'reason': "Wrong quantities"}).action_confirm()
        self.assertEqual(dropped.state, 'cancelled')
        figures = self._figures(contract)
        self.assertAlmostEqual(figures['amount_certified_net'], kept.certificate_net, 2)
        self.assertAlmostEqual(
            figures['amount_certified_unbilled'], kept.certificate_net, 2)

    def test_rate_only_contract_has_no_commitment(self):
        contract = self._contract(contract_type='rate_only', items=[
            {'name': "Crane hire", 'quantity': 0.0, 'unit_price': 9000.0,
             'account_id': self.expense_account.id}])
        certificate = self._certificate(
            contract, [(contract.item_ids, 1.0)], tax_invoice_date='2026-10-31')
        figures = self._figures(contract)
        self.assertEqual(figures['amount_committed'], 0.0)
        self.assertAlmostEqual(
            figures['amount_certified_net'], certificate.certificate_net, 2)

    def test_another_contracts_bills_do_not_count(self):
        contract = self._contract()
        other = self._contract()
        self._spc(contract, 40.0)
        bill = self._bill(self._spc(other, 40.0))
        self._pay(bill)
        figures = self._figures(contract)
        self.assertEqual(figures['amount_billed'], 0.0)
        self.assertEqual(figures['amount_paid'], 0.0)
        self.assertGreater(figures['amount_certified_unbilled'], 0.0)

    def test_dashboard_lists_the_contracts_with_their_figures(self):
        if 'construction.project.dashboard' not in self.env:
            self.skipTest("Construction Store is not installed")
        reader = self.env.ref('construction_project.group_project_reader', False)
        if reader:
            self.env.user.write({'group_ids': [Command.link(reader.id)]})
        # The dashboard offers the projects with a bill of quantities or a
        # site store: this one has a store.
        self.env['stock.location'].create({
            'name': "Cedar Store", 'usage': 'internal',
            'construction_project_id': self.project.id})
        contract = self._contract()
        draft = self._contract()
        draft.state = 'draft'
        certificate = self._spc(contract, 40.0)
        bill = self._bill(certificate)
        self._pay(bill, 500.0)
        data = self.env['construction.project.dashboard'].get_dashboard_data(
            project_ids=[self.project.id])
        rows = {row['id']: row for row in data['subcontracts']}
        self.assertIn(contract.id, rows)
        self.assertNotIn(draft.id, rows)
        row = rows[contract.id]
        self.assertAlmostEqual(row['amount_committed'], 15750.0, 2)
        self.assertAlmostEqual(row['amount_certified_net'], certificate.certificate_net, 2)
        self.assertAlmostEqual(row['amount_billed'], certificate.certificate_net, 2)
        self.assertAlmostEqual(row['amount_paid'], 500.0, 2)
        self.assertAlmostEqual(row['amount_to_pay'], certificate.certificate_net - 500.0, 2)
        self.assertEqual(row['partner'], self.partner.name)
        total = data['subcontracts'][-1]
        self.assertTrue(total['is_total'])
        self.assertAlmostEqual(
            total['amount_paid'],
            sum(r['amount_paid'] for r in data['subcontracts'][:-1]), 2)
