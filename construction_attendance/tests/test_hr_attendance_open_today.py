# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo.tests import TransactionCase, tagged

# Days of 2037: a database with real data has its own sheets on the days of 2026,
# and a date has one sheet only. 07:00 on site (UTC+4) = 03:00 UTC.
DAY_1 = date(2037, 11, 10)
DAY_2 = date(2037, 11, 11)
IN_1 = datetime(2037, 11, 10, 3, 0)
IN_2 = datetime(2037, 11, 11, 3, 0)
NOON_1 = '2037-11-10 08:00:00'   # 12:00 on site on DAY_1
NOON_2 = '2037-11-11 08:00:00'


@tagged('post_install', '-at_install', 'construction_attendance_open_today')
class TestHrAttendanceOpenToday(TransactionCase):
    """Today's check-in with no check-out (no second punch more than 15
    minutes after it) is mirrored as an OPEN hr.attendance, so the employee shows
    present (green) on the Employees cards; any earlier day is closed at its
    check-in, and an open record never blocks the next day."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_str(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.worker = cls.env['hr.employee'].create({
            'name': "OT Site Worker", 'barcode': 'OTL370001',
            'employee_type_id': cls.env.ref('construction_payroll.employee_type_worker').id})
        cls.sheet_1 = cls._sheet(DAY_1)
        cls.sheet_2 = cls._sheet(DAY_2)
        cls.line_1 = cls.sheet_1.line_ids
        cls.line_2 = cls.sheet_2.line_ids

    @classmethod
    def _sheet(cls, day):
        return cls.env['construction.attendance'].create({
            'name': "OT %s" % day, 'date': day, 'type': 'Regular Day',
            'line_ids': [(0, 0, {'employee_id': cls.worker.id,
                                 'attendance_id': cls.worker.barcode})],
        })

    def _attendance(self, check_in):
        return self.env['hr.attendance'].search([
            ('employee_id', '=', self.worker.id), ('check_in', '=', check_in)])

    def test_today_check_in_only_stays_open_and_present(self):
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1})
        self.assertTrue(self.line_1.missing_checkout)
        with freeze_time(NOON_1):
            self.sheet_1.transfer_to_hr_attendance()
            att = self._attendance(IN_1)
            self.assertEqual(len(att), 1)
            self.assertFalse(att.check_out)
            self.worker.invalidate_recordset()
            self.assertEqual(self.worker.attendance_state, 'checked_in')
            self.assertEqual(self.worker.hr_presence_state, 'present')

    def test_today_double_tap_within_15_minutes_stays_open(self):
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1 + timedelta(minutes=5)})
        self.assertTrue(self.line_1.missing_checkout)
        with freeze_time(NOON_1):
            self.sheet_1.transfer_to_hr_attendance()
            self.assertFalse(self._attendance(IN_1).check_out)

    def test_today_real_check_out_is_written(self):
        # Exactly 15 minutes is still the same punch (the line's rule, shared
        # with construction_payroll); a second punch later than that is the check-out.
        same = IN_1 + timedelta(minutes=15)
        self.line_1.write({'first_punch': IN_1, 'last_punch': same})
        self.assertTrue(self.line_1.missing_checkout)
        out = IN_1 + timedelta(minutes=16)
        self.line_1.write({'last_punch': out})
        self.assertFalse(self.line_1.missing_checkout)
        with freeze_time(NOON_1):
            self.sheet_1.transfer_to_hr_attendance()
            self.assertEqual(self._attendance(IN_1).check_out, out)

    def test_earlier_day_check_in_only_is_closed_at_check_in(self):
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1})
        with freeze_time(NOON_2):
            self.sheet_1.transfer_to_hr_attendance()
            self.assertEqual(self._attendance(IN_1).check_out, IN_1)

    def test_yesterday_open_never_blocks_today(self):
        """Yesterday was left open; today only is transferred (the button):
        yesterday is closed and mirrored again first - with the check-out its
        line got since - and today opens without "hasn't checked out"."""
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1})
        with freeze_time(NOON_1):
            self.sheet_1.transfer_to_hr_attendance()
        self.assertFalse(self._attendance(IN_1).check_out)

        out_1 = IN_1 + timedelta(hours=9)
        self.line_1.write({'last_punch': out_1})
        self.line_2.write({'first_punch': IN_2, 'last_punch': IN_2})
        with freeze_time(NOON_2):
            self.sheet_2.transfer_to_hr_attendance()
            self.assertEqual(self._attendance(IN_1).check_out, out_1)
            self.assertFalse(self._attendance(IN_2).check_out)
        open_records = self.env['hr.attendance'].search([
            ('employee_id', '=', self.worker.id), ('check_out', '=', False)])
        self.assertEqual(open_records, self._attendance(IN_2))

    def test_yesterday_open_with_no_exit_is_closed_at_check_in(self):
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1})
        with freeze_time(NOON_1):
            self.sheet_1.transfer_to_hr_attendance()
        self.line_2.write({'first_punch': IN_2, 'last_punch': IN_2})
        with freeze_time(NOON_2):
            self.sheet_2.transfer_to_hr_attendance()
            self.assertEqual(self._attendance(IN_1).check_out, IN_1)
            self.assertFalse(self._attendance(IN_2).check_out)

    def test_hourly_run_opens_today_then_closes_on_the_check_out(self):
        self.line_1.write({'first_punch': IN_1, 'last_punch': IN_1})
        Sheet = self.env['construction.attendance']
        with freeze_time(NOON_1):
            Sheet.run_hourly_transfer()
            self.assertFalse(self._attendance(IN_1).check_out)
        out_1 = IN_1 + timedelta(hours=9)
        self.line_1.write({'last_punch': out_1})
        with freeze_time('2037-11-10 13:00:00'):   # 17:00 on site
            Sheet.run_hourly_transfer()
            self.assertEqual(self._attendance(IN_1).check_out, out_1)

    def test_hourly_run_after_midnight_closes_yesterday(self):
        """01:00 on site on a day with no sheet yet: yesterday's open record is
        closed at its check-in (no check-out punch came)."""
        self.line_2.write({'first_punch': IN_2, 'last_punch': IN_2})
        Sheet = self.env['construction.attendance']
        with freeze_time(NOON_2):
            Sheet.run_hourly_transfer()
            self.assertFalse(self._attendance(IN_2).check_out)
        self.assertFalse(Sheet.search([('date', '=', date(2037, 11, 12))]))
        with freeze_time('2037-11-11 21:00:00'):   # 01:00 on site, 12 Nov
            Sheet.run_hourly_transfer()
            self.assertEqual(self._attendance(IN_2).check_out, IN_2)

    def test_hourly_cron_is_there(self):
        cron = self.env.ref('construction_attendance.ir_cron_transfer_today_to_hr_attendance')
        self.assertTrue(cron.active)
        self.assertEqual((cron.interval_number, cron.interval_type), (1, 'hours'))
        self.assertEqual(cron.code.strip(), 'model.run_hourly_transfer()')
