# -*- coding: utf-8 -*-
from datetime import date, datetime
from unittest.mock import patch

import psycopg2

from odoo.tests import TransactionCase, tagged

from ..models.construction_attendance_timesheet import OVERTIME_SUFFIX, TIMESHEET_TAG

# Days of 2037, whose calendar is 2026's (same weekdays): a database with real data
# has a sheet of its own on these days of 2026, and a date has one sheet only.
DAY = date(2037, 9, 6)
# 05:00-14:00 UTC is 09:00-18:00 on the site (UTC+4)
CHECK_IN = datetime(2037, 9, 6, 5, 0)
CHECK_OUT = datetime(2037, 9, 6, 14, 0)


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestTimesheetTaskKept(TransactionCase):
    """The daily re-run replaces its own [BIO] lines; what an engineer set on
    them by hand (the task) must survive it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Project = cls.env['project.project']
        cls.project = Project.create({'name': "Bio Test Site A"})
        cls.other_project = Project.create({'name': "Bio Test Site B"})
        cls.task = cls.env['project.task'].create({
            'name': "Bio Task 1", 'project_id': cls.project.id})
        cls.task2 = cls.env['project.task'].create({
            'name': "Bio Task 2", 'project_id': cls.project.id})
        cls.foreign_task = cls.env['project.task'].create({
            'name': "Bio Task Other", 'project_id': cls.other_project.id})
        cls.employee = cls.env['hr.employee'].create({'name': "Bio Test Employee"})
        cls.day = cls.env['construction.attendance'].create({
            'name': "Bio test day", 'date': DAY, 'type': 'Regular Day',
            'line_ids': [(0, 0, {
                'employee_id': cls.employee.id,
                'project_id': cls.project.id,
                'first_punch': CHECK_IN,
                'last_punch': CHECK_OUT,
            })],
        })
        att = cls.env['hr.attendance'].sudo().search([
            ('employee_id', '=', cls.employee.id), ('check_in', '=', CHECK_IN)])
        if not att:
            cls.env['hr.attendance'].sudo().create({
                'employee_id': cls.employee.id,
                'check_in': CHECK_IN, 'check_out': CHECK_OUT})

    def _run(self):
        self.env['construction.attendance'].construction_generate_timesheets(DAY, DAY)

    def _lines(self, project=None):
        return self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', self.employee.id), ('date', '=', DAY),
            ('name', '=like', TIMESHEET_TAG + '%'),
            ('project_id', '=', (project or self.project).id)])

    def _regular(self):
        return self._lines().filtered(lambda l: not l.name.endswith(OVERTIME_SUFFIX))

    def test_hand_set_task_survives_rerun(self):
        self._run()
        regular = self._regular()
        self.assertTrue(regular, "the run must write the regular line")
        hours = {l.name: l.unit_amount for l in self._lines()}
        regular.task_id = self.task
        self._run()
        self.assertEqual(self._regular().task_id, self.task)
        self.assertEqual({l.name: l.unit_amount for l in self._lines()}, hours,
                         "hours must not change")
        self.assertFalse(any(self._lines().mapped('amount')),
                         "an employee without an hourly cost costs nothing")
        self._run()
        self.assertEqual(self._regular().task_id, self.task, "and the next run too")

    def test_ambiguous_key_keeps_no_task(self):
        self._run()
        regular = self._regular()
        regular.task_id = self.task
        regular.copy({'task_id': self.task2.id})
        self._run()
        self.assertFalse(self._regular().mapped('task_id'))

    def test_task_of_another_project_is_not_carried(self):
        # Odoo itself keeps a line's task in the line's project, so the check
        # that guards the carry-over is tested on the helper that decides it.
        Att = self.env['construction.attendance']
        carry = {
            ('k', 1): {'task': self.task.id, 'validated': False},
            ('k', 2): {'task': self.foreign_task.id, 'validated': False},
        }
        usable = Att._construction_usable_tasks(carry)
        self.assertEqual(usable[self.task.id], self.project.id)
        self.assertEqual(usable[self.foreign_task.id], self.other_project.id)
        self.assertNotEqual(usable[self.foreign_task.id], self.project.id,
                            "a task of another project is not taken for this one")
        self.task2.active = False
        carry = {('k', 3): {'task': self.task2.id, 'validated': False}}
        self.assertNotIn(self.task2.id, Att._construction_usable_tasks(carry))
        # and through the run: an archived task is not carried
        self._run()
        self._regular().task_id = self.task
        self.task.active = False
        self._run()
        self.assertFalse(self._regular().task_id)

    def test_no_task_stays_without(self):
        self._run()
        self._run()
        self.assertFalse(self._regular().task_id)

    # ------------------------------------------------------------------
    # a run that loses its database connection stops (a closed cursor must
    # not be retried line by line, logging one error per line for one cause)
    # ------------------------------------------------------------------
    LOGGER = 'odoo.addons.construction_attendance.models.construction_attendance_timesheet'

    def test_a_lost_connection_stops_the_run(self):
        def gone(*args, **kwargs):
            raise psycopg2.InterfaceError("cursor already closed")
        Analytic = type(self.env['account.analytic.line'])
        with patch.object(Analytic, 'create', gone),                 self.assertLogs(self.LOGGER, 'INFO') as logs,                 self.assertRaises(psycopg2.InterfaceError):
            self._run()
        self.assertFalse([m for m in logs.output if 'timesheet failed for' in m],
                         "no line-by-line retry through a dead connection")

    def test_one_refused_line_does_not_stop_the_run(self):
        def refuse(*args, **kwargs):
            raise ValueError("refused")
        Analytic = type(self.env['account.analytic.line'])
        with patch.object(Analytic, 'create', refuse),                 self.assertLogs(self.LOGGER, 'WARNING') as logs:
            self._run()
        self.assertTrue([m for m in logs.output if 'timesheet failed for' in m],
                        "an ordinary refusal is still isolated and reported")
