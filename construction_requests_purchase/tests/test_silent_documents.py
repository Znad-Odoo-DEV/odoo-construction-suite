# -*- coding: utf-8 -*-
from odoo import Command
from odoo.tests import tagged

from .common import SubcontractBillingCase


@tagged('post_install', '-at_install', 'construction_silent_documents')
class TestSilentDocuments(SubcontractBillingCase):
    """The two buttons leave no message, notice, notification or email."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The buyer of the order and the bill's responsible are other people,
        # so the "assigned to you" path is the one exercised.
        cls.buyer, cls.biller = cls.env['res.users'].create([
            {'name': "Silent Buyer", 'login': "silent_buyer",
             'email': "buyer@example.com", 'notification_type': 'email'},
            {'name': "Silent Biller", 'login': "silent_biller",
             'email': "biller@example.com", 'notification_type': 'email'},
        ])
        cls.partner.write({'buyer_id': cls.buyer.id, 'user_id': cls.biller.id})
        defaults = cls.env['ir.default'].sudo()
        defaults.set('purchase.order', 'user_id', cls.buyer.id)
        defaults.set('account.move', 'invoice_user_id', cls.biller.id)

    def _counts(self):
        return tuple(self.env[model].sudo().search_count([])
                     for model in ('mail.message', 'mail.notification',
                                   'mail.mail'))

    def test_purchase_order_button_is_silent(self):
        contract = self._contract()
        self._agreement(contract)
        before = self._counts()
        contract.action_create_purchase_order()
        order = contract.purchase_order_id
        self.assertEqual(order.state, 'purchase')
        self.assertEqual(order.user_id, self.buyer)
        self.assertEqual(self._counts(), before)
        # adding items later through the same button is silent as well
        contract.write({'item_ids': [Command.create({
            'name': "Screed", 'quantity': 5.0, 'unit_price': 20.0})]})
        before = self._counts()
        contract.action_create_purchase_order()
        self.assertEqual(len(order.order_line), 3)
        self.assertEqual(self._counts(), before)

    def test_bill_button_is_silent(self):
        contract = self._contract()
        self._agreement(contract)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(contract, [(blockwork, 20.0)])
        before = self._counts()
        action = certificate.action_create_bill()
        bill = self.env['account.move'].browse(action['res_id'])
        self.assertEqual(bill.invoice_user_id, self.biller)
        self.assertEqual(contract.purchase_order_id.order_line[0].qty_received, 20.0)
        self.assertEqual(self._counts(), before)

    def test_outside_the_buttons_messages_are_written(self):
        contract = self._contract()
        contract.action_create_purchase_order()
        order = contract.purchase_order_id
        before = self._counts()[0]
        order.message_post(body="A note")
        self.assertEqual(self._counts()[0], before + 1)
        # the same order's received quantity is still tracked by Odoo
        line = order.order_line[0]
        before = self._counts()[0]
        line.qty_received = 3.0
        self.assertEqual(self._counts()[0], before + 1)
        # a manual order made from an agreement still says where it came from
        agreement = self._agreement(contract)
        before = self._counts()[0]
        other = self.env['purchase.order'].create({
            'partner_id': self.partner.id, 'requisition_id': agreement.id})
        self.assertGreater(self._counts()[0], before)
        before = self._counts()[0]
        other.write({'order_line': [Command.create({
            'product_id': self.generic.id, 'product_qty': 1.0,
            'price_unit': 1.0})]})
        other.button_confirm()
        self.assertEqual(other.state, 'purchase')
        # a line added to a confirmed order is said on it
        before = self._counts()[0]
        other.write({'order_line': [Command.create({
            'product_id': self.generic.id, 'product_qty': 2.0,
            'price_unit': 1.0})]})
        self.assertGreater(self._counts()[0], before)

    def test_bill_button_keeps_an_automation_activity_but_not_its_notice(self):
        # Automated Actions is the customer's, not a dependency of this module
        if 'base.automation' not in self.env.registry:
            self.skipTest("base_automation is not installed")
        reviewer = self.env['res.users'].create({
            'name': "Silent Reviewer", 'login': "silent_reviewer",
            'email': "reviewer@example.com", 'notification_type': 'inbox'})
        activity_type = self.env.ref('mail.mail_activity_data_todo')
        model = self.env['ir.model']._get('account.move')
        action = self.env['ir.actions.server'].create({
            'name': "Check & Review (test)", 'model_id': model.id,
            'state': 'next_activity', 'activity_type_id': activity_type.id,
            'activity_summary': "Check & Review",
            'activity_user_type': 'specific',
            'activity_user_id': reviewer.id})
        self.env['base.automation'].create({
            'name': "Notify Check & Review (test)", 'model_id': model.id,
            'trigger': 'on_create_or_write', 'action_server_ids': [
                Command.link(action.id)]})
        contract = self._contract()
        self._agreement(contract)
        blockwork = contract.item_ids.sorted('id')[0]
        certificate = self._certificate(contract, [(blockwork, 20.0)])
        before = self._counts()
        result = certificate.action_create_bill()
        bill = self.env['account.move'].browse(result['res_id'])
        self.assertEqual(self._counts(), before)
        activity = bill.activity_ids.filtered(
            lambda a: a.summary == "Check & Review")
        self.assertTrue(activity)
        self.assertEqual(activity.user_id, reviewer)
