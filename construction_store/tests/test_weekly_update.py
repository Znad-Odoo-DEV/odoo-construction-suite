# -*- coding: utf-8 -*-
"""The weekly Project Update of a construction job, Odoo's own.

A new update opens with the dashboard figures of its project, read as the user
who writes it: engineers and above get the costs, a reader gets the progress
and the schedule index and no money. A project that is not a construction one
gets the plain native description. The weekly scheduled action gives each
running construction project's manager one To-Do to write it.
"""
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import new_test_user, tagged

from .common import ConstructionStoreCase

FIELDS = ['project_id', 'description', 'progress', 'status']


@tagged('post_install', '-at_install', 'construction_store')
class TestWeeklyUpdate(ConstructionStoreCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        users = dict(company_id=cls.company.id,
                     company_ids=[Command.set(cls.company.ids)])
        cls.engineer = new_test_user(
            env, 'upd_engineer',
            'project.group_project_user,construction_project.group_project_engineer', **users)
        cls.reader = new_test_user(
            env, 'upd_reader',
            'project.group_project_user,construction_project.group_project_reader', **users)
        cls.project.is_construction = True
        cls.project.user_id = cls.engineer
        cls.dashboard = env['construction.project.dashboard']
        cls.todo = env.ref('construction_store.mail_activity_type_weekly_update')

    def _opening(self, user, project=None):
        """What the form of a new update opens with, for the user."""
        project = project or self.project
        return self.env['project.update'].with_user(user).with_context(
            default_project_id=project.id).default_get(FIELDS)

    def _budget(self):
        kpis = self.dashboard.with_user(self.engineer).get_dashboard_data(
            project_ids=self.project.ids)['kpis']
        return kpis

    # --- the figures --------------------------------------------------------

    def test_engineer_gets_the_figures_with_costs(self):
        values = self._opening(self.engineer)
        text = values['description']
        for label in ("Progress (earned)", "Schedule index (SPI)", "Budgeted cost",
                      "Actual cost", "Cost index (CPI)",
                      "Estimate at completion (EAC)", "Margin"):
            self.assertIn(label, text)
        self.assertIn("Summary", text, "Odoo's own template is kept")
        budget = self._budget()['budget_cost']
        self.assertTrue(budget)
        self.assertIn(f"{budget:,.0f}", text)
        # And the update can be written with it.
        update = self.env['project.update'].with_user(self.engineer).create(
            dict(values, name="Week 1"))
        self.assertEqual(update.project_id.last_update_id, update)

    def test_reader_gets_no_money_figure(self):
        text = self._opening(self.reader)['description']
        self.assertIn("Progress (earned)", text)
        self.assertIn("Schedule index (SPI)", text)
        for label in ("Budgeted cost", "Actual cost", "Cost index (CPI)",
                      "Estimate at completion (EAC)", "Margin"):
            self.assertNotIn(label, text)
        budget = self._budget()['budget_cost']
        self.assertNotIn(f"{budget:,.0f}", text)

    def test_user_without_dashboard_rights_gets_the_native_template(self):
        clerk = new_test_user(
            self.env, 'upd_clerk', 'project.group_project_user',
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)])
        text = self._opening(clerk)['description']
        self.assertIn("Summary", text)
        self.assertNotIn("Progress and Planning", text)

    def test_non_construction_project_gets_the_plain_template(self):
        self.project.is_construction = False
        values = self._opening(self.engineer)
        self.assertIn("Summary", values['description'])
        self.assertNotIn("Progress and Planning", values['description'])
        self.assertNotIn("Budgeted cost", values['description'])
        self.assertEqual(values['status'], 'on_track')

    def test_status_is_proposed_from_the_schedule_index(self):
        # No programme measured: no index, so Odoo's own default stays.
        self.assertEqual(self._opening(self.engineer)['status'], 'on_track')
        figures = {'progress': 40.0, 'spi': 0.8, 'costs': None}
        with patch.object(type(self.dashboard), 'construction_update_figures',
                          lambda _self, project: figures):
            values = self._opening(self.engineer)
            self.assertEqual(values['status'], 'at_risk')
            self.assertEqual(values['progress'], 40)
            figures['spi'] = 0.5
            self.assertEqual(self._opening(self.engineer)['status'], 'off_track')
            figures['spi'] = 1.0
            self.assertEqual(self._opening(self.engineer)['status'], 'on_track')

    # --- the reminder -------------------------------------------------------

    def _job(self, name, **vals):
        return self.env['project.project'].create({
            'name': name, 'company_id': self.company.id,
            'is_construction': True, 'user_id': self.engineer.id, **vals})

    def _reminders(self, project):
        return self.env['mail.activity'].search([
            ('res_model', '=', 'project.project'), ('res_id', '=', project.id),
            ('activity_type_id', '=', self.todo.id)])

    def test_reminder_for_running_jobs_only_and_never_twice(self):
        today = fields.Date.context_today(self.env.user)
        past = fields.Date.subtract(today, days=30)
        running = self._job("Running Tower")
        practical = self._job("Practical Tower", construction_date_practical_completion=past)
        handed_over = self._job("Handed Tower", construction_date_handover=past)
        closed = self._job("Closed Tower", construction_date_closed=past)
        plain = self._job("Plain Job", is_construction=False)
        nobody = self._job("Nobody Tower", user_id=False)
        self.assertNotIn(handed_over.construction_closeout_state, ('running', 'practical'))
        self.assertEqual(closed.construction_closeout_state, 'closed')
        self.env.flush_all()
        messages = self.env['mail.message'].search_count([])

        self.env['project.project']._cron_remind_weekly_update()
        for project in (running, practical):
            reminder = self._reminders(project)
            self.assertEqual(len(reminder), 1, project.name)
            self.assertEqual(reminder.user_id, self.engineer)
            self.assertEqual(reminder.summary, "Write the weekly project update")
        for project in (handed_over, closed, plain, nobody):
            self.assertFalse(self._reminders(project), project.name)
        self.assertEqual(self.env['mail.message'].search_count([]), messages,
                         "the reminder is silent")

        # An open one is not doubled; a done one is followed by the next week's.
        self.env['project.project']._cron_remind_weekly_update()
        self.assertEqual(len(self._reminders(running)), 1)
        self._reminders(running)._action_done()
        self.env['project.project']._cron_remind_weekly_update()
        self.assertEqual(len(self._reminders(running)), 1)
