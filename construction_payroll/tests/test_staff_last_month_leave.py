# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo.tests import TransactionCase, tagged

# November 2037 settles last month's 26..31 October; the 30th is a Friday.
# Dates no real attendance uses: construction.attendance holds one record per date.
LM_FIRST, LM_LAST = date(2037, 10, 26), date(2037, 10, 31)
FRIDAY = date(2037, 10, 30)
PERIOD_FIRST, PERIOD_LAST = date(2037, 11, 1), date(2037, 11, 25)


def _days(first, last):
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


@tagged('post_install', '-at_install', 'construction_attendance_sheet')
class TestStaffLastMonthLeave(TransactionCase):
    """Last month's days worked, added where no advance paid them, leave out
    the days of an approved leave the employee did not work: the leave salary
    pays them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'construction.attendance.line' not in cls.env or 'hr.leave' not in cls.env:
            cls.skip = True
            return
        cls.skip = False
        cls.company = cls.env.company
        Type = cls.env['hr.work.entry.type']
        # Odoo 20 merged the leave type into the work entry type, which needs
        # a payroll code and counts as an absence for time off.
        common = {'requires_allocation': False, 'request_unit': 'day',
                  'leave_validation_type': 'no_validation', 'count_as': 'absence'}
        cls.annual = Type.create(dict(common, name='Annual Leave', code='TESTSLMANN'))
        cls.sick = Type.create(dict(common, name='Sick Time Off', code='TESTSLMSICK'))
        cls.Day = cls.env['construction.attendance']

        def emp(code):
            return cls.env['hr.employee'].create({
                'name': "Staff LM Leave %s" % code, 'company_id': cls.company.id,
                # Odoo's Employee type is what puts them on the staff sheet.
                'barcode': 'SLML37%s' % code,
                'employee_type_id': cls.env.ref('hr.contract_type_employee').id,
                'wage': 3100.0})

        cls.away = emp('01')            # on leave the whole window, no punch
        cls.came_in = emp('02')         # same leave, came in every day anyway
        cls.at_work = emp('03')         # no leave, absent on the 27th
        cls.sick_one = emp('04')        # sick 26..27, no punch those days
        cls.left = emp('05')            # worked 26..28, on leave from the 29th
        cls.no_lines_leave = emp('06')  # no attendance line, on leave
        cls.no_lines = emp('07')        # no attendance line, no leave

        cls._leave(cls.away, cls.annual, LM_FIRST, date(2037, 11, 6))
        cls._leave(cls.came_in, cls.annual, LM_FIRST, date(2037, 11, 6))
        cls._leave(cls.sick_one, cls.sick, LM_FIRST, date(2037, 10, 27))
        cls._leave(cls.left, cls.annual, date(2037, 10, 29), date(2037, 11, 3))
        cls._leave(cls.no_lines_leave, cls.annual, LM_FIRST, date(2037, 11, 6))

        everyday = set(_days(LM_FIRST, LM_LAST)) - {FRIDAY}
        cls._attendance_days([
            (cls.away, set()),
            (cls.came_in, everyday),
            (cls.at_work, everyday - {date(2037, 10, 27)}),
            (cls.sick_one, everyday - {date(2037, 10, 26), date(2037, 10, 27)}),
            (cls.left, {date(2037, 10, 26), date(2037, 10, 27), date(2037, 10, 28)}),
        ])

        cls.sheet = cls.env['construction.staff.attendance'].create({
            'company_id': cls.company.id, 'month': '11', 'year': 2037,
            'only_employee_ids': [(6, 0, (
                cls.away | cls.came_in | cls.at_work | cls.sick_one | cls.left
                | cls.no_lines_leave | cls.no_lines).ids)],
        })
        cls.sheet._generate_lines(
            start_date=PERIOD_FIRST, last_date=PERIOD_LAST,
            last_month_start=LM_FIRST, last_month_end=LM_LAST)

    @classmethod
    def _leave(cls, employee, leave_type, start, end):
        leave = cls.env['hr.leave'].create({
            'employee_id': employee.id, 'work_entry_type_id': leave_type.id,
            'request_date_from': start, 'request_date_to': end,
        })
        assert leave.state == 'validate', leave.state
        return leave

    @classmethod
    def _attendance_days(cls, plan):
        """One attendance day over last month's window, made with its own
        lines - a day made without any fills one in for every employee - and
        each (employee, days punched) of ``plan`` given a line on it."""
        for day in _days(LM_FIRST, LM_LAST):
            lines = []
            for employee, punched in plan:
                vals = {'employee_id': employee.id, 'hr_employee_id': employee.id,
                        'attendance_id': employee.barcode}
                if day in punched:
                    start = datetime.combine(day, datetime.min.time())
                    vals.update(first_punch=start + timedelta(hours=4),
                                last_punch=start + timedelta(hours=13))
                lines.append((0, 0, vals))
            assert not cls.Day.search_count([('date', '=', day)]), day
            cls.Day.create({
                'name': str(day), 'date': day, 'line_ids': lines,
                'type': 'Off Day' if day.weekday() == 4 else 'Regular Day'})

    def setUp(self):
        super().setUp()
        if self.skip:
            self.skipTest("construction_attendance or Time Off is not installed")

    def _row(self, employee):
        row = self.sheet.line_ids.filtered(lambda l: l.employee_id == employee)
        self.assertEqual(len(row), 1, employee.name)
        return row

    def _status(self, employee):
        return {d.date: d.status for d in self._row(employee).day_ids
                if LM_FIRST <= d.date <= LM_LAST}

    def test_away_on_leave_worked_nothing(self):
        row = self._row(self.away)
        self.assertEqual(row.last_month_worked, 0)
        self.assertEqual(row.last_month_absence, 0)
        self.assertEqual(set(self._status(self.away).values()), {'On Leave'})

    def test_came_in_during_the_leave_worked_every_day(self):
        row = self._row(self.came_in)
        self.assertEqual(row.last_month_worked, 6)
        self.assertNotIn('On Leave', self._status(self.came_in).values())
        self.assertEqual(self._status(self.came_in)[FRIDAY], 'Off Day')

    def test_no_leave_counts_as_before(self):
        row = self._row(self.at_work)
        self.assertEqual(row.last_month_absence, 1)
        self.assertEqual(row.last_month_worked, 5)
        self.assertEqual(self._status(self.at_work)[date(2037, 10, 27)], 'Absent')

    def test_sick_leave_is_left_as_it_was(self):
        # Sick leave is not a leave day for construction_attendance: unpunched, it is
        # an absence, and nothing is taken off the days worked a second time.
        row = self._row(self.sick_one)
        self.assertEqual(row.last_month_absence, 2)
        self.assertEqual(row.last_month_worked, 4)
        self.assertNotIn('On Leave', self._status(self.sick_one).values())

    def test_leave_from_mid_window_keeps_the_days_before_it(self):
        row = self._row(self.left)
        self.assertEqual(row.last_month_worked, 3)
        status = self._status(self.left)
        for day in (date(2037, 10, 29), FRIDAY, date(2037, 10, 31)):
            self.assertEqual(status[day], 'On Leave', day)
        self.assertEqual(status[date(2037, 10, 28)], 'Present')

    def test_days_without_a_line_on_leave_are_not_worked(self):
        self.assertEqual(self._row(self.no_lines_leave).last_month_worked, 0)
        # Without a leave, a day without a line still counts as before.
        self.assertEqual(self._row(self.no_lines).last_month_worked, 6)

    def test_the_period_counts_as_before(self):
        # Only last month's window changes: the period's attended days still
        # count the leave days, as they always have.
        self.assertEqual(self._row(self.away).attended_days, 25)
        self.assertEqual(self._row(self.no_lines).attended_days, 25)
