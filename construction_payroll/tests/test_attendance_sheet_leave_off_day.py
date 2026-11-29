# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo.tests import TransactionCase, tagged

FRIDAY = 4


def _worked(on_leave=True):
    return {'ratio': 1.0, 'overtime': 0.0, 'kind': 'punch', 'on_leave': on_leave}


def _leave():
    return {'ratio': None, 'overtime': 0.0, 'kind': 'leave_other'}


def _days(first, last):
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


@tagged('post_install', '-at_install', 'construction_attendance_sheet')
class TestLeaveOffDay(TransactionCase):
    """A Friday or a public holiday inside an approved leave is paid when the
    employee was still at work on both sides of it, and stays the leave's
    (neither earned nor absent) once the employee has gone.

    November 2026: the 13th and the 20th are Fridays.
    """

    PROFILE = {'joining_date': False, 'overtime_eligible': False}

    def _range(self, day_map, first, last, holidays=None):
        return self.env['construction.attendance.sheet']._compute_range(
            self.PROFILE, day_map, first, last, holidays or {}, FRIDAY)

    def _at_work_through(self, first, last, holidays=()):
        """A leave over [first, last], every working day of it worked."""
        return {
            d: (_leave() if d.weekday() == FRIDAY or d in holidays else _worked())
            for d in _days(first, last)
        }

    def test_friday_between_worked_leave_days_is_paid(self):
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        res = self._range(self._at_work_through(first, last), first, last)
        self.assertEqual(res['earned'][date(2026, 11, 13)], 1.0)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 1.0)
        self.assertEqual(res['neutral'], 0)
        self.assertEqual(res['attended'], 16.0)
        self.assertEqual(res['absence'], 0.0)

    def test_friday_after_the_employee_left_stays_the_leave(self):
        # Worked up to Thursday the 12th, gone from Friday the 13th.
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        day_map = {d: (_worked() if d <= date(2026, 11, 12) else _leave())
                   for d in _days(first, last)}
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 13)], 0.0)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 0.0)
        self.assertEqual(res['neutral'], 13)
        self.assertEqual(res['attended'], 3.0)
        self.assertEqual(res['absence'], 0.0)

    def test_friday_before_the_return_stays_the_leave(self):
        # Away until Friday the 20th, back on Saturday the 21st.
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        day_map = {d: (_leave() if d <= date(2026, 11, 20) else _worked())
                   for d in _days(first, last)}
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 0.0)
        self.assertEqual(res['attended'], 5.0)

    def test_public_holiday_between_worked_leave_days_is_paid(self):
        holiday = date(2026, 11, 17)
        holidays = {holiday: "Test Holiday"}
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        res = self._range(self._at_work_through(first, last, holidays), first, last, holidays)
        self.assertEqual(res['earned'][holiday], 1.0)
        self.assertEqual(res['neutral'], 0)
        self.assertEqual(res['attended'], 16.0)

    def test_public_holiday_inside_a_leave_taken_stays_the_leave(self):
        holiday = date(2026, 11, 17)
        holidays = {holiday: "Test Holiday"}
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        day_map = {d: _leave() for d in _days(first, last)}
        res = self._range(day_map, first, last, holidays)
        self.assertEqual(res['earned'][holiday], 0.0)
        self.assertEqual(res['neutral'], 16)
        self.assertEqual(res['attended'], 0.0)

    def test_friday_next_to_a_holiday_looks_past_it(self):
        # Thursday the 19th is a holiday: the Friday's neighbours are the
        # Wednesday and the Saturday, both worked.
        holidays = {date(2026, 11, 19): "Test Holiday"}
        first, last = date(2026, 11, 16), date(2026, 11, 25)
        res = self._range(self._at_work_through(first, last, holidays), first, last, holidays)
        self.assertEqual(res['earned'][date(2026, 11, 19)], 1.0)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 1.0)
        self.assertEqual(res['neutral'], 0)

    def test_last_friday_of_the_period_is_judged_by_the_day_before(self):
        first, last = date(2026, 11, 16), date(2026, 11, 20)
        day_map = self._at_work_through(first, date(2026, 11, 25))
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 1.0)

        day_map[date(2026, 11, 19)] = _leave()
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 0.0)

    def test_friday_with_no_worked_side_stays_the_leave(self):
        # Both neighbours exist but neither was worked: an absent Thursday
        # does not turn the Friday of a leave into an absence either.
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        day_map = self._at_work_through(first, last)
        day_map[date(2026, 11, 12)] = {'ratio': 0.0, 'overtime': 0.0, 'kind': 'punch'}
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 13)], 0.0)
        self.assertIn(date(2026, 11, 12), res['absent_dates'])
        self.assertNotIn(date(2026, 11, 13), res['absent_dates'])

    def test_friday_outside_any_leave_is_unchanged(self):
        first, last = date(2026, 11, 10), date(2026, 11, 25)
        day_map = {d: _worked(on_leave=False) for d in _days(first, last)
                   if d.weekday() != FRIDAY}
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 13)], 1.0)
        del day_map[date(2026, 11, 19)]
        res = self._range(day_map, first, last)
        self.assertEqual(res['earned'][date(2026, 11, 20)], 0.0)
        self.assertIn(date(2026, 11, 20), res['absent_dates'])

    def test_status_of_a_friday_inside_a_leave(self):
        status = self.env['construction.attendance.sheet']._day_status
        leave = _leave()
        self.assertEqual(status(leave, 1.0, False, True), 'Off Day')
        self.assertEqual(status(leave, 0.0, False, True), 'On Leave')
        self.assertEqual(status(leave, 0.0, False, False), 'On Leave')
        self.assertEqual(status(leave, 1.0, True, False), 'Holiday')
