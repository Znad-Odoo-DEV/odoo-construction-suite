# -*- coding: utf-8 -*-
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestProgrammeSecurity(TransactionCase):
    """A programme's status and baseline move with its buttons, and a company
    sees its own programmes and bills only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def user(login, company, *xmlids):
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login.replace('_', ' ').title(),
                'login': login,
                'company_id': company.id,
                'company_ids': [Command.set(company.ids)],
                'group_ids': [Command.set(
                    [cls.env.ref('base.group_user').id]
                    + [cls.env.ref(x).id for x in xmlids])],
            })
        cls.engineer = user('plan_engineer', cls.company,
                            'construction_project.group_project_engineer')
        cls.manager = user('plan_manager', cls.company,
                           'construction_project.group_project_manager')
        cls.reader_b = user('plan_reader_b', cls.company_b,
                            'construction_project.group_project_reader')
        cls.manager_both = user('plan_manager_both', cls.company,
                                'construction_project.group_project_manager')
        cls.manager_both.company_ids = [Command.link(cls.company_b.id)]

        cls.project, cls.boq = cls._job(cls.company, "Cedar Tower")
        cls.project_b, cls.boq_b = cls._job(cls.company_b, "Harbour Depot")
        cls.programme = cls._programme(cls.project)
        cls.programme_b = cls._programme(cls.project_b)

    @classmethod
    def _job(cls, company, name):
        project = cls.env['project.project'].with_company(company).create({
            'name': name, 'is_construction': True,
            'company_id': company.id,
        })
        boq = cls.env['construction.boq'].with_company(company).create({
            'project_id': project.id,
            'company_id': company.id,
            'currency_id': company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Finishes", 'code': '7',
                'line_ids': [Command.create({
                    'name': "Internal paint", 'code': '7.01',
                    'quantity': 100.0, 'unit_price': 10.0})],
            })],
        })
        boq.action_approve()
        return project, boq

    @classmethod
    def _programme(cls, project):
        return cls.env['construction.programme'].with_company(project.company_id).create({
            'project_id': project.id,
            'activity_ids': [Command.create({
                'name': "Painting",
                'date_start': date(2026, 3, 1),
                'date_finish': date(2026, 3, 31),
            })],
        })

    def test_an_engineer_cannot_baseline_a_programme_by_writing(self):
        programme = self.programme.with_user(self.engineer)
        for vals in ({'state': 'baseline'}, {'state': 'cancelled'},
                     {'date_baseline': '2026-03-01'}):
            with self.assertRaises(AccessError, msg=str(vals)):
                programme.write(vals)
        with self.assertRaises(AccessError):
            programme.action_set_baseline()
        self.assertEqual(self.programme.state, 'draft')

    def test_an_engineer_cannot_rewrite_baseline_dates(self):
        activity = self.programme.activity_ids.with_user(self.engineer)
        for field in ('date_start_baseline', 'date_finish_baseline'):
            with self.assertRaises(AccessError, msg=field):
                activity.write({field: '2026-01-01'})
        with self.assertRaises(AccessError):
            self.env['construction.programme.activity'].with_user(self.engineer).create({
                'programme_id': self.programme.id, 'name': "Sneaky",
                'date_start_baseline': '2026-01-01'})
        # ordinary fields stay writable by the engineer
        activity.write({'name': "Painting, second coat"})

    def test_the_manager_baselines_with_the_button(self):
        programme = self.programme.with_user(self.manager)
        programme.action_set_baseline()
        self.assertEqual(programme.state, 'baseline')
        self.assertEqual(programme.activity_ids.date_start_baseline,
                         date(2026, 3, 1))
        programme.action_reset_to_draft()
        self.assertEqual(programme.state, 'draft')
        self.programme.with_user(self.engineer).action_new_revision()

    def test_a_company_sees_its_own_programmes_and_bills_only(self):
        Programme = self.env['construction.programme'].with_user(self.reader_b)
        Boq = self.env['construction.boq'].with_user(self.reader_b)
        Line = self.env['construction.boq.line'].with_user(self.reader_b)
        self.assertEqual(Programme.search([]), self.programme_b)
        self.assertEqual(Boq.search([]), self.boq_b)
        self.assertEqual(Line.search([]).boq_id, self.boq_b)
        with self.assertRaises(AccessError):
            self.programme.with_user(self.reader_b).read(['name'])
        with self.assertRaises(AccessError):
            self.boq.with_user(self.reader_b).read(['name'])
        activities = self.env['construction.programme.activity'].with_user(self.reader_b)
        self.assertEqual(activities.search([]).programme_id, self.programme_b)

    def test_a_user_of_both_companies_sees_both(self):
        both = [self.company.id, self.company_b.id]
        user = self.manager_both
        Programme = self.env['construction.programme'].with_user(user).with_context(
            allowed_company_ids=both)
        self.assertEqual(Programme.search([]),
                         self.programme | self.programme_b)
        Boq = self.env['construction.boq'].with_user(user).with_context(
            allowed_company_ids=both)
        self.assertEqual(Boq.search([]), self.boq | self.boq_b)
        # with only the first company ticked, only the first company's
        self.assertEqual(
            self.env['construction.programme'].with_user(user).with_context(
                allowed_company_ids=[self.company.id]).search([]),
            self.programme)
