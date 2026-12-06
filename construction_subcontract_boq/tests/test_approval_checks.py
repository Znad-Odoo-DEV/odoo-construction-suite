# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'construction_subcontract_boq')
class TestSubcontractApprovalChecks(TransactionCase):
    """Approval asks for a bill item on every item, and for the bill's value."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Users = cls.env['res.users'].with_context(no_reset_password=True)
        cls.plain = Users.create({
            'name': "Plain Approver", 'login': 'sub_boq_plain',
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id,
                cls.env.ref('construction_subcontract.group_subcontract_user').id])],
        })
        cls.admin = Users.create({
            'name': "Subcontracts Admin", 'login': 'sub_boq_admin',
            'group_ids': [Command.set([
                cls.env.ref('base.group_user').id,
                cls.env.ref('construction_subcontract.group_subcontract_manager').id])],
        })
        cls.project = cls.env['project.project'].create({'name': "Approval Tower"})
        cls.partner = cls.env['res.partner'].create(
            {'name': "Approval Subcontractor", 'is_company': True})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.env.company.id,
            'currency_id': cls.env.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Works", 'code': 'A',
                'line_ids': [Command.create({
                    'name': "Sold", 'code': 'A.1', 'quantity': 10.0,
                    'unit_price': 100.0})],
            })],
        })
        cls.line = cls.boq.line_ids[0]

    def _contract(self, items, contract_type='unit_price'):
        return self.env['construction.subcontract'].create({
            'description': "Approval test",
            'partner_id': self.partner.id,
            'project_id': self.project.id,
            'contract_type': contract_type,
            'item_ids': [Command.create(vals) for vals in items],
        })

    def _item(self, **kw):
        vals = {'name': "Item", 'quantity': 10.0, 'unit_price': 50.0}
        vals.update(kw)
        return vals

    def _approve(self, contract, user):
        contract.with_user(user).sudo().action_approve()

    def test_unlinked_item_is_refused_and_named(self):
        contract = self._contract([self._item(name="Loose Item")])
        with self.assertRaisesRegex(UserError, "Loose Item"):
            contract.action_approve()
        self.assertEqual(contract.state, 'draft')

    def test_many_unlinked_items_are_cut_at_ten(self):
        contract = self._contract(
            [self._item(name="Loose %02d" % n) for n in range(12)])
        with self.assertRaisesRegex(UserError, "and 2 more"):
            contract.action_approve()

    def test_outside_boq_passes(self):
        contract = self._contract([self._item(outside_boq=True)])
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_linked_item_passes(self):
        contract = self._contract([self._item(boq_line_id=self.line.id)])
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_rate_only_needs_no_bill_item(self):
        contract = self._contract([self._item()], contract_type='rate_only')
        contract.action_approve()
        self.assertEqual(contract.state, 'approved')

    def test_losing_item_refused_for_plain_approver(self):
        contract = self._contract(
            [self._item(boq_line_id=self.line.id, unit_price=130.0,
                        name="Dear Item")])
        with self.assertRaisesRegex(UserError, "Dear Item"):
            self._approve(contract, self.plain)
        self.assertEqual(contract.state, 'draft')

    def test_losing_item_passes_for_administrator_with_note(self):
        contract = self._contract(
            [self._item(boq_line_id=self.line.id, unit_price=130.0)])
        self._approve(contract, self.admin)
        self.assertEqual(contract.state, 'approved')
        bodies = " ".join(contract.message_ids.mapped('body'))
        self.assertIn("Subcontracts Admin approved this contract above", bodies)
        self.assertIn("130", bodies)

    def test_losing_item_passes_for_project_manager(self):
        self.project.user_id = self.plain
        contract = self._contract(
            [self._item(boq_line_id=self.line.id, unit_price=130.0)])
        self._approve(contract, self.plain)
        self.assertEqual(contract.state, 'approved')

    def test_within_selling_value_passes_without_note(self):
        contract = self._contract(
            [self._item(boq_line_id=self.line.id, unit_price=80.0)])
        self._approve(contract, self.plain)
        self.assertEqual(contract.state, 'approved')
        self.assertNotIn("above the bill value",
                         " ".join(contract.message_ids.mapped('body')))
