# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install')
class TestBoqLabourHours(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.project = cls.env['project.project'].create({'name': "Cedar Tower"})
        cls.boq = cls.env['construction.boq'].create({
            'project_id': cls.project.id,
            'company_id': cls.company.id,
            'currency_id': cls.company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Finishes", 'code': '7',
                'line_ids': [
                    Command.create({'name': "Plaster", 'code': '7.01',
                                    'quantity': 1000.0, 'unit_price': 25.0}),
                    Command.create({'name': "Paint", 'code': '7.02',
                                    'quantity': 400.0, 'unit_price': 20.0,
                                    'labour_hours_rate': 0.1}),
                ],
            })],
        })
        cls.plaster = cls.boq.line_ids.filtered(lambda l: l.code == '7.01')
        cls.paint = cls.boq.line_ids.filtered(lambda l: l.code == '7.02')
        cls.cement = cls.env['product.product'].create({'name': "Cement (lab)", 'type': 'consu'})

        def user(login, xmlid):
            return cls.env['res.users'].create({
                'name': login, 'login': login,
                'group_ids': [Command.link(cls.env.ref('base.group_user').id),
                              Command.link(cls.env.ref(xmlid).id)]})
        cls.engineer = user('boq_lab_engineer', 'construction_project.group_project_engineer')
        cls.reader = user('boq_lab_reader', 'construction_project.group_project_reader')

    def _norm(self, hours):
        return self.env['construction.boq.material.norm'].create({
            'name': "Plaster norm %s" % hours,
            'labour_hours_rate': hours,
            'line_ids': [Command.create({'product_id': self.cement.id, 'rate': 0.01})],
        })

    def _apply(self, items, norm, user=None):
        env = self.env(user=user) if user else self.env
        env['construction.boq.material.norm.apply'].with_context(
            active_model='construction.boq.line', active_ids=items.ids).create(
            {'norm_id': norm.id}).action_apply()

    def test_budget_is_rate_times_quantity(self):
        self.plaster.labour_hours_rate = 0.35
        self.assertAlmostEqual(self.plaster.labour_hours_budget, 350.0)
        self.plaster.quantity = 2000.0
        self.assertAlmostEqual(self.plaster.labour_hours_budget, 700.0)

    def test_apply_norm_sets_the_rate(self):
        self._apply(self.plaster, self._norm(0.35))
        self.assertAlmostEqual(self.plaster.labour_hours_rate, 0.35)
        self.assertAlmostEqual(self.plaster.labour_hours_budget, 350.0)

    def test_norm_without_rate_keeps_the_items_own(self):
        self._apply(self.paint, self._norm(0.0))
        self.assertAlmostEqual(self.paint.labour_hours_rate, 0.1)
        self.assertAlmostEqual(self.paint.labour_hours_budget, 40.0)

    def test_engineer_sets_the_rate_but_not_the_quantity(self):
        item = self.plaster.with_user(self.engineer)
        item.write({'labour_hours_rate': 0.5})
        self.assertAlmostEqual(item.labour_hours_budget, 500.0)
        with self.assertRaises(AccessError):
            item.write({'labour_hours_rate': 0.4, 'quantity': 5.0})
        self._apply(self.plaster, self._norm(0.6), user=self.engineer)
        self.assertAlmostEqual(self.plaster.labour_hours_rate, 0.6)

    def test_revision_keeps_rate_and_follows_quantity(self):
        self.boq.action_approve()
        self.boq.action_new_revision()
        new = self.env['construction.boq'].search(
            [('project_id', '=', self.project.id), ('state', '=', 'draft')])
        new_paint = new.line_ids.filtered(lambda l: l.code == '7.02')
        self.assertAlmostEqual(new_paint.labour_hours_rate, 0.1)
        new_paint.quantity = 1000.0
        self.assertAlmostEqual(new_paint.labour_hours_budget, 100.0)
        self.assertAlmostEqual(self.paint.labour_hours_budget, 40.0)

    def test_reader_cannot_read_the_budget(self):
        for field in ('labour_hours_rate', 'labour_hours_budget'):
            with self.subTest(field=field), self.assertRaises(AccessError):
                self.paint.with_user(self.reader).read([field])
