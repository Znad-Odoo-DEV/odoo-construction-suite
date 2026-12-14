# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo.tests import TransactionCase, tagged

# A Monday of 2037: a database with real data has its own sheets on the days of
# 2026, and a date has one sheet only.
MONDAY = date(2037, 10, 5)


@tagged('post_install', '-at_install', 'construction_attendance_late_early')
class TestLateEarly(TransactionCase):
    """Late and Left Early minutes against a 07:00-16:00 site schedule."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.late_grace_minutes', 15)
        cls.calendar = cls.env['resource.calendar'].create({
            'name': "Late Early 07-16", 'tz': 'Etc/GMT-4',
            'attendance_ids': [(0, 0, {
                'name': 'Day %s' % d, 'dayofweek': str(d),
                'hour_from': 7.0, 'hour_to': 16.0, 'day_period': 'full_day',
            }) for d in range(0, 5)],
        })
        cls.worker = cls.env['hr.employee'].create({
            'name': "Late Early Worker", 'barcode': 'LTE370001',
            'company_id': cls.env.company.id,
            'resource_calendar_id': cls.calendar.id,
        })
        cls.sheet = cls.env['construction.attendance'].create({
            'name': "Late Early", 'date': MONDAY, 'type': 'Regular Day',
            'line_ids': [(0, 0, {'employee_id': cls.worker.id,
                                 'attendance_id': cls.worker.barcode})],
        })
        cls.line = cls.sheet.line_ids

    def _punch(self, check_in, check_out):
        """Site times as 'H:M' strings, stored as UTC (the test site is UTC+4)."""
        def utc(text):
            hours, minutes = map(int, text.split(':'))
            return (datetime.combine(MONDAY, datetime.min.time())
                    + timedelta(hours=hours - 4, minutes=minutes))
        self.line.write({'first_punch': utc(check_in), 'last_punch': utc(check_out)})

    def _result(self):
        return self.line.late_minutes, self.line.early_leave_minutes

    def test_on_time(self):
        self._punch('06:55', '16:05')
        self.assertEqual(self._result(), (0, 0))

    def test_within_grace_is_zero(self):
        self._punch('07:15', '15:45')
        self.assertEqual(self._result(), (0, 0))

    def test_beyond_grace_counts_full_minutes(self):
        self._punch('07:20', '16:00')
        self.assertEqual(self._result(), (20, 0))

    def test_early_leave(self):
        self._punch('07:00', '15:30')
        self.assertEqual(self._result(), (0, 30))

    def test_one_punch_gives_no_figure(self):
        # 07:30 alone may be a late check-in or an early check-out.
        self._punch('07:30', '07:30')
        self.assertTrue(self.line.missing_checkout)
        self.assertEqual(self._result(), (0, 0))

    def test_check_in_after_the_schedule_is_not_late(self):
        # An evening shift on a day schedule: not ten hours late.
        self._punch('18:00', '23:00')
        self.assertEqual(self._result(), (0, 0))

    def test_off_day_is_zero(self):
        self.sheet.type = 'Off Day'
        self._punch('09:00', '12:00')
        self.assertEqual(self._result(), (0, 0))

    def test_day_without_schedule_is_zero(self):
        # A Saturday: the calendar has rows Monday to Friday only.
        saturday = MONDAY + timedelta(days=5)
        sheet = self.env['construction.attendance'].create({
            'name': "Late Early Sat", 'date': saturday, 'type': 'Regular Day',
            'line_ids': [(0, 0, {'employee_id': self.worker.id,
                                 'attendance_id': self.worker.barcode})],
        })
        sheet.line_ids.write({
            'first_punch': datetime.combine(saturday, datetime.min.time()) + timedelta(hours=8),
            'last_punch': datetime.combine(saturday, datetime.min.time()) + timedelta(hours=9),
        })
        self.assertEqual((sheet.line_ids.late_minutes, sheet.line_ids.early_leave_minutes), (0, 0))

    def test_flexible_hours_is_zero(self):
        self.calendar.flexible_hours = True
        self._punch('09:00', '12:00')
        self.assertEqual(self._result(), (0, 0))

    def test_site_working_hours_win(self):
        # A building that opens at 08:00: 08:10 is on time there, while the
        # employee's own 07:00 schedule would make it 70 minutes late.
        site_hours = self.env['resource.calendar'].create({
            'name': "Late Early Site 08-17", 'tz': 'Etc/GMT-4',
            'attendance_ids': [(0, 0, {
                'name': 'Day %s' % d, 'dayofweek': str(d),
                'hour_from': 8.0, 'hour_to': 17.0, 'day_period': 'full_day',
            }) for d in range(0, 5)],
        })
        project = self.env['project.project'].create({'name': "Late Early Site"})
        self.line.write({'project_id': project.id, 'project_override': True})
        self._punch('08:10', '17:00')
        self.assertEqual(self._result(), (70, 0))
        # Setting the site's hours recomputes the open months by itself.
        project.construction_resource_calendar_id = site_hours
        self.line.invalidate_recordset(['late_minutes', 'early_leave_minutes'])
        self.assertEqual(self._result(), (0, 0))

    def test_grace_setting_change(self):
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.late_grace_minutes', 30)
        self._punch('07:20', '15:40')
        self.assertEqual(self._result(), (0, 0))
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.late_grace_minutes', 5)
        self._punch('07:20', '15:40')
        self.assertEqual(self._result(), (20, 20))
