# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo.tests import TransactionCase, new_test_user, tagged

# Days of 2037: a database with real data has its own sheets on the days of 2026,
# and a date has one sheet only.
START = date(2037, 10, 5)


@tagged('post_install', '-at_install', 'construction_attendance_follow_up')
class TestDailyFollowUp(TransactionCase):
    """The morning follow-up: the day before's missing check-outs, and the
    absences in a row that reach the alert count (and seven), told once to
    the HR administrators and the company's time keepers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.ICP = cls.env['ir.config_parameter'].sudo()
        cls.ICP.set_param('construction_attendance.alert_disabled', False)
        cls.ICP.set_param('construction_attendance.absence_alert_days', 3)
        # Only the notifications of these tests count, not real ones.
        cls.message_floor = cls.env['mail.message'].sudo().search(
            [], order='id desc', limit=1).id or 0

        company = cls.env.company
        own = {'company_id': company.id, 'company_ids': [(6, 0, company.ids)]}
        cls.hr_admin = new_test_user(
            cls.env, 'follow_up_hr_admin',
            'base.group_user,construction_attendance.group_construction_hr_admin', **own)
        cls.keeper = new_test_user(
            cls.env, 'follow_up_keeper',
            'base.group_user,construction_attendance.group_construction_time_keeper', **own)
        cls.worker = cls.env['hr.employee'].create({
            'name': "Follow-up Worker", 'barcode': 'FUP370001', 'company_id': company.id})
        cls.mate = cls.env['hr.employee'].create({
            'name': "Follow-up Mate", 'barcode': 'FUP370002', 'company_id': company.id})

        # The first working days of the company from START, with every
        # calendar day up to the last one (its Fridays and holidays too).
        Machine = cls.env['construction.attendance.machine']
        cls.working, cls.days, day = [], [], START
        while len(cls.working) < 8:
            cls.days.append(day)
            if Machine._construction_is_working_day(company, day):
                cls.working.append(day)
            day += timedelta(days=1)
        cls.sheets = {}
        for day in cls.days:
            cls.sheets[day] = cls.env['construction.attendance'].create({
                'name': "Follow-up %s" % day, 'date': day,
                'type': 'Off Day' if day.weekday() == 4 else 'Regular Day',
                'line_ids': [(0, 0, {'employee_id': emp.id, 'attendance_id': emp.barcode})
                             for emp in (cls.worker, cls.mate)],
            })

    def _line(self, employee, day):
        return self.sheets[day].line_ids.filtered(lambda l: l.employee_id == employee)

    def _punch(self, employee, day, hours=(3, 12)):
        # Times in UTC: 07:00 and 16:00 on site by default.
        self._line(employee, day).write({
            'first_punch': datetime.combine(day, datetime.min.time()) + timedelta(hours=hours[0]),
            'last_punch': datetime.combine(day, datetime.min.time()) + timedelta(hours=hours[1]),
        })

    def _notes(self, subject_start):
        return self.env['mail.message'].sudo().search([
            ('message_type', '=', 'user_notification'),
            ('id', '>', self.message_floor),
            ('subject', '=like', subject_start + '%'),
        ])

    def test_absence_in_a_row_told_at_three_then_at_seven(self):
        # The mate punches every day; the worker never does.
        for day in self.working:
            self._punch(self.mate, day)
        Sheet = self.env['construction.attendance']

        Sheet._construction_absence_streak_alert(self.working[1])
        self.assertFalse(self._notes("Absent days in a row"), "two days are not yet an alert")

        Sheet._construction_absence_streak_alert(self.working[2])
        notes = self._notes("Absent days in a row")
        self.assertEqual(len(notes), 1, "told at the third working day")
        self.assertIn("Follow-up Worker", notes.body)
        self.assertNotIn("Follow-up Mate", notes.body)
        self.assertIn(self.hr_admin.partner_id, notes.partner_ids)
        self.assertIn(self.keeper.partner_id, notes.partner_ids)

        for index in (3, 4, 5):
            Sheet._construction_absence_streak_alert(self.working[index])
        self.assertEqual(len(self._notes("Absent days in a row")), 1, "days 4 to 6 say nothing")

        Sheet._construction_absence_streak_alert(self.working[6])
        notes = self._notes("Absent days in a row")
        self.assertEqual(len(notes), 2, "told again at seven")
        self.assertIn("Labour Law", notes.sorted('id')[-1].body)

    def test_a_punch_or_a_leave_day_breaks_the_row(self):
        self._punch(self.worker, self.working[1])
        self.env['construction.attendance']._construction_absence_streak_alert(self.working[3])
        self.assertFalse(self._notes("Absent days in a row"),
                         "absent on the 3rd and 4th working days only: two in a row")

    def test_missing_check_out_listed_for_the_day(self):
        day = self.working[0]
        self._punch(self.worker, day, hours=(3, 3))       # one punch only
        self._punch(self.mate, day)                       # a full day
        self.env['construction.attendance']._construction_missing_checkout_digest(day)
        notes = self._notes("Missing check-out on")
        self.assertEqual(len(notes), 1)
        self.assertIn("Follow-up Worker", notes.body)
        self.assertNotIn("Follow-up Mate", notes.body)
        self.assertEqual((notes.model, notes.res_id), ('construction.attendance', self.sheets[day].id))
        self.assertIn(self.keeper.partner_id, notes.partner_ids)

    def test_alerts_switch_turns_the_follow_up_off(self):
        self.ICP.set_param('construction_attendance.alert_disabled', True)
        self.env['construction.attendance']._construction_daily_follow_up()
        self.assertFalse(self._notes("Absent days in a row") | self._notes("Missing check-out on"))
