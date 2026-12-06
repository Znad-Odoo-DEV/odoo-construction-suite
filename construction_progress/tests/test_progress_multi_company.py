# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from .common import ConstructionProgressCommon


@tagged('post_install', '-at_install')
class TestProgressMultiCompany(ConstructionProgressCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })
        cls.engineer_b = cls._user('prog_engineer_b',
                                   'construction_project.group_project_engineer',
                                   company=cls.company_b)
        cls.manager_b = cls._user('prog_manager_b',
                                  'construction_project.group_project_manager',
                                  company=cls.company_b)
        cls.project_b, cls.boq_b = cls._make_job(
            cls.company_b, "Harbour Depot", cls.manager_b)
        cls.paint_b = cls.boq_b.line_ids.filtered(lambda l: l.code == '7.01')
        cls.zone_b_a = cls.project_b.construction_zone_ids.sorted('name')[0]

    def test_a_company_sees_its_own_measurements(self):
        d = self._d
        mine = self._approved(d(1, 1), d(1, 31), [(self.paint, 10.0, self.zone_a)])
        theirs = self._approved(d(1, 1), d(1, 31), [(self.paint_b, 7.0, self.zone_b_a)],
                                project=self.project_b, engineer=self.engineer_b,
                                manager=self.manager_b)
        self.assertEqual(theirs.company_id, self.company_b)
        both_jobs = [('project_id', 'in', (self.project | self.project_b).ids)]
        Period = self.env['construction.progress.period'].with_user(self.manager)
        self.assertEqual(Period.search(both_jobs), mine)
        with self.assertRaises(AccessError):
            theirs.with_user(self.manager).read(['name'])
        with self.assertRaises(AccessError):
            theirs.line_ids.with_user(self.manager).read(['quantity'])
        self.assertFalse(self.env['construction.progress.line'].with_user(self.manager).search(
            [('project_id', '=', self.project_b.id)]))
        # and the S-curve drawn from them
        self.env.flush_all()
        Curve = self.env['construction.progress.curve']
        self.assertFalse(Curve.with_user(self.manager).search(
            [('project_id', '=', self.project_b.id)]))
        rows = Curve.with_user(self.manager_b).search(both_jobs)
        self.assertEqual(set(rows.mapped('company_id')), {self.company_b})
        self.assertEqual(sum(rows.mapped('amount')), 70.0)

    def test_the_measurement_is_filed_under_the_job_company(self):
        both = self._user('prog_engineer_ab', 'construction_project.group_project_engineer')
        both.company_ids = [Command.link(self.company_b.id)]
        sheet = self.env['construction.progress.period'].with_user(both).with_context(
            allowed_company_ids=[self.company.id, self.company_b.id],
        ).create({
            'project_id': self.project_b.id,
            'date_from': self._d(1, 1), 'date_to': self._d(1, 31),
        })
        self.assertEqual(sheet.company_id, self.company_b,
                         "the project's company, not the one the user is in")
        self.assertEqual(sheet.boq_id, self.boq_b)

    def test_another_company_bill_is_refused(self):
        with self.assertRaises(UserError):
            self.env['construction.progress.period'].create({
                'project_id': self.project.id,
                'boq_id': self.boq_b.id,
                'date_from': self._d(1, 1), 'date_to': self._d(1, 31),
            })
