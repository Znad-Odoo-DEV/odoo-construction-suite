# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo.tests import TransactionCase, tagged

FRIDAY = 4


@tagged('post_install', '-at_install', 'construction_payroll_public_holiday')
class TestNativePublicHoliday(TransactionCase):
    """Payroll reads Odoo's own Public Holidays: resource.calendar.leaves with
    no resource. The calendar is at UTC+4, so a local day starts at 20:00 UTC the day
    before."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.other = cls.env['res.company'].create({'name': 'Construction Holiday Other Co'})
        cls.calendar = cls.env['resource.calendar'].create({
            'name': 'Construction Holiday Calendar', 'tz': 'Asia/Dubai',
            'company_id': cls.company.id})
        cls.Leave = cls.env['resource.calendar.leaves']

    def _holiday(self, name, day, company=None, calendar=None, last=None):
        """A public holiday over the local days ``day`` to ``last`` (UTC+4)."""
        last = last or day
        return self.Leave.create({
            'name': name,
            'company_id': (company or self.company).id,
            'calendar_id': calendar.id if calendar else False,
            'resource_id': False,
            'date_from': datetime(day.year, day.month, day.day) - timedelta(hours=4),
            'date_to': datetime(last.year, last.month, last.day, 19, 59, 59),
        })

    def test_native_holiday_is_read_for_its_company_only(self):
        self._holiday('Construction Test Day', date(2026, 8, 10))
        self.assertEqual(
            self.company._construction_public_holidays(date(2026, 8, 1), date(2026, 8, 31)),
            {date(2026, 8, 10): 'Construction Test Day'})
        self.assertEqual(
            self.other._construction_public_holidays(date(2026, 8, 1), date(2026, 8, 31)), {})
        # Outside the span it is not read.
        self.assertEqual(
            self.company._construction_public_holidays(date(2026, 8, 11), date(2026, 8, 31)), {})

    def test_multi_day_holiday_gives_every_local_day(self):
        self._holiday('Construction Long', date(2026, 8, 10), last=date(2026, 8, 12))
        self.assertEqual(
            set(self.company._construction_public_holidays(date(2026, 8, 11), date(2026, 8, 31))),
            {date(2026, 8, 11), date(2026, 8, 12)})

    def test_calendar_holiday_applies_to_that_calendar_only(self):
        self._holiday('Construction Calendar Day', date(2026, 8, 12), calendar=self.calendar)
        other_calendar = self.calendar.copy({'name': 'Construction Other Calendar'})
        span = (date(2026, 8, 1), date(2026, 8, 31))
        self.assertEqual(
            self.company._construction_public_holidays(*span, calendar=self.calendar),
            {date(2026, 8, 12): 'Construction Calendar Day'})
        self.assertEqual(self.company._construction_public_holidays(*span, calendar=other_calendar), {})
        self.assertEqual(self.company._construction_public_holidays(*span), {})

    def test_holiday_of_all_calendars_applies_to_each_calendar(self):
        self._holiday('Construction All Day', date(2026, 8, 13))
        self.assertEqual(
            self.company._construction_public_holidays(
                date(2026, 8, 1), date(2026, 8, 31), calendar=self.calendar),
            {date(2026, 8, 13): 'Construction All Day'})

    def test_time_off_of_one_resource_is_not_a_public_holiday(self):
        employee = self.env['hr.employee'].create({
            'name': 'Construction Holiday Person', 'resource_calendar_id': self.calendar.id})
        self.Leave.create({
            'name': 'Construction Personal', 'resource_id': employee.resource_id.id,
            'calendar_id': self.calendar.id,
            'date_from': datetime(2026, 8, 9, 20, 0, 0),
            'date_to': datetime(2026, 8, 10, 19, 59, 59)})
        self.assertEqual(
            self.company._construction_public_holidays(date(2026, 8, 1), date(2026, 8, 31)), {})

    def test_sheet_reads_the_native_holiday(self):
        self._holiday('Construction Sheet Day', date(2026, 8, 10))
        sheet = self.env['construction.attendance.sheet'].new({'company_id': self.company.id})
        self.assertEqual(
            sheet._get_public_holidays(date(2026, 8, 1), date(2026, 8, 31)),
            {date(2026, 8, 10): 'Construction Sheet Day'})

    def test_weekday_holiday_without_punches_is_paid_not_absent(self):
        # Monday 10 August 2026 is a holiday; nobody punched.
        self._holiday('Construction Paid Day', date(2026, 8, 10))
        sheet = self.env['construction.attendance.sheet'].new({'company_id': self.company.id})
        holidays = sheet._get_public_holidays(date(2026, 8, 9), date(2026, 8, 11))
        profile = {'joining_date': False, 'overtime_eligible': False}
        day = date(2026, 8, 10)
        day_map = sheet._build_day_map({}, {}, {}, holidays, FRIDAY)
        res = sheet._compute_range(profile, day_map, day, day, holidays, FRIDAY)
        self.assertEqual(res['earned'][day], 1.0)
        self.assertEqual(res['absence'], 0.0)
        # Without the holiday the same blank day is an absence.
        day_map = sheet._build_day_map({}, {}, {}, {}, FRIDAY)
        res = sheet._compute_range(profile, day_map, day, day, {}, FRIDAY)
        self.assertEqual(res['earned'].get(day, 0.0), 0.0)
        self.assertEqual(res['absence'], 1.0)
