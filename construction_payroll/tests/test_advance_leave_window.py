# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged

ANNUAL = 'Annual Leave'
SICK = 'Sick Time Off'

# November 2026: the sheet runs 1..25 and the advance pays 26..30.
FIRST, LAST = date(2026, 11, 26), date(2026, 11, 30)


@tagged('post_install', '-at_install', 'construction_attendance_sheet')
class TestAdvanceLeaveWindow(TransactionCase):
    """An approved leave other than sick leave on any of the days the advance
    pays withholds the whole advance. Sick leave does not, and the day the
    sheet happens to be generated plays no part."""

    def _withholds(self, *spans, first=FIRST, last=LAST):
        return self.env['construction.attendance.sheet']._withholds_advance(spans, first, last)

    def test_leave_starting_inside_the_advance_days_withholds_it(self):
        # The case that raised it: annual leave 27/11 -> 31/12 on a sheet of
        # 1..25. Worked or not, the 26th is not advanced either.
        self.assertTrue(self._withholds((date(2026, 11, 27), date(2026, 12, 31), ANNUAL)))

    def test_leave_ending_on_the_first_advance_day_withholds_it(self):
        self.assertTrue(self._withholds((date(2026, 11, 20), FIRST, ANNUAL)))

    def test_leave_starting_on_the_last_advance_day_withholds_it(self):
        self.assertTrue(self._withholds((LAST, date(2026, 12, 15), ANNUAL)))

    def test_leave_over_before_the_advance_days_does_not(self):
        self.assertFalse(self._withholds((date(2026, 11, 10), date(2026, 11, 25), ANNUAL)))

    def test_leave_after_the_advance_days_does_not(self):
        self.assertFalse(self._withholds((date(2026, 12, 1), date(2026, 12, 20), ANNUAL)))

    def test_sick_leave_does_not(self):
        for name in ('Sick Time Off', 'Sick Leave 50%', 'Sick Leave 0%'):
            self.assertFalse(
                self._withholds((date(2026, 11, 27), date(2026, 11, 28), name)), name)

    def test_any_other_leave_among_sick_ones_does(self):
        self.assertTrue(self._withholds(
            (date(2026, 11, 26), date(2026, 11, 27), SICK),
            (date(2026, 11, 29), date(2026, 11, 29), 'Unpaid')))

    def test_no_advance_days_nothing_to_withhold(self):
        # A period running to the end of its month leaves no advance day.
        self.assertFalse(self._withholds(
            (date(2026, 11, 1), date(2026, 12, 31), ANNUAL),
            first=date(2026, 12, 1), last=date(2026, 11, 30)))

    def test_advance_window(self):
        Sheet = self.env['construction.attendance.sheet']
        sheet = Sheet.new({'start_date': date(2026, 11, 1), 'last_date': date(2026, 11, 25)})
        self.assertEqual(sheet._advance_window(), (FIRST, LAST))
        sheet = Sheet.new({'start_date': date(2026, 5, 1), 'last_date': date(2026, 5, 20)})
        self.assertEqual(sheet._advance_window(), (date(2026, 5, 21), date(2026, 5, 31)))
        sheet = Sheet.new({'start_date': date(2026, 2, 1), 'last_date': date(2026, 2, 28)})
        first, last = sheet._advance_window()
        self.assertGreater(first, last)


