# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_over_claim')
class TestOverClaimApproval(TransactionCase):
    """A certificate that takes a sector past its agreed quantity is approved
    by the project's manager or a subcontracts administrator, never by an
    approver alone, and the chatter says who accepted it."""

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
        cls.approver = user('spc_over_approver',
                            'construction_subcontract.group_subcontract_user')
        cls.manager = user('spc_over_pm',
                           'construction_subcontract.group_subcontract_user')
        cls.admin = user('spc_over_admin',
                         'construction_subcontract.group_subcontract_manager')
        cls.project = cls.env['project.project'].create(
            {'name': "Over Claim Project", 'user_id': cls.manager.id})
        partner = cls.env['res.partner'].create(
            {'name': "Over Claim Subcontractor", 'is_company': True})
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

    def _to_approve(self, quantity):
        item = self.contract.item_ids
        request = self.env['construction.request'].create({
            'request_type_id': self.spc.id,
            'project_id': self.project.id,
            'contract_id': self.contract.id,
            'certificate_line_ids': [Command.create({
                'item_id': item.id, 'unit_price': 40.0,
                'claim_ids': [Command.create({
                    'sector_id': item.sector_ids.id, 'quantity': quantity})],
            })],
        })
        request.action_submit()
        while request.state != 'to_approve':
            if request.state == 'pe_review':
                request.action_pe_review()
            else:
                request.action_hr_review()
        return request

    def _over_messages(self, request):
        return self.env['mail.message'].search_count([
            ('model', '=', 'construction.request'), ('res_id', '=', request.id),
            ('body', 'ilike', 'Approved past the sector quantity')])

    def _approved_400(self):
        first = self._to_approve(400.0)
        first.with_user(self.approver).action_approve()
        self.assertEqual(first.state, 'approved')
        self.assertEqual(self._over_messages(first), 0)
        return first

    def test_approver_alone_is_refused(self):
        self._approved_400()
        over = self._to_approve(120.0)
        self.assertTrue(over.certificate_line_ids.claim_ids.over_claimed)
        with self.assertRaises(UserError) as caught:
            over.with_user(self.approver).action_approve()
        self.assertIn("GF blockwork", str(caught.exception))
        self.assertIn("project's manager", str(caught.exception))
        self.assertEqual(over.state, 'to_approve')
        self.assertEqual(self._over_messages(over), 0)

    def test_project_manager_approves_and_it_is_written_down(self):
        self._approved_400()
        over = self._to_approve(120.0)
        over.with_user(self.manager).action_approve()
        self.assertEqual(over.state, 'approved')
        self.assertEqual(self._over_messages(over), 1)
        message = self.env['mail.message'].search([
            ('model', '=', 'construction.request'), ('res_id', '=', over.id),
            ('body', 'ilike', 'Approved past the sector quantity')])
        self.assertIn(self.manager.name, message.body)
        self.assertIn("GF blockwork", message.body)
        # the red flag stays on the claim
        self.assertTrue(over.certificate_line_ids.claim_ids.over_claimed)

    def test_subcontracts_administrator_approves(self):
        self._approved_400()
        over = self._to_approve(120.0)
        over.with_user(self.admin).action_approve()
        self.assertEqual(over.state, 'approved')
        self.assertEqual(self._over_messages(over), 1)

    def test_within_the_sector_needs_nobody_else(self):
        self._approved_400()
        fits = self._to_approve(100.0)
        fits.with_user(self.approver).action_approve()
        self.assertEqual(fits.state, 'approved')
        self.assertEqual(self._over_messages(fits), 0)

    def test_what_counts_is_what_was_approved(self):
        # Two certificates in review: each is red because of the other, but
        # only an approved claim is anything the subcontractor is owed. The
        # first approved fits; the second then takes the sector past 500.
        first = self._to_approve(400.0)
        second = self._to_approve(120.0)
        self.assertTrue(first.certificate_line_ids.claim_ids.over_claimed)
        second.with_user(self.approver).action_approve()
        self.assertEqual(second.state, 'approved')
        with self.assertRaises(UserError):
            first.with_user(self.approver).action_approve()
        self.assertEqual(first.state, 'to_approve')

    def test_rate_only_is_never_held_back(self):
        self.contract.write({'state': 'draft'})
        self.contract.write({'contract_type': 'rate_only'})
        self.contract.action_approve()
        self._to_approve(400.0).with_user(self.approver).action_approve()
        second = self._to_approve(400.0)
        second.with_user(self.approver).action_approve()
        self.assertEqual(second.state, 'approved')
