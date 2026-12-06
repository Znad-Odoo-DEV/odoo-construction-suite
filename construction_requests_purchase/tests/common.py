# -*- coding: utf-8 -*-
"""A subcontractor, his project, the accounts and the VAT a bill needs.

Community has no UAE chart, so the accounts and the 5% purchase tax are made
here, named as the chart names them, and the company rounds its VAT per line
as the UAE chart sets it.
"""
from odoo import Command
from odoo.tests import TransactionCase

from odoo.addons.construction_requests_subcontract.tests.test_certified import approve_certificate


class SubcontractBillingCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.tax_calculation_rounding_method = 'round_per_line'
        # The rights the office's accountant and buyer hold between them.
        groups = cls.env['res.groups']
        for xmlid in ('account.group_account_invoice',
                      'purchase.group_purchase_user',
                      'construction_subcontract.group_subcontract_manager',
                      'construction_requests.group_request_pe_review',
                      'construction_requests.group_request_hr_review',
                      'construction_requests.group_request_approver'):
            groups |= cls.env.ref(xmlid)
        cls.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})

        Account = cls.env['account.account']
        cls.expense_account = Account.create({
            'code': '510901', 'name': "Subcontract Works - Civil",
            'account_type': 'expense'})
        cls.retention_account = Account.create({
            'code': '230901', 'name': "Retention from Contractors - Cedar",
            'account_type': 'liability_current'})
        cls.advance_account = Account.create({
            'code': '122901', 'name': "Advance - Cedar",
            'account_type': 'asset_prepayments'})
        cls.penalty_account = Account.create({
            'code': '420901', 'name': "Subcontract Penalties",
            'account_type': 'income_other'})
        cls.vat = cls.env['account.tax'].create({
            'name': "VAT 5% (test)", 'amount': 5.0, 'amount_type': 'percent',
            'type_tax_use': 'purchase', 'sequence': 1})

        project_plan, _other_plans = cls.env['account.analytic.plan']._get_all_plans()
        cls.analytic = cls.env['account.analytic.account'].create({
            'name': "Cedar Tower", 'plan_id': project_plan.id})
        cls.project = cls.env['project.project'].create({
            'name': "Cedar Tower", 'account_id': cls.analytic.id})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Cedar Contracting", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')
        cls.generic = cls.env.ref('construction_requests_purchase.product_subcontract_work')

    def _contract(self, items=None, **extra):
        """An approved contract, its items each split into one sector."""
        items = items or [
            {'name': "Blockwork", 'quantity': 100.0, 'unit_price': 50.0,
             'account_id': self.expense_account.id},
            {'name': "Plaster", 'quantity': 10.0, 'unit_price': 1000.0},
        ]
        contract = self.env['construction.subcontract'].create(dict({
            'description': "Civil works",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': 'unit_price',
            'vat_applicable': True, 'vat_percent': 5.0,
            'retention_account_id': self.retention_account.id,
            'advance_account_id': self.advance_account.id,
            # The test contracts buy no bill item: ticked Outside BOQ, as the
            # approval asks of every item of a contract that is not rate only.
            'item_ids': [Command.create(dict(item, outside_boq=True, sector_ids=[Command.create({
                'name': "Block A", 'quantity': item.get('quantity') or 1.0,
                'unit_price': item['unit_price']})])) for item in items],
        }, **extra))
        contract.action_approve()
        return contract

    def _agreement(self, contract):
        return self.env['purchase.requisition'].create({
            'vendor_id': contract.partner_id.id,
            'requisition_type': 'blanket_order',
            'construction_subcontract_id': contract.id,
            'construction_project_id': contract.project_id.id,
            'line_ids': [Command.create({
                'product_id': self.generic.id, 'product_qty': 1.0,
                'price_unit': 1.0})],
        })

    def _certificate(self, contract, lines, approve=True, **extra):
        """A certificate claiming, per line, a quantity of one item.

        Each line is (item, quantity) or a dict with item, quantity, and
        optionally percent, price, advance, release.
        """
        values = []
        for line in lines:
            if not isinstance(line, dict):
                line = {'item': line[0], 'quantity': line[1]}
            item = line['item']
            values.append(Command.create({
                'item_id': item.id,
                'name': item.name,
                'unit_price': line.get('price', item.unit_price),
                'billed_percent': line.get('percent', 100.0),
                'is_advance_payment': line.get('advance', False),
                'is_retention_release': line.get('release', False),
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids[:1].id,
                    'quantity': line['quantity']})],
            }))
        request = self.env['construction.request'].create(dict({
            'request_type_id': self.spc.id,
            'project_id': contract.project_id.id,
            'contract_id': contract.id,
            'certificate_date': '2026-10-31',
            'invoice_ref': 'INV-%s' % len(contract.certificate_ids),
            'certificate_line_ids': values,
        }, **extra))
        request.action_submit()
        return approve_certificate(request) if approve else request

    def _refused(self, exception, text, call):
        """The call is refused with that reason, and what it did is undone.

        Odoo's assertRaises, not unittest's assertRaisesRegex: it runs the
        call in a savepoint, as a button runs in its own transaction.
        """
        with self.assertRaises(exception) as caught:
            call()
        self.assertIn(text, str(caught.exception))

    def _messages(self, record):
        return self.env['mail.message'].search_count(
            [('model', '=', record._name), ('res_id', '=', record.id)])
