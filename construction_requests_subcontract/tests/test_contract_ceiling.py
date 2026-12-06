# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_certified import approve_certificate


@tagged('post_install', '-at_install', 'construction_subcontract_ceiling')
class TestContractCeiling(TransactionCase):
    """A rate only contract may carry an agreed ceiling: a certificate past it
    is noted on submit and approved by the project's manager or a
    subcontracts administrator only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        groups = cls.env['res.groups']
        for xmlid in ('group_request_pe_review', 'group_request_hr_review',
                      'group_request_approver'):
            groups |= cls.env.ref('construction_requests.' + xmlid)
        cls.env.user.write({'group_ids': [Command.link(g.id) for g in groups]})

        def user(login, *xmlids):
            return cls.env['res.users'].create({
                'name': login, 'login': login,
                'group_ids': [Command.set(
                    [cls.env.ref('base.group_user').id,
                     cls.env.ref('construction_requests.group_request_approver').id]
                    + [cls.env.ref(xmlid).id for xmlid in xmlids])]})
        cls.approver = user('ceil_approver',
                            'construction_subcontract.group_subcontract_user')
        cls.manager = user('ceil_pm', 'construction_subcontract.group_subcontract_user')
        cls.admin = user('ceil_admin',
                         'construction_subcontract.group_subcontract_manager')
        cls.project = cls.env['project.project'].create(
            {'name': "Ceiling Project", 'user_id': cls.manager.id})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Ceiling Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')

    def _contract(self, contract_type='rate_only', ceiling=10000.0):
        contract = self.env['construction.subcontract'].create({
            'description': "Ceiling %s" % contract_type,
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'ceiling_amount': ceiling,
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Service", 'quantity': 1000000.0, 'unit_price': 1.0,
                'sector_ids': [Command.create({
                    'name': "All", 'quantity': 1000000.0,
                    'unit_price': 1.0})],
            })],
        })
        contract.action_approve()
        return contract

    def _spc(self, contract, amount):
        item = contract.item_ids
        return self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': 1.0,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': amount})],
            })],
        })

    def _to_approve(self, contract, amount):
        request = self._spc(contract, amount)
        request.action_submit()
        while request.state != 'to_approve':
            if request.state == 'pe_review':
                request.action_pe_review()
            else:
                request.action_hr_review()
        return request

    def _approved(self, contract, amount):
        request = self._to_approve(contract, amount)
        return approve_certificate(request)

    def _notes(self, request, text):
        return self.env['mail.message'].search_count([
            ('model', '=', 'construction.request'), ('res_id', '=', request.id),
            ('body', 'ilike', text)])

    def _over(self):
        contract = self._contract()
        self._approved(contract, 8000.0)
        request = self._to_approve(contract, 3000.0)
        return contract, request

    def test_submit_posts_a_note_and_does_not_block(self):
        contract = self._contract()
        self._approved(contract, 8000.0)
        request = self._spc(contract, 3000.0)
        request.action_submit()
        self.assertNotEqual(request.state, 'draft')
        self.assertEqual(self._notes(request, 'past its agreed ceiling'), 1)

    def test_approver_alone_is_refused(self):
        contract, request = self._over()
        self.assertEqual(self._notes(request, 'past its agreed ceiling'), 1)
        with self.assertRaises(UserError) as caught:
            request.with_user(self.approver).action_approve()
        self.assertIn("ceiling", str(caught.exception))
        self.assertEqual(request.state, 'to_approve')

    def test_administrator_and_project_manager_approve(self):
        for user in (self.admin, self.manager):
            contract, request = self._over()
            request.with_user(user).action_approve()
            self.assertEqual(request.state, 'approved')
            self.assertEqual(
                self._notes(request, 'Approved past the contract ceiling'), 1)

    def test_within_the_ceiling_passes(self):
        contract = self._contract()
        self._approved(contract, 8000.0)
        request = self._to_approve(contract, 2000.0)
        self.assertEqual(self._notes(request, 'past its agreed ceiling'), 0)
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')

    def test_no_ceiling_no_check(self):
        contract = self._contract(ceiling=0.0)
        self._approved(contract, 8000.0)
        request = self._to_approve(contract, 30000.0)
        self.assertEqual(self._notes(request, "past its agreed ceiling"), 0)
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')

    def test_other_contract_types_are_unaffected(self):
        contract = self._contract('unit_price', ceiling=100.0)
        request = self._to_approve(contract, 3000.0)
        self.assertEqual(self._notes(request, "past its agreed ceiling"), 0)
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')
