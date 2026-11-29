# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged

FIRST_HALF = "Raise the retention release invoice (first half)"
DLP_ENDED = "DLP ended"


@tagged('post_install', '-at_install')
class TestProjectCloseout(TransactionCase):
    """How a construction job ends: its dates, its status, its reminders and
    the Close button."""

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
        cls.todo = cls.env.ref('mail.mail_activity_data_todo')

    @classmethod
    def _job(cls, name, **vals):
        return cls.env['project.project'].create({
            'name': name, 'is_construction': True,
            'company_id': cls.company.id, 'user_id': cls.pm.id, **vals,
        })

    def _todos(self, project, summary):
        return project.activity_ids.filtered(
            lambda a: a.activity_type_id == self.todo
            and summary in (a.summary or ''))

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

    # --- reminders -------------------------------------------------------

    def _notes_to_the_pm(self):
        """The "assigned to you" notes on the project (Odoo sends one when the
        project is made with a manager; a To-Do would add another)."""
        return self.env['mail.message'].search([
            ('model', '=', 'project.project'),
            ('res_id', '=', self.project.id),
            ('message_type', '=', 'user_notification'),
        ])

    def test_handover_gives_the_project_manager_one_silent_todo(self):
        notes_before = self._notes_to_the_pm()
        project = self.project.with_user(self.manager)
        project.write({'construction_date_practical_completion': self.today,
                       'construction_date_handover': self._days(5)})
        todo = self._todos(self.project, FIRST_HALF)
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo.user_id, self.pm)
        self.assertEqual(todo.date_deadline, self._days(5))
        # corrected, cleared and set again: still the one reminder
        project.write({'construction_date_handover': self._days(7)})
        project.write({'construction_date_handover': False})
        project.write({'construction_date_handover': self._days(8)})
        self.assertEqual(len(self._todos(self.project, FIRST_HALF)), 1)
        # silent: the To-Do sends the project manager no "assigned to you"
        self.assertEqual(self._notes_to_the_pm(), notes_before)
        # which a To-Do scheduled the ordinary way would have sent
        self.project.with_user(self.manager).activity_schedule(
            'mail.mail_activity_data_todo', user_id=self.pm.id,
            summary="Control")
        self.assertGreater(len(self._notes_to_the_pm()), len(notes_before))

    def test_a_job_made_handed_over_is_reminded_once_too(self):
        project = self._job("Imported job", construction_date_handover=self._days(-3))
        self.assertEqual(len(self._todos(project, FIRST_HALF)), 1)
        project.construction_dlp_months = 24
        self.assertEqual(len(self._todos(project, FIRST_HALF)), 1)

    def test_a_project_that_is_not_construction_gets_no_reminder(self):
        project = self.env['project.project'].create({
            'name': "Office move", 'user_id': self.pm.id,
            'construction_date_handover': self.today})
        self.assertFalse(project.activity_ids)

    def test_the_daily_action_reminds_once_when_the_dlp_has_ended(self):
        ended = self._job("Old job", construction_date_handover=self._days(-400))
        running = self._job("Young job", construction_date_handover=self._days(-30))
        closed = self._job("Done job", construction_date_handover=self._days(-500))
        closed.with_user(self.manager).action_construction_close()
        cron = self.env.ref('construction_project.ir_cron_construction_dlp_ended')
        cron.ir_actions_server_id.run()
        cron.ir_actions_server_id.run()
        todo = self._todos(ended, DLP_ENDED)
        self.assertEqual(len(todo), 1)
        self.assertIn("second half of retention", todo.summary)
        self.assertEqual(todo.user_id, self.pm)
        self.assertEqual(todo.date_deadline, ended.construction_date_dlp_end)
        self.assertFalse(self._todos(running, DLP_ENDED))
        self.assertFalse(self._todos(closed, DLP_ENDED))

    # --- closing ---------------------------------------------------------

    def test_close_writes_the_closing_date_and_nothing_else(self):
        project = self.project
        project.write({'construction_date_practical_completion': self._days(-40),
                       'construction_date_handover': self._days(-20),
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
        self.assertEqual(project.construction_closeout_state, 'in_dlp')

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
