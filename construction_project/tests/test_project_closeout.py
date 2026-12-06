# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import html2plaintext


@tagged('post_install', '-at_install')
class TestProjectCloseout(TransactionCase):
    """How a construction job ends: its dates, its status and the Close
    button."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company_b = cls.env['res.company'].create({
            'name': "Northwind Builders",
            'currency_id': cls.company.currency_id.id,
        })

        def user(login, company, *xmlids):
            return cls.env['res.users'].with_context(
                no_reset_password=True).create({
                    'name': login.replace('_', ' ').title(),
                    'login': login,
                    'company_id': company.id,
                    'company_ids': [Command.set(company.ids)],
                    'group_ids': [Command.set(
                        [cls.env.ref('base.group_user').id]
                        + [cls.env.ref(x).id for x in xmlids])],
                })
        # an administrator of Odoo's Project app who is also the commercial
        # manager of Progress and Planning
        cls.manager = user('co_manager', cls.company,
                           'project.group_project_manager',
                           'construction_project.group_project_manager')
        # the commercial manager who is not a Project administrator
        cls.commercial = user('co_commercial', cls.company,
                              'project.group_project_user',
                              'construction_project.group_project_manager')
        # a Project administrator who is only a site engineer here
        cls.engineer = user('co_engineer', cls.company,
                            'project.group_project_manager',
                            'construction_project.group_project_engineer')
        cls.manager_b = user('co_manager_b', cls.company_b,
                             'project.group_project_manager',
                             'construction_project.group_project_manager')
        cls.pm = user('co_pm', cls.company, 'project.group_project_user',
                      'construction_project.group_project_reader')
        cls.project = cls._job("Cedar Tower")
        cls.today = fields.Date.context_today(cls.project)

    @classmethod
    def _job(cls, name, **vals):
        return cls.env['project.project'].create({
            'name': name, 'is_construction': True,
            'company_id': cls.company.id, 'user_id': cls.pm.id, **vals,
        })

    def _days(self, n):
        return self.today + timedelta(days=n)

    # --- dates and status ------------------------------------------------

    def test_dlp_end_is_handover_plus_the_months(self):
        project = self.project
        self.assertEqual(project.construction_dlp_months, 12)
        self.assertFalse(project.construction_date_dlp_end)
        project.construction_date_handover = date(2026, 1, 10)
        self.assertEqual(project.construction_date_dlp_end, date(2027, 1, 10))
        project.construction_dlp_months = 6
        self.assertEqual(project.construction_date_dlp_end, date(2026, 7, 10))
        project.construction_dlp_months = 0
        self.assertEqual(project.construction_date_dlp_end, date(2026, 1, 10))
        project.construction_date_handover = False
        self.assertFalse(project.construction_date_dlp_end)

    def test_dates_that_cannot_be(self):
        with self.assertRaises(ValidationError):
            self.project.write({
                'construction_date_practical_completion': date(2026, 5, 1),
                'construction_date_handover': date(2026, 4, 1),
            })
        with self.assertRaises(ValidationError):
            self.project.construction_dlp_months = -1

    def test_status_follows_the_dates_and_the_filters_find_it(self):
        projects = {
            'running': self._job(
                "Running job",
                construction_date_practical_completion=self._days(30)),
            'practical': self._job(
                "Snagging job",
                construction_date_practical_completion=self._days(-10)),
            'in_dlp': self._job(
                "Job in DLP",
                construction_date_practical_completion=self._days(-100),
                construction_date_handover=self._days(-90)),
            'handed_over': self._job(
                "Job past its DLP",
                construction_date_practical_completion=self._days(-800),
                construction_date_handover=self._days(-700)),
            'closed': self._job("Closed job"),
        }
        projects['closed'].with_user(self.manager).action_construction_close()
        ids = [p.id for p in projects.values()]
        Project = self.env['project.project']
        for state, project in projects.items():
            self.assertEqual(project.construction_closeout_state, state, state)
            self.assertEqual(
                Project.search([('construction_closeout_state', '=', state),
                                ('id', 'in', ids)]),
                project, state)
        # the term the weekly project update adds to its search
        weekly = Project.search([
            ('construction_closeout_state', 'in', ['running', 'practical']),
            ('id', 'in', ids)])
        self.assertEqual(weekly,
                         projects['running'] | projects['practical'])
        self.assertEqual(
            Project.search([
                ('construction_closeout_state', 'not in',
                 ['handed_over', 'in_dlp', 'closed']),
                ('id', 'in', ids)]),
            weekly)

    # --- closing ---------------------------------------------------------

    def test_close_writes_the_closing_date_and_nothing_else(self):
        project = self.project
        project.write({'construction_date_practical_completion': self._days(-420),
                       'construction_date_handover': self._days(-400),
                       'construction_final_account_amount': 1250000.0,
                       'construction_date_final_account': self._days(-5)})
        names = [name for name, field in project._fields.items()
                 if field.store and name not in (
                     'construction_date_closed', 'write_date', 'write_uid')
                 and field.type not in ('one2many', 'many2many', 'binary')]
        before = project.read(names)[0]
        project.with_user(self.manager).action_construction_close()
        self.assertEqual(project.construction_date_closed, self.today)
        self.assertEqual(project.construction_closeout_state, 'closed')
        self.assertEqual(project.read(names)[0], before)
        with self.assertRaises(UserError):
            project.with_user(self.manager).action_construction_close()
        project.with_user(self.manager).action_construction_reopen()
        self.assertFalse(project.construction_date_closed)
        self.assertEqual(project.construction_closeout_state, 'handed_over')

    def test_who_may_close(self):
        project = self.project
        # a Project administrator who is not the commercial manager
        with self.assertRaises(AccessError):
            project.with_user(self.engineer).action_construction_close()
        # nobody writes the closing date past the button
        with self.assertRaises(AccessError):
            project.with_user(self.manager).write(
                {'construction_date_closed': self.today})
        with self.assertRaises(AccessError):
            self.env['project.project'].with_user(self.manager).create({
                'name': "Born closed", 'construction_date_closed': self.today})
        self.assertFalse(project.construction_date_closed)
        # the commercial manager closes it without being a Project admin
        project.with_user(self.commercial).action_construction_close()
        self.assertEqual(project.construction_date_closed, self.today)

    def test_another_company_cannot_close_or_find_the_job(self):
        with self.assertRaises(AccessError):
            self.project.with_user(self.manager_b).action_construction_close()
        self.assertFalse(self.project.construction_date_closed)
        self.assertFalse(self.env['project.project'].with_user(
            self.manager_b).search([('construction_closeout_state', '=', 'running'),
                                    ('id', '=', self.project.id)]))

    def test_close_is_refused_while_a_measurement_is_open(self):
        if 'construction.progress.period' not in self.env:
            self.skipTest("construction_progress is not installed")
        period = self.env['construction.progress.period'].create({
            'project_id': self.project.id,
            'date_from': self._days(-30), 'date_to': self.today,
        })
        with self.assertRaisesRegex(UserError, "measurement"):
            self.project.with_user(self.manager).action_construction_close()
        self.assertFalse(self.project.construction_date_closed)
        period.unlink()
        self.project.with_user(self.manager).action_construction_close()
        self.assertTrue(self.project.construction_date_closed)

    def test_close_is_refused_while_a_subcontract_is_open(self):
        if 'construction.subcontract' not in self.env:
            self.skipTest("construction_subcontract is not installed")
        partner = self.env['res.partner'].create({
            'name': "Blockwork Co", 'is_company': True})
        subcontract = self.env['construction.subcontract'].create({
            'description': "Blockwork", 'partner_id': partner.id,
            'project_id': self.project.id, 'company_id': self.company.id,
        })
        with self.assertRaisesRegex(UserError, "subcontract"):
            self.project.with_user(self.manager).action_construction_close()
        subcontract.write({'state': 'closed'})
        self.project.with_user(self.manager).action_construction_close()
        self.assertTrue(self.project.construction_date_closed)

    # --- closing with something still open ------------------------------

    def _wizard(self, project, user, reason=False):
        action = project.with_user(user).action_construction_close_button()
        self.assertEqual(action['res_model'], 'construction.project.close.wizard')
        return self.env[action['res_model']].with_user(user).with_context(
            action['context']).create({'reason': reason})

    def _with_dlp_open(self, name="Job in its DLP"):
        return self._job(
            name, construction_date_practical_completion=self._days(-10),
            construction_date_handover=self._days(-5))

    def test_the_defects_period_still_running_blocks_the_close(self):
        project = self._with_dlp_open()
        reasons = project._construction_close_blockers()
        self.assertEqual(len(reasons), 1)
        self.assertIn("defects liability period ends on", reasons[0])
        with self.assertRaisesRegex(UserError, "defects liability"):
            project.with_user(self.manager).action_construction_close()
        project.construction_dlp_months = 0
        self.assertFalse(project._construction_close_blockers())

    def test_close_with_items_open_goes_through_the_wizard_with_a_reason(self):
        project = self._with_dlp_open()
        wizard = self._wizard(project, self.commercial, "Employer agreed")
        self.assertIn("defects liability", wizard.blockers)
        wizard.action_confirm()
        self.assertEqual(project.construction_date_closed, self.today)
        note = project.message_ids[0]
        self.assertEqual(note.author_id, self.commercial.partner_id)
        text = html2plaintext(note.body)
        self.assertIn("Closed by Co Commercial with these still open", text)
        self.assertIn("defects liability period ends on", text)
        self.assertIn("Reason: Employer agreed", text)

    def test_the_reason_is_required(self):
        project = self._with_dlp_open()
        wizard = self._wizard(project, self.manager, "   ")
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertFalse(project.construction_date_closed)

    def test_a_direct_close_with_items_open_still_raises(self):
        project = self._with_dlp_open()
        with self.assertRaises(UserError):
            project.with_user(self.manager).action_construction_close()
        self.assertFalse(project.construction_date_closed)

    def test_the_wizard_is_for_the_manager_only(self):
        project = self._with_dlp_open()
        with self.assertRaises(AccessError):
            project.with_user(self.engineer).action_construction_close_button()
        with self.assertRaises(AccessError):
            self.env['construction.project.close.wizard'].with_user(self.engineer).create({
                'project_id': project.id, 'reason': "x"})
        self.assertFalse(project.construction_date_closed)

    def test_nothing_open_closes_at_once(self):
        project = self._job("Clear job")
        self.assertTrue(project.with_user(self.manager).action_construction_close_button())
        self.assertEqual(project.construction_date_closed, self.today)
