# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


class OffRateCommon(TransactionCase):
    """A contract with one item at 40, three users, and certificates."""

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
        cls.approver = user('spc_rate_approver',
                            'construction_subcontract.group_subcontract_user')
        cls.manager = user('spc_rate_pm',
                           'construction_subcontract.group_subcontract_user')
        cls.admin = user('spc_rate_admin',
                         'construction_subcontract.group_subcontract_manager')
        cls.project = cls.env['project.project'].create(
            {'name': "Off Rate Project", 'user_id': cls.manager.id})
        partner = cls.env['res.partner'].create(
            {'name': "Off Rate Subcontractor", 'is_company': True})
        cls.spc = cls.env.ref('construction_requests.request_type_spc')
        cls.contract = cls.env['construction.subcontract'].create({
            'description': "GF blockwork",
            'partner_id': partner.id,
            'project_id': cls.project.id,
            'contract_type': 'unit_price',
            'item_ids': [Command.create({'outside_boq': True,
                'name': "Blockwork", 'quantity': 500.0, 'unit_price': 40.0,
                'sector_ids': [Command.create({
                    'name': "GF blockwork", 'quantity': 500.0,
                    'unit_price': 40.0})],
            })],
        })
        cls.contract.action_approve()

    def _to_approve(self, rate):
        item = self.contract.item_ids
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': rate,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': 10.0})],
            })],
        })
        request.action_submit()
        while request.state != 'to_approve':
            if request.state == 'pe_review':
                request.action_pe_review()
            else:
                request.action_hr_review()
        return request

    def _messages(self, request):
        return self.env['mail.message'].search([
            ('model', '=', 'construction.request'), ('res_id', '=', request.id),
            ('body', 'ilike', 'rates other than the contract')])


@tagged('post_install', '-at_install', 'construction_subcontract_off_rate')
class TestOffRateApproval(OffRateCommon):
    """A certificate line priced other than its contract item's is approved
    by the project's manager or a subcontracts administrator only, and the
    chatter lists the lines."""

    def test_plain_approver_is_refused(self):
        request = self._to_approve(45.0)
        with self.assertRaises(UserError) as caught:
            request.with_user(self.approver).action_approve()
        self.assertIn("Blockwork", str(caught.exception))
        self.assertEqual(request.state, 'to_approve')
        self.assertFalse(self._messages(request))

    def test_admin_approves_and_it_is_noted(self):
        request = self._to_approve(45.0)
        request.with_user(self.admin).action_approve()
        self.assertEqual(request.state, 'approved')
        message = self._messages(request)
        self.assertEqual(len(message), 1)
        self.assertIn(self.admin.name, message.body)
        self.assertIn("Blockwork", message.body)

    def test_project_manager_approves(self):
        request = self._to_approve(45.0)
        request.with_user(self.manager).action_approve()
        self.assertEqual(request.state, 'approved')

    def test_contract_rate_needs_nobody_else(self):
        request = self._to_approve(40.0)
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')
        self.assertFalse(self._messages(request))


@tagged('post_install', '-at_install', 'construction_subcontract_contract_state')
class TestCertificateContractState(OffRateCommon):
    """A certificate is submitted and approved only on an approved or running
    contract."""

    def test_submit_refused_on_closed_contract(self):
        request = self._to_approve(40.0)
        self.contract.write({'state': 'closed'})
        request.write({'state': 'draft'})
        with self.assertRaises(UserError) as caught:
            request.action_submit()
        self.assertIn(self.contract.display_name, str(caught.exception))
        self.assertIn("Closed", str(caught.exception))

    def test_approve_refused_on_closed_contract(self):
        request = self._to_approve(40.0)
        self.contract.write({'state': 'closed'})
        with self.assertRaises(UserError) as caught:
            request.with_user(self.admin).action_approve()
        self.assertIn("Closed", str(caught.exception))
        self.assertEqual(request.state, 'to_approve')

    def test_running_contract_is_fine(self):
        request = self._to_approve(40.0)
        self.contract.write({'state': 'running'})
        request.with_user(self.approver).action_approve()
        self.assertEqual(request.state, 'approved')
