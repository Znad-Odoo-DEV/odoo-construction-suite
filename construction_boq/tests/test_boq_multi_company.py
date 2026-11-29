# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBoqMultiCompany(TransactionCase):
    """Everything under a bill is held to the company of the bill."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })
        cls.reader_b = cls.env['res.users'].with_context(
            no_reset_password=True).create({
                'name': "Boq Reader B", 'login': 'boq_reader_b',
                'company_id': cls.company_b.id,
                'company_ids': [Command.set(cls.company_b.ids)],
                'group_ids': [Command.set([
                    cls.env.ref('base.group_user').id,
                    cls.env.ref('construction_project.group_project_reader').id])],
            })
        cls.project_a, cls.boq_a = cls._job(cls.company)
        cls.project_b, cls.boq_b = cls._job(cls.company_b)

    @classmethod
    def _job(cls, company):
        project = cls.env['project.project'].with_company(company).create({
            'name': "Job of %s" % company.name, 'is_construction': True,
            'company_id': company.id,
            'construction_zone_ids': [Command.create({'name': "Zone A"})],
        })
        boq = cls.env['construction.boq'].with_company(company).create({
            'project_id': project.id,
            'company_id': company.id,
            'currency_id': company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Finishes", 'code': '7',
                'line_ids': [Command.create({
                    'name': "Internal paint", 'code': '7.01',
                    'quantity': 100.0, 'unit_price': 10.0,
                    'zone_ids': [Command.create({
                        'zone_id': project.construction_zone_ids[0].id,
                        'quantity': 100.0})]})],
            })],
        })
        return project, boq

    def test_the_other_company_sees_nothing_of_the_bill(self):
        user = self.reader_b
        for model in ('construction.boq', 'construction.boq.section', 'construction.boq.line',
                      'construction.boq.line.zone', 'construction.project.zone'):
            records = self.env[model].with_user(user).search([])
            company = (records.boq_id.company_id
                       if model == 'construction.boq.line.zone' else records.company_id)
            self.assertTrue(records, model)
            self.assertEqual(company, self.company_b, model)
        zone_a = self.boq_a.line_ids.zone_ids
        with self.assertRaises(AccessError):
            zone_a.with_user(user).read(['quantity'])
        with self.assertRaises(AccessError):
            self.project_a.construction_zone_ids.with_user(user).read(['name'])