@tagged('post_install', '-at_install', 'construction_attendance_sheet')
class TestAdvanceEligibleFromTimeOff(TransactionCase):
    """The same rule read from real approved Time Off, through
    hr.employee._construction_advance_eligible and the sheet's _employee_profile."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'hr.leave' not in cls.env:
            return
        Type = cls.env['hr.work.entry.type']
        # Odoo 20 merged the leave type into the work entry type, which needs
        # a payroll code and counts as an absence for time off.
        common = {'requires_allocation': False, 'request_unit': 'day',
                  'leave_validation_type': 'no_validation',
                  'count_as': 'absence'}
        cls.annual = Type.create(dict(common, name=ANNUAL, code='TESTANN'))
        cls.sick = Type.create(dict(common, name=SICK, code='TESTSICK'))
        Employee = cls.env['hr.employee']
        cls.traveller = Employee.create({'name': 'Advance Test Traveller'})
        cls.sick_one = Employee.create({'name': 'Advance Test Sick'})
        cls.back_before = Employee.create({'name': 'Advance Test Back Before'})
        cls.at_work = Employee.create({'name': 'Advance Test At Work'})
        cls._leave(cls.traveller, cls.annual, date(2026, 11, 27), date(2026, 12, 31))
        cls._leave(cls.sick_one, cls.sick, date(2026, 11, 26), date(2026, 11, 30))
        cls._leave(cls.back_before, cls.annual, date(2026, 11, 2), date(2026, 11, 25))

    @classmethod
    def _leave(cls, employee, leave_type, start, end):
        leave = cls.env['hr.leave'].create({
            'employee_id': employee.id,
            'work_entry_type_id': leave_type.id,
            'request_date_from': start,
            'request_date_to': end,
        })
        assert leave.state == 'validate', leave.state
        return leave

    def setUp(self):
        super().setUp()
        if 'hr.leave' not in self.env:
            self.skipTest("Time Off is not installed")

    def test_eligibility_over_the_advance_days(self):
        employees = self.traveller | self.sick_one | self.back_before | self.at_work
        eligible = employees._construction_advance_eligible(FIRST, LAST)
        self.assertFalse(eligible[self.traveller.id])
        self.assertTrue(eligible[self.sick_one.id])
        self.assertTrue(eligible[self.back_before.id])
        self.assertTrue(eligible[self.at_work.id])

    def test_profile_of_a_sheet_reads_its_own_advance_days(self):
        Sheet = self.env['construction.attendance.sheet']
        november = Sheet.new({'start_date': date(2026, 11, 1), 'last_date': date(2026, 11, 25)})
        self.assertFalse(november._employee_profile(self.traveller)['has_advance'])
        self.assertTrue(november._employee_profile(self.at_work)['has_advance'])
        # December's sheet: the traveller is away 26..31 too, the one back
        # since the 26th of November is not.
        december = Sheet.new({'start_date': date(2026, 12, 1), 'last_date': date(2026, 12, 25)})
        self.assertFalse(december._employee_profile(self.traveller)['has_advance'])
        self.assertTrue(december._employee_profile(self.back_before)['has_advance'])

    def test_leave_today_off_the_advance_days_does_not_withhold(self):
        # Until 1.115.0 a leave covering the day of generation withheld the
        # advance whatever days it paid.
        today = fields.Date.context_today(self.env['hr.employee'])
        self._leave(self.at_work, self.annual, today - timedelta(days=2), today + timedelta(days=2))
        first, last = today + timedelta(days=40), today + timedelta(days=44)
        self.assertTrue(self.at_work._construction_advance_eligible(first, last)[self.at_work.id])
        self.assertFalse(self.at_work._construction_advance_eligible()[self.at_work.id])

    def test_archived_or_leaving_is_still_withheld(self):
        self.at_work.departure_date = date(2026, 12, 15)
        self.assertFalse(self.at_work._construction_advance_eligible(FIRST, LAST)[self.at_work.id])

    def test_payslip_note_names_the_leave(self):
        sheet = self.env['construction.attendance.sheet'].new(
            {'start_date': date(2026, 11, 1), 'last_date': date(2026, 11, 25)})
        Summary = self.env['construction.attendance.summary']
        self.assertEqual(
            sheet._advance_withheld_reason(Summary.new({'employee_id': self.traveller.id})),
            "No advance paid for 26/11/2026 to 30/11/2026: "
            "approved Annual Leave 27/11/2026 to 31/12/2026.")
        # Sick leave is not a reason, and says nothing it does not know.
        self.assertEqual(
            sheet._advance_withheld_reason(Summary.new({'employee_id': self.sick_one.id})),
            "No advance paid.")
