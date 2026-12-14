# -*- coding: utf-8 -*-
from datetime import date, datetime, time, timedelta
from unittest.mock import MagicMock, patch

import pytz

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged

SERVER_TZ = pytz.timezone('Etc/GMT-4')

REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'
# A day of 2037: a database with real data has its own sheets and punches in 2026,
# and its real machines punched far outside the dormant window of 2037.
DAY = date(2037, 10, 5)
STATE_KEYS = ('sync_failures', 'sync_failing_since', 'sync_last_error', 'sync_alerted',
              'alert_disabled', 'alert_hour', 'alert_dormant_days', 'alert_failed_runs',
              'alert_skip_days_off')


def utc(day, hour, minute=0):
    """Site wall time on ``day`` as a stored (naive UTC) datetime."""
    return SERVER_TZ.localize(datetime.combine(day, time(hour, minute))) \
        .astimezone(pytz.utc).replace(tzinfo=None)


@tagged('post_install', '-at_install', 'construction_attendance_alerts')
class TestMachineAlerts(TransactionCase):
    """A machine that stops punching on a working day, and a BioCloud sync
    that keeps failing, are reported once to the HR administrators and the
    time keepers concerned, and once more when they work again."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.ICP = cls.env['ir.config_parameter'].sudo()
        # Only the notifications of these tests count: the database may hold
        # real ones (a staging copy whose own sync fails posts them too).
        cls.message_floor = cls.env['mail.message'].sudo().search(
            [], order='id desc', limit=1).id or 0
        for key in STATE_KEYS:
            cls.ICP.set_param('construction_attendance.' + key, False)
        cls.ICP.set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        cls.ICP.set_param('construction_attendance.api_token', 'test-token')

        cls.Machine = cls.env['construction.attendance.machine']
        cls.company = cls.env.company
        cls.other = cls.env['res.company'].create({'name': "Alerts Other Co"})
        own = {'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)]}
        cls.hr_admin = new_test_user(
            cls.env, 'alerts_hr_admin',
            'base.group_user,construction_attendance.group_construction_hr_admin', **own)
        cls.keeper = new_test_user(
            cls.env, 'alerts_keeper',
            'base.group_user,construction_attendance.group_construction_time_keeper', **own)
        cls.far_keeper = new_test_user(
            cls.env, 'alerts_far_keeper',
            'base.group_user,construction_attendance.group_construction_time_keeper',
            company_id=cls.other.id, company_ids=[(6, 0, cls.other.ids)])
        cls.project = cls.env['project.project'].create(
            {'name': "Alerts Site", 'company_id': cls.company.id})
        cls.machine = cls.Machine.create(
            {'machine_id': 'ALRT-DEV-1', 'project_id': cls.project.id})

        # A working day and a day off of the company's schedule, in 2037.
        cls.workday = cls.day_off = None
        for offset in range(21):
            day = DAY + timedelta(days=offset)
            works = cls.Machine._construction_is_working_day(cls.company, day)
            if works and not cls.workday:
                cls.workday = day
            if not works and not cls.day_off:
                cls.day_off = day
        assert cls.workday, "the company's schedule has no working day"

    def _notes(self, record=None, subject=None):
        domain = [('message_type', '=', 'user_notification'),
                  ('id', '>', self.message_floor)]
        if record:
            domain += [('model', '=', record._name), ('res_id', '=', record.id)]
        if subject:
            domain += [('subject', '=', subject)]
        return self.env['mail.message'].sudo().search(domain)

    def _response(self, status=200, punches=()):
        response = MagicMock(status_code=status)
        response.json.return_value = {'message': list(punches)}
        return response

    # ------------------------------------------------------------------
    def test_silent_machine_reported_once_then_back(self):
        self.machine.sudo().last_punch = utc(self.workday - timedelta(days=1), 17)

        self.assertFalse(self.Machine._construction_check_silent(now=utc(self.workday, 9, 30)),
                         "before the alert hour nothing is silent")
        self.assertEqual(self.Machine._construction_check_silent(now=utc(self.workday, 11)),
                         self.machine)
        self.assertTrue(self.machine.silent)
        notes = self._notes(self.machine)
        self.assertEqual(len(notes), 1)
        self.assertIn(self.hr_admin.partner_id, notes.partner_ids)
        self.assertIn(self.keeper.partner_id, notes.partner_ids)
        self.assertNotIn(self.far_keeper.partner_id, notes.partner_ids,
                         "a time keeper of another company is not told")

        # The next hourly run says nothing more.
        self.assertFalse(self.Machine._construction_check_silent(now=utc(self.workday, 12)))
        self.assertEqual(len(self._notes(self.machine)), 1)

        # The machine punches again.
        self.Machine._construction_record_punches({'ALRT-DEV-1': utc(self.workday, 12, 15)})
        self.assertFalse(self.machine.silent)
        self.assertEqual(self.machine.last_punch, utc(self.workday, 12, 15))
        self.assertEqual(len(self._notes(self.machine)), 2, "told that it works again")

    def test_machine_not_reported(self):
        machine = self.machine.sudo()
        now = utc(self.workday, 11)

        machine.last_punch = utc(self.workday - timedelta(days=30), 17)
        self.assertFalse(self.Machine._construction_check_silent(now=now), "out of use (dormant)")

        machine.last_punch = False
        self.assertFalse(self.Machine._construction_check_silent(now=now), "never seen punching")

        machine.last_punch = utc(self.workday - timedelta(days=1), 17)
        self.ICP.set_param('construction_attendance.alert_disabled', 'True')
        self.assertFalse(self.Machine._construction_check_silent(now=now), "alerts turned off")
        self.ICP.set_param('construction_attendance.alert_disabled', False)

        self.assertFalse(machine.silent)
        self.assertFalse(self._notes(self.machine))

    def test_days_off_checked_unless_skipped(self):
        """Sites sometimes work on Fridays and public holidays, so those days
        are checked too; the Skip Days Off setting leaves them out."""
        machine = self.machine.sudo()
        calendar = self.company.resource_calendar_id
        if calendar:
            self.env['resource.calendar.leaves'].create({
                'name': "Alerts public holiday", 'calendar_id': calendar.id,
                'date_from': utc(self.workday, 0), 'date_to': utc(self.workday, 23, 59)})
        days = [self.workday] + ([self.day_off] if self.day_off else [])

        self.ICP.set_param('construction_attendance.alert_skip_days_off', 'True')
        for day in days if calendar else days[1:]:
            machine.last_punch = utc(day - timedelta(days=1), 17)
            self.assertFalse(self.Machine._construction_check_silent(now=utc(day, 11)),
                             "%s is a day off or a public holiday, and skipped" % day)

        self.ICP.set_param('construction_attendance.alert_skip_days_off', False)
        for day in days:
            machine.write({'silent': False, 'last_punch': utc(day - timedelta(days=1), 17)})
            self.assertEqual(self.Machine._construction_check_silent(now=utc(day, 11)), self.machine,
                             "%s is checked like any other day" % day)

    def test_unchanged_line_is_not_written(self):
        employee = self.env['hr.employee'].create(
            {'name': "Alerts Worker", 'barcode': 'ALRT370001', 'company_id': self.company.id})
        day = self.env['construction.attendance'].create(
            {'name': "Alerts write day", 'date': DAY, 'type': 'Regular Day'})
        vals = {'employee_id': employee.id, 'attendance_id': 'ALRT370001',
                'first_punch': '2037-10-05 03:00:00', 'last_punch': '2037-10-05 12:00:00',
                'punch_machine_id': 'ALRT-DEV-1', 'error_note': False}
        line = self.env['construction.attendance.line'].create(dict(vals, external_id=day.id))
        changed = self.env['construction.attendance']._construction_changed_line_vals
        self.assertEqual(changed(line, vals), {}, "the same values write nothing")
        self.assertEqual(changed(line, dict(vals, last_punch='2037-10-05 13:00:00')),
                         {'last_punch': '2037-10-05 13:00:00'}, "only what changed")

    def test_sync_keeps_newest_punch_per_machine(self):
        day = self.env['construction.attendance'].create(
            {'name': "Alerts day", 'date': DAY, 'type': 'Regular Day'})
        punches = [
            # Nobody has this badge: the machine still worked.
            {'VerifyTime': '2037-10-05 07:00:00', 'BadgeNumber': 'NOBODY-ALRT',
             'DeviceSerialNumber': 'ALRT-DEV-1'},
            {'VerifyTime': '2037-10-05 16:30:00', 'BadgeNumber': 'NOBODY-ALRT',
             'DeviceSerialNumber': 'ALRT-DEV-1'},
        ]
        with patch(REQUESTS_POST, return_value=self._response(punches=punches)):
            self.assertTrue(day.fetch_bioclock_data())
        self.assertEqual(self.machine.last_punch, utc(DAY, 16, 30))

        older = [{'VerifyTime': '2037-10-05 06:00:00', 'BadgeNumber': 'NOBODY-ALRT',
                  'DeviceSerialNumber': 'ALRT-DEV-1'}]
        with patch(REQUESTS_POST, return_value=self._response(punches=older)):
            day.fetch_bioclock_data()
        self.assertEqual(self.machine.last_punch, utc(DAY, 16, 30),
                         "an older punch never moves Last Punch back")

    def test_failing_sync_reported_once_then_back(self):
        today = fields.Date.context_today(self.env['construction.attendance'])
        Sheet = self.env['construction.attendance']
        if not Sheet.search([('date', '=', today)]):
            Sheet.create({'name': "Alerts today", 'date': today, 'type': 'Regular Day'})

        with patch(REQUESTS_POST, return_value=self._response(status=500)):
            for _run in range(5):
                Sheet.fetch_bioclock_data()
            self.assertFalse(self._notes(subject="BioCloud sync is failing"),
                             "five failed runs (50 minutes) are not yet an alert")
            for _run in range(2):
                Sheet.fetch_bioclock_data()
        self.assertEqual(self.ICP.get_param('construction_attendance.sync_failures'), '7')
        alerts = self._notes(subject="BioCloud sync is failing")
        self.assertEqual(len(alerts), 1, "told once, at the sixth failed run")
        self.assertIn(self.hr_admin.partner_id, alerts.partner_ids)
        self.assertIn(self.far_keeper.partner_id, alerts.partner_ids,
                      "the sync concerns every time keeper")
        self.assertIn('HTTP 500', self.env['res.config.settings'].new({}).construction_att_sync_status)

        with patch(REQUESTS_POST, return_value=self._response()):
            Sheet.fetch_bioclock_data()
        self.assertFalse(self.ICP.get_param('construction_attendance.sync_failures'))
        self.assertEqual(len(self._notes(subject="BioCloud sync works again")), 1)
        self.assertEqual(self.env['res.config.settings'].new({}).construction_att_sync_status, "Working")

    def test_scheduled_sync_makes_a_missing_day(self):
        """When the daily job missed today, the 10-minute sync makes the day
        itself, so today's punches are kept and the run is not a failure."""
        Sheet = self.env['construction.attendance']
        today = fields.Date.context_today(Sheet)
        # Today's sheet, if the database has one, goes out of the way.
        Sheet.search([('date', '=', today)]).write({'date': date(1990, 1, 1)})
        with patch(REQUESTS_POST, return_value=self._response()):
            self.assertTrue(Sheet.fetch_bioclock_data())
        self.assertTrue(Sheet.search([('date', '=', today)]), "today's day is made")
        self.assertFalse(self.ICP.get_param('construction_attendance.sync_failures'))

    def test_missing_settings_count_as_failure(self):
        self.ICP.set_param('construction_attendance.api_token', False)
        self.assertFalse(self.env['construction.attendance'].fetch_bioclock_data())
        self.assertEqual(self.ICP.get_param('construction_attendance.sync_failures'), '1')
        self.assertIn('token', self.ICP.get_param('construction_attendance.sync_last_error'))

    def test_public_holidays_are_read_by_the_payroll_reader(self):
        """One reader of public holidays for every module, construction_payroll's
        _construction_public_holidays: a holiday of another company is not a day off
        here, a holiday of this company is."""
        # A holiday's company is read-only, taken from its calendar or from
        # the current company: each is created in its own company.
        Leave = self.env['resource.calendar.leaves']
        Leave.with_company(self.other).create({
            'name': "Other company's holiday", 'calendar_id': False,
            'date_from': utc(self.workday, 0), 'date_to': utc(self.workday, 23, 59)})
        self.assertTrue(self.Machine._construction_is_working_day(self.company, self.workday))
        Leave.with_company(self.company).create({
            'name': "Alerts own holiday", 'calendar_id': False,
            'date_from': utc(self.workday, 0), 'date_to': utc(self.workday, 23, 59)})
        self.assertFalse(self.Machine._construction_is_working_day(self.company, self.workday))
