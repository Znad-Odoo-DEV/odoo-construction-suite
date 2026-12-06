# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.construction_requests_subcontract.tests.common_materials import MaterialsIssueMixin

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_spc_cancel')
class TestCancelApprovedCertificate(MaterialsIssueMixin, SubcontractBillingCase):
    """An approved certificate is cancelled by the project's manager, with a
    reason, and what it produced goes back."""

    def setUp(self):
        super().setUp()
        self._stock_setup()
        self.company.construction_subcontract_material_account_id = \
            self.env['account.account'].create({
                'code': '122950', 'name': "Materials recoverable",
                'account_type': 'asset_current'})
        base = self.env.ref('base.group_user')
        approver = self.env.ref('construction_requests.group_request_approver')
        Users = self.env['res.users'].with_context(no_reset_password=True)
        self.manager = Users.create({
            'name': "Project Manager", 'login': 'spc_cancel_pm',
            'email': 'pm@example.com',
            'group_ids': [Command.set([base.id, approver.id])]})
        self.other = Users.create({
            'name': "Plain Approver", 'login': 'spc_cancel_other',
            'email': 'other@example.com',
            'group_ids': [Command.set([base.id, approver.id])]})
        self.project.user_id = self.manager
        self.contract = self._contract()
        self.issue = self._issue(self.contract, 2.0)
        self.blockwork = self.contract.item_ids.sorted('id')[0]
        self.certificate = self._certificate(
            self.contract, [(self.blockwork, 40.0)],
            certificate_date=self._today())

    def _order_line(self):
        return self.contract.purchase_order_id.order_line.filtered(
            lambda line: line.construction_item_id == self.blockwork)

    def _bill(self):
        return self.env['account.move'].browse(
            self.certificate.action_create_bill()['res_id'])

    def _cancel(self, user, reason="Wrong quantities"):
        certificate = self.certificate.with_user(user)
        action = certificate.action_cancel_certificate()
        wizard = self.env[action['res_model']].with_user(user).with_context(
            **action['context']).create({'reason': reason})
        return wizard.action_confirm()

    def _credit_note(self, bill):
        wizard = self.env['account.move.reversal'].with_context(
            active_model='account.move', active_ids=bill.ids).create({
                'journal_id': bill.journal_id.id, 'reason': "Correction"})
        refund = self.env['account.move'].browse(wizard.refund_moves()['res_id'])
        refund.action_post()
        return refund

    def test_manager_cancels_with_a_reason(self):
        self.assertEqual(self.certificate.certificate_materials, 60.0)
        self.assertTrue(self.issue.move_ids.construction_certificate_id)
        bill = self._bill()
        bill.button_cancel()
        self.assertEqual(self._order_line().qty_received, 40.0)
        self.assertEqual(
            self.certificate.certificate_line_ids.construction_qty_received, 40.0)
        self._cancel(self.manager)
        self.assertEqual(self.certificate.state, 'cancelled')
        body = self.env['mail.message'].search([
            ('model', '=', 'construction.request'), ('res_id', '=', self.certificate.id),
            ('body', 'ilike', 'Wrong quantities')])
        self.assertIn("Cancelled by Project Manager", body.body)
        self.assertEqual(self._order_line().qty_received, 0.0)
        self.assertEqual(
            self.certificate.certificate_line_ids.construction_qty_received, 0.0)
        self.assertFalse(self.issue.move_ids.construction_certificate_id)
        # the figures that follow approved certificates let go of it
        self.contract.invalidate_recordset()
        self.assertEqual(self.contract.amount_certified, 0.0)
        self.assertEqual(self.contract.retention_held, 0.0)
        self.assertEqual(self.blockwork.sector_ids.quantity_certified, 0.0)
        # the issue is deducted by a later certificate
        later = self._certificate(
            self.contract, [(self.blockwork, 10.0)],
            certificate_date=self._today())
        self.assertEqual(later.certificate_materials, 60.0)

    def test_without_a_bill_the_work_was_never_received(self):
        self._cancel(self.manager)
        self.assertEqual(self.certificate.state, 'cancelled')
        self.assertEqual(self._order_line().qty_received, 0.0)

    def test_administrator_may_cancel(self):
        self._cancel(self.env.user)
        self.assertEqual(self.certificate.state, 'cancelled')

    def test_plain_approver_is_refused(self):
        self._refused(UserError, "project's manager",
                      lambda: self._cancel(self.other))
        self.assertEqual(self.certificate.state, 'approved')
        # nor through the plain cancel
        self._refused(UserError, "project's manager",
                      self.certificate.with_user(self.other).action_cancel)
        self.assertEqual(self.certificate.state, 'approved')

    def test_a_reason_is_required(self):
        action = self.certificate.with_user(self.manager).action_cancel_certificate()
        with self.assertRaises(Exception):
            self.env[action['res_model']].with_user(self.manager).with_context(
                **action['context']).create({'reason': False})
        self._refused(UserError, "Say why",
                      lambda: self._cancel(self.manager, reason="   "))
        self.assertEqual(self.certificate.state, 'approved')

    def test_draft_bill_is_cancelled_with_it(self):
        bill = self._bill()
        self.assertEqual(bill.state, 'draft')
        self._cancel(self.manager)
        self.assertEqual(bill.state, 'cancel')
        self.assertEqual(self.certificate.state, 'cancelled')
        self.assertEqual(self._order_line().qty_received, 0.0)
        self.certificate.invalidate_recordset()
        self.assertFalse(self.certificate.construction_has_bill)

    def test_posted_bill_is_refused_until_credited(self):
        bill = self._bill()
        bill.invoice_date = self._today()
        bill.action_post()
        self._refused(UserError, "credit note",
                      lambda: self._cancel(self.manager))
        self.assertEqual(self.certificate.state, 'approved')
        self.assertEqual(bill.state, 'posted')
        self.assertEqual(self._order_line().qty_received, 40.0)
        self.assertEqual(self.certificate.certificate_line_ids.construction_qty_received, 40.0)

        self._credit_note(bill)
        self.assertEqual(bill.payment_state, 'reversed')
        self.certificate.invalidate_recordset()
        self.assertFalse(self.certificate.construction_has_bill)
        self._cancel(self.manager)
        self.assertEqual(self.certificate.state, 'cancelled')
        self.assertEqual(self.certificate.construction_bill_payment_state, False)
        self.assertEqual(self._order_line().qty_received, 0.0)
        self.assertEqual(bill.state, 'posted')
