# -*- coding: utf-8 -*-
import json
from datetime import date, datetime
from unittest.mock import patch

import psycopg2
from freezegun import freeze_time

from odoo.tests import TransactionCase, tagged

from ..models.construction_attendance_timesheet import (
    LAST_RUN_PARAM, PENDING_PARAM, RECENT_DAYS, TIMESHEET_TAG)

LOGGER = 'odoo.addons.construction_attendance.models.construction_attendance_timesheet'

# Site days; 05:00-14:00 UTC is 09:00-18:00 on the site (UTC+4). Days of 2030,
# so that a database with real punches (a database with real data) has no sheet or
# line of its own on them.
OLD_DAY = date(2030, 9, 6)
NEXT_DAY = date(2030, 9, 7)
RECENT_DAY = date(2030, 9, 30)
NOW = '2030-10-01 08:00:00'  # UTC: 1 October on the site, so 22-30 Sep are recent


@tagged('post_install', '-at_install', 'construction_attendance_timesheet')
class TestTimesheetPerDay(TransactionCase):
    """A run writes each day whole or leaves it as it was, and the daily run
    writes only the recent days and the older days whose punches changed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.project = cls.env['project.project'].create({'name': "Per Day Site"})
        cls.employee = cls.env['hr.employee'].create({'name': "Per Day Worker"})
        Att = cls.env['hr.attendance'].sudo()
        cls.days = {}
        for day in (OLD_DAY, NEXT_DAY, RECENT_DAY):
            check_in = datetime(day.year, day.month, day.day, 5, 0)
            check_out = datetime(day.year, day.month, day.day, 14, 0)
            line_vals = {
                'employee_id': cls.employee.id, 'project_id': cls.project.id,
                'first_punch': check_in, 'last_punch': check_out}
            # one sheet per date: add the line to the day's sheet if it has one
            sheet = cls.env['construction.attendance'].search([('date', '=', day)], limit=1)
            if sheet:
                sheet.write({'line_ids': [(0, 0, line_vals)]})
            else:
                sheet = cls.env['construction.attendance'].create({
                    'name': "Per day %s" % day, 'date': day, 'type': 'Regular Day',
                    'line_ids': [(0, 0, line_vals)]})
            line = sheet.line_ids.filtered(lambda l: l.employee_id == cls.employee)
            att = Att.search([('employee_id', '=', cls.employee.id),
                              ('check_in', '=', check_in)]) or Att.create({
                'employee_id': cls.employee.id,
                'check_in': check_in, 'check_out': check_out})
            cls.days[day] = (line, att)
        # A real run's days still owed (a database with real data) are not this test's.
        cls.env['ir.config_parameter'].sudo().set_param(PENDING_PARAM, False)
        cls.env.flush_all()

    def _lines(self, day):
        return self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', self.employee.id), ('date', '=', day),
            ('name', '=like', TIMESHEET_TAG + '%')])

    def _written_at(self, day, when):
        """Pretend the day's punches were last written at `when`."""
        line, att = self.days[day]
        self.env.cr.execute(
            "UPDATE construction_attendance_line SET write_date = %s WHERE id IN %s",
            (when, tuple(line.ids)))
        self.env.cr.execute(
            "UPDATE hr_attendance SET write_date = %s WHERE id IN %s",
            (when, tuple(att.ids)))
        self.env.invalidate_all()

    # ------------------------------------------------------------------
    # each day whole, or as it was
    # ------------------------------------------------------------------
    def test_a_day_that_fails_keeps_its_previous_lines(self):
        Att = self.env['construction.attendance']
        Att.construction_generate_timesheets(OLD_DAY, NEXT_DAY)
        before_old, before_next = self._lines(OLD_DAY), self._lines(NEXT_DAY)
        self.assertTrue(before_old and before_next, "both days are written")

        Analytic = type(self.env['account.analytic.line'])
        create = Analytic.create

        def connection_lost_on_next_day(records, vals_list):
            rows = vals_list if isinstance(vals_list, list) else [vals_list]
            if any(vals.get('date') == NEXT_DAY for vals in rows):
                raise psycopg2.InterfaceError("cursor already closed")
            return create(records, vals_list)

        # Not self.assertRaises: Odoo's rolls the whole block back, the day
        # written before the failure too. In a real run that day is already
        # committed; here (no commit in tests) it stays in the transaction.
        raised = None
        with patch.object(Analytic, 'create', connection_lost_on_next_day):
            try:
                Att.construction_generate_timesheets(OLD_DAY, NEXT_DAY)
            except psycopg2.InterfaceError as error:
                raised = error
        self.assertTrue(raised, "a lost connection stops the run")

        after_old, after_next = self._lines(OLD_DAY), self._lines(NEXT_DAY)
        self.assertTrue(after_old, "the day before the failure is written")
        self.assertFalse(after_old & before_old, "and written again, not kept")
        self.assertEqual(after_next, before_next,
                         "the day that failed keeps its previous lines, none lost")

    def test_rerun_of_a_range_replaces_and_does_not_pile_up(self):
        Att = self.env['construction.attendance']
        Att.construction_generate_timesheets(OLD_DAY, NEXT_DAY)
        hours = sum(self._lines(OLD_DAY).mapped('unit_amount'))
        Att.construction_generate_timesheets(OLD_DAY, NEXT_DAY)
        self.assertEqual(sum(self._lines(OLD_DAY).mapped('unit_amount')), hours)

    # ------------------------------------------------------------------
    # the daily run: recent days and changed days only
    # ------------------------------------------------------------------
    @freeze_time(NOW)
    def test_daily_run_writes_recent_and_changed_days_only(self):
        Att = self.env['construction.attendance']
        ICP = self.env['ir.config_parameter'].sudo()
        Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        old_lines = self._lines(OLD_DAY)
        self.assertTrue(old_lines)

        # the old day's punches were last touched long before the last run
        self._written_at(OLD_DAY, '2030-09-10 10:00:00')
        ICP.set_param(LAST_RUN_PARAM, '2030-09-30 00:00:00')
        Att.construction_generate_timesheets()
        self.assertTrue(self._lines(RECENT_DAY), "a recent day is written")
        self.assertEqual(self._lines(OLD_DAY), old_lines,
                         "an old day nobody touched is left alone")
        self.assertEqual(ICP.get_param(LAST_RUN_PARAM), NOW,
                         "the run notes when it started")

        # a correction on the old day after that run brings the day back in
        self._written_at(OLD_DAY, '2030-10-01 07:30:00')
        Att.construction_generate_timesheets()
        self.assertTrue(self._lines(OLD_DAY))
        self.assertFalse(self._lines(OLD_DAY) & old_lines,
                         "the changed old day is written again")

    @freeze_time(NOW)
    def test_first_daily_run_writes_only_the_recent_days(self):
        Att = self.env['construction.attendance']
        self.env['ir.config_parameter'].sudo().set_param(LAST_RUN_PARAM, False)
        Att.construction_generate_timesheets()
        self.assertTrue(self._lines(RECENT_DAY))
        self.assertFalse(self._lines(OLD_DAY),
                         "without a previous run nothing older is read")

    # ------------------------------------------------------------------
    # a run stopped by its time goes on from the next day
    # ------------------------------------------------------------------
    @freeze_time(NOW)
    def test_daily_run_stopped_by_its_time_goes_on_from_the_next_day(self):
        Att = self.env['construction.attendance'].with_context(ir_cron_progress_id=1)
        ICP = self.env['ir.config_parameter'].sudo()
        Cron = type(self.env['ir.cron'])
        # the old day changed after the last whole run, so the run owes it;
        # changed ten minutes before the run, within CHANGE_MARGIN of every
        # call, which must not take it again once it is written
        ICP.set_param(LAST_RUN_PARAM, '2030-09-30 00:00:00')
        self._written_at(OLD_DAY, '2030-10-01 07:50:00')

        with patch.object(Cron, '_commit_progress', lambda *a, **kw: 0.0):
            Att.construction_generate_timesheets()
        old_lines = self._lines(OLD_DAY)
        self.assertTrue(old_lines, "the first day owed is written")
        self.assertFalse(self._lines(RECENT_DAY), "then the time is up")
        self.assertEqual(ICP.get_param(LAST_RUN_PARAM), '2030-09-30 00:00:00',
                         "a stopped run is not a whole run")
        pending = json.loads(ICP.get_param(PENDING_PARAM))
        self.assertNotIn(str(OLD_DAY), pending['days'])
        self.assertIn(str(RECENT_DAY), pending['days'])

        # Each call has time for one day only, as in a long backlog: every
        # call must go on with the next day owed and the run must end. Were
        # the recent days, and the days changed within the margin, added again
        # on every call, each call would write the same first day again and
        # the run would not go on.
        calls = 1
        with patch.object(Cron, '_commit_progress', lambda *a, **kw: 0.0):
            while ICP.get_param(LAST_RUN_PARAM) != NOW and calls < 20:
                Att.construction_generate_timesheets()
                calls += 1
        self.assertEqual(calls, 1 + RECENT_DAYS,
                         "one call per day owed: the old day and the recent days")
        self.assertTrue(self._lines(RECENT_DAY), "the next calls write the days owed")
        self.assertEqual(self._lines(OLD_DAY), old_lines,
                         "and not again the day already written")
        self.assertFalse(ICP.get_param(PENDING_PARAM), "nothing is owed any more")

    @freeze_time(NOW)
    def test_unreadable_days_owed_are_dropped(self):
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param(PENDING_PARAM, 'not json')
        ICP.set_param(LAST_RUN_PARAM, '2030-09-30 00:00:00')
        with self.assertLogs(LOGGER, level='WARNING'):
            self.env['construction.attendance'].construction_generate_timesheets()
        self.assertTrue(self._lines(RECENT_DAY), "the run reads the changes as before")
        self.assertFalse(ICP.get_param(PENDING_PARAM))

    # ------------------------------------------------------------------
    # an employee who can no longer take a timesheet keeps his lines
    # ------------------------------------------------------------------
    def test_archived_employee_keeps_his_lines(self):
        Att = self.env['construction.attendance']
        Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        before = self._lines(OLD_DAY)
        self.assertTrue(before)
        self.employee.active = False
        # Removed, his lines could not be written back: their replacement is
        # refused, and the day is written again a line at a time, with a
        # warning per line.
        with self.assertNoLogs(LOGGER, level='WARNING'):
            Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        self.assertEqual(self._lines(OLD_DAY), before)

    def test_employee_of_another_company_keeps_his_lines(self):
        Att = self.env['construction.attendance']
        Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        before = self._lines(OLD_DAY)
        self.assertTrue(before)
        other = self.env['res.company'].search(
            [('id', '!=', self.employee.company_id.id)], limit=1) \
            or self.env['res.company'].create({'name': "Per Day Other Company"})
        with self.assertNoLogs(LOGGER, level='WARNING'):
            Att.with_context(allowed_company_ids=other.ids).construction_generate_timesheets(
                OLD_DAY, OLD_DAY)
        self.assertEqual(self._lines(OLD_DAY), before)

    def test_active_employee_is_still_written_again(self):
        Att = self.env['construction.attendance']
        Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        before = self._lines(OLD_DAY)
        Att.construction_generate_timesheets(OLD_DAY, OLD_DAY)
        after = self._lines(OLD_DAY)
        self.assertTrue(after)
        self.assertFalse(after & before, "the lines of an active employee are replaced")
