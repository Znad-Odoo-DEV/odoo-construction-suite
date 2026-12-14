# -*- coding: utf-8 -*-
from datetime import date, datetime
from unittest.mock import MagicMock, patch

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

# A day of 2037, whose calendar is 2026's: a database with real data has its own
# sheet on the days of 2026, and a date has one sheet only.
DAY = date(2037, 10, 5)
REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'


@tagged('post_install', '-at_install', 'construction_attendance_buttons')
class TestTimeKeeperButtons(TransactionCase):
    """A time keeper presses Sync BioCloud Data and Transfer to Attendance
    on a day that also holds lines the record rules hide from them; somebody
    outside the four groups is refused."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        ICP = cls.env['ir.config_parameter'].sudo()
        ICP.set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        ICP.set_param('construction_attendance.api_token', 'test-token')

        company = cls.env.company
        other = cls.env['res.company'].create({'name': "TK Buttons Other Co"})
        cls.own = cls.env['hr.employee'].create({
            'name': "TK Own Worker", 'barcode': 'TKB370001', 'company_id': company.id})
        cls.hidden = cls.env['hr.employee'].create({
            'name': "TK Hidden Worker", 'barcode': 'TKB370002', 'company_id': other.id})
        cls.time_keeper = new_test_user(
            cls.env, 'tk_buttons_keeper',
            'base.group_user,construction_attendance.group_construction_time_keeper',
            company_id=company.id, company_ids=[(6, 0, company.ids)])
        cls.outsider = new_test_user(
            cls.env, 'tk_buttons_outsider', 'base.group_user',
            company_id=company.id, company_ids=[(6, 0, company.ids)])
        # Only the hidden worker has a line yet: the sync has to create the
        # own worker's and must not create the hidden worker's a second time.
        cls.day = cls.env['construction.attendance'].create({
            'name': "TK buttons day", 'date': DAY, 'type': 'Regular Day',
            'line_ids': [(0, 0, {'employee_id': cls.hidden.id,
                                 'attendance_id': cls.hidden.barcode})],
        })
        cls.env.flush_all()

    def _punches(self):
        response = MagicMock(status_code=200)
        response.json.return_value = {'message': [
            {'VerifyTime': '2037-10-05 07:00:00', 'BadgeNumber': 'TKB370001',
             'DeviceSerialNumber': 'TKDEV'},
            {'VerifyTime': '2037-10-05 16:00:00', 'BadgeNumber': 'TKB370001',
             'DeviceSerialNumber': 'TKDEV'},
            {'VerifyTime': '2037-10-05 07:30:00', 'BadgeNumber': 'TKB370002',
             'DeviceSerialNumber': 'TKDEV'},
            {'VerifyTime': '2037-10-05 15:30:00', 'BadgeNumber': 'TKB370002',
             'DeviceSerialNumber': 'TKDEV'},
        ]}
        return response

    def _lines(self, employee):
        return self.day.sudo().line_ids.filtered(lambda l: l.employee_id == employee)

    def test_time_keeper_syncs_and_transfers(self):
        # The hidden line really is hidden from the time keeper. This read
        # also leaves the day's line list in the cache under their rules:
        # the sync must read the whole day again, not reuse that list.
        self.assertFalse(self.day.with_user(self.time_keeper).line_ids
                         .filtered(lambda l: l.employee_id == self.hidden))

        with patch(REQUESTS_POST, return_value=self._punches()):
            self.assertTrue(self.day.with_user(self.time_keeper).fetch_bioclock_data())

        own, hidden = self._lines(self.own), self._lines(self.hidden)
        self.assertEqual(len(own), 1, "the own worker's line is created")
        self.assertEqual(len(hidden), 1, "the hidden worker's line is not duplicated")
        self.assertTrue(own.first_punch and own.last_punch)
        self.assertTrue(hidden.first_punch and hidden.last_punch)

        self.day.with_user(self.time_keeper).transfer_to_hr_attendance()
        mirrored = self.env['hr.attendance'].sudo().search([
            ('employee_id', 'in', (self.own | self.hidden).ids)])
        self.assertEqual(mirrored.employee_id, self.own | self.hidden,
                         "the whole day reaches hr.attendance, hidden lines included")

    def test_outsider_is_refused(self):
        day = self.day.with_user(self.outsider)
        with patch(REQUESTS_POST, return_value=self._punches()) as post:
            with self.assertRaises(AccessError):
                day.fetch_bioclock_data()
            post.assert_not_called()
        with self.assertRaises(AccessError):
            day.transfer_to_hr_attendance()

    def test_transfer_error_is_kept_on_the_line(self):
        """A line Attendance refuses (another attendance of the employee at the
        same time, here one entered by hand from the evening before) says why on
        the line, and the transfer that goes through clears it."""
        with patch(REQUESTS_POST, return_value=self._punches()):
            self.day.fetch_bioclock_data()
        own = self._lines(self.own)
        # The line is 07:00-16:00 local (03:00-12:00 UTC); this one runs from
        # 22:00 the day before to 09:00.
        blocker = self.env['hr.attendance'].create({
            'employee_id': self.own.id,
            'check_in': datetime(2037, 10, 4, 18, 0),
            'check_out': datetime(2037, 10, 5, 5, 0),
        })
        self.day.transfer_to_hr_attendance()
        self.assertIn('#%s' % blocker.id, own.hr_sync_error or '')
        self.assertIn('04/10/2037 22:00', own.hr_sync_error)
        self.assertEqual(self.day.line_ids.filtered_domain(
            [('hr_sync_error', '!=', False)]), own, "only the refused line says so")

        blocker.unlink()
        self.day.transfer_to_hr_attendance()
        self.assertFalse(own.hr_sync_error)
        self.assertTrue(self.env['hr.attendance'].search([('employee_id', '=', self.own.id)]))
