# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestBoqBudgetEngineer(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        project = cls.env['project.project'].create({'name': "Cedar Tower"})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Finishes", 'code': '7',
                'line_ids': [Command.create({'name': "Internal paint", 'code': '7.01',
                                             'quantity': 1000.0, 'unit_price': 25.0})],
            })],
        })
        cls.item = cls.boq.line_ids.filtered(lambda l: l.code == '7.01')
        cls.boq.action_approve()
        cls.cement = cls.env['product.product'].create({'name': "Cement (t)", 'type': 'consu'})

        def user(login, xmlid):
            return cls.env['res.users'].create({
                'name': login, 'login': login,
                'group_ids': [Command.link(cls.env.ref('base.group_user').id),
                              Command.link(cls.env.ref(xmlid).id)]})
        cls.engineer = user('boq_cost_engineer', 'construction_project.group_project_engineer')
        cls.manager = user('boq_cost_manager', 'construction_project.group_project_manager')
        cls.reader = user('boq_cost_reader', 'construction_project.group_project_reader')

    def test_engineer_sets_the_budget_rate(self):
        item = self.item.with_user(self.engineer)
        item.write({'cost_unit': 18.5})
        self.assertEqual(item.cost_unit, 18.5)
        self.assertEqual(item.amount_cost, 18500.0)
        self.assertEqual(self.boq.state, 'approved', "no re-approval")

    def test_engineer_adds_materials_from_the_item(self):
        self.item.with_user(self.engineer).write({'material_ids': [Command.create(
            {'product_id': self.cement.id, 'rate': 0.2})]})
        self.assertAlmostEqual(self.item.material_ids.quantity, 200.0)

    def test_engineer_cannot_touch_what_was_priced(self):
        item = self.item.with_user(self.engineer)
        for vals in ({'quantity': 2000.0}, {'unit_price': 1.0}, {'name': "x"},
                     {'cost_unit': 10.0, 'quantity': 5.0}):
            with self.subTest(vals=vals), self.assertRaises(AccessError):
                item.write(vals)
        with self.assertRaises(AccessError):
            self.env['construction.boq.line'].with_user(self.engineer).create({
                'section_id': self.item.section_id.id, 'name': "New", 'quantity': 1.0})
        with self.assertRaises(AccessError):
            item.unlink()
        self.assertEqual(self.item.quantity, 1000.0)

    def test_manager_and_reader(self):
        # the bill is approved: the manager sets the budget, the quantity is
        # changed through a Variation Order, not here
        self.item.with_user(self.manager).write({'cost_unit': 20.0})
        self.assertEqual(self.item.amount_cost, 20000.0)
        with self.assertRaises(UserError):
            self.item.with_user(self.manager).write({'quantity': 1200.0})
        with self.assertRaises(AccessError):
            self.item.with_user(self.reader).write({'cost_unit': 1.0})
        # The reader does not see the budget at all.
        with self.assertRaises(AccessError):
            self.item.with_user(self.reader).read(['cost_unit'])
