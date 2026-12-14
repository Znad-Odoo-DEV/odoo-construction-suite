# -*- coding: utf-8 -*-
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytz

from odoo import fields
from odoo.addons.hr_attendance.controllers.main import HrAttendance as HrAttendanceController
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'
ROUTE = '/hr_attendance/systray_check_in_out'
SERVER_TZ = pytz.timezone('Etc/GMT-4')


def _geoip(mode, latitude=False, longitude=False, device_tracking_enabled=True):
    # No geocoder call and no network: only the position the test sends.
    return {'mode': mode, 'latitude': latitude, 'longitude': longitude}


@tagged('post_install', '-at_install', 'construction_attendance_mobile')
class TestMobileCheckIn(HttpCase):
    """An employee checks in from the attendance button, chooses the project,
    and the check-in reaches his attendance line."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        company = cls.env.company
        cls.other_company = cls.env['res.company'].create({'name': "Mobile Other Co"})
        cls.user = new_test_user(
            cls.env, 'mobile_checkin_user',
            'base.group_user,project.group_project_user',
            company_id=company.id, company_ids=[(6, 0, company.ids)])
        cls.employee = cls.env['hr.employee'].create({
            'name': "Mobile Worker", 'barcode': 'MOB370001',
            'company_id': company.id, 'user_id': cls.user.id})
        cls.project = cls.env['project.project'].create(
            {'name': "Mobile Site", 'company_id': company.id})
        cls.archived = cls.env['project.project'].create(
            {'name': "Mobile Old Site", 'company_id': company.id, 'active': False})
        cls.foreign = cls.env['project.project'].create(
            {'name': "Mobile Foreign Site", 'company_id': cls.other_company.id})
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.mobile_project_optional', '')

    def setUp(self):
        super().setUp()
        self.authenticate('mobile_checkin_user', 'mobile_checkin_user')
        patcher = patch.object(HrAttendanceController, '_get_geoip_response',
                               staticmethod(_geoip))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _check(self, **params):
        return self.make_jsonrpc_request(ROUTE, params)

    def _line(self):
        self.env.flush_all()
        return self.env['construction.attendance.line'].sudo().search([
            ('employee_id', '=', self.employee.id)])

    def _attendance(self):
        return self.env['hr.attendance'].sudo().search(
            [('employee_id', '=', self.employee.id)])

    def test_check_in_and_out_reach_the_line(self):
        self._check(latitude=25.2, longitude=55.3, construction_project_id=self.project.id)
        attendance = self._attendance()
        self.assertEqual(len(attendance), 1)
        self.assertEqual(attendance.construction_project_id, self.project)
        self.assertEqual(attendance.in_mode, 'systray')
        line = self._line()
        self.assertEqual(len(line), 1)
        self.assertEqual(line.punch_source, 'mobile')
        self.assertEqual(line.project_id, self.project)
        self.assertTrue(line.project_override)
        self.assertFalse(line.manual_override, "a mobile punch is not a manual edit")
        self.assertEqual(line.first_punch, attendance.check_in)
        self.assertIn('25.2', line.mobile_location)
        local_day = pytz.utc.localize(attendance.check_in).astimezone(SERVER_TZ).date()
        self.assertEqual(line.external_id.date, local_day)

        self._check(latitude=25.4, longitude=55.5)
        attendance = self._attendance()
        self.assertTrue(attendance.check_out)
        line = self._line()
        self.assertEqual(line.last_punch, attendance.check_out)
        self.assertEqual(line.project_id, self.project)
        self.assertIn('/ 25.4', line.mobile_location)

    def test_device_times_win_and_transfer_keeps_the_mobile_record(self):
        self._check(latitude=25.2, longitude=55.3, construction_project_id=self.project.id)
        attendance = self._attendance()
        sheet = self._line().external_id.sudo()
        # The mobile record survives a transfer of the day, GPS included.
        sheet.transfer_to_hr_attendance()
        self.assertEqual(self._attendance(), attendance)
        self.assertEqual(attendance.in_latitude, 25.2)

        # Then the machine reports the same day: its times win.
        day = fields.Date.to_string(sheet.date)
        response = MagicMock(status_code=200)
        response.json.return_value = {'message': [
            {'VerifyTime': day + ' 07:00:00', 'BadgeNumber': 'MOB370001',
             'DeviceSerialNumber': 'MOBDEV'},
            {'VerifyTime': day + ' 16:00:00', 'BadgeNumber': 'MOB370001',
             'DeviceSerialNumber': 'MOBDEV'},
        ]}
        self.env['ir.config_parameter'].sudo().set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        self.env['ir.config_parameter'].sudo().set_param('construction_attendance.api_token', 'test-token')
        with patch(REQUESTS_POST, return_value=response):
            sheet.fetch_bioclock_data()
        line = self._line()
        self.assertEqual(line.punch_source, 'device')
        expected = SERVER_TZ.localize(datetime.fromisoformat(day + 'T07:00:00')) \
            .astimezone(pytz.utc).replace(tzinfo=None)
        self.assertEqual(line.first_punch, expected)

        # A later button check-in on the same day leaves the device times alone.
        self._check(latitude=25.4, longitude=55.5)
        self.env.invalidate_all()
        line = self._line()
        self.assertEqual(line.punch_source, 'device')
        self.assertEqual(line.first_punch, expected)

    def test_unreadable_project_is_refused(self):
        with self.assertRaises(JsonRpcException):
            self._check(construction_project_id=self.foreign.id)
        self.assertFalse(self._attendance())
        self.assertFalse(self._line())

    def test_archived_project_is_refused(self):
        with self.assertRaises(JsonRpcException):
            self._check(construction_project_id=self.archived.id)
        self.assertFalse(self._attendance())

    def test_bad_project_value_is_refused(self):
        with self.assertRaises(JsonRpcException):
            self._check(construction_project_id="1 OR 1=1")
        self.assertFalse(self._attendance())

    def test_project_required_unless_optional(self):
        with self.assertRaises(JsonRpcException):
            self._check(latitude=25.2, longitude=55.3)
        self.assertFalse(self._attendance())

        self.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.mobile_project_optional', 'True')
        self._check(latitude=25.2, longitude=55.3)
        attendance = self._attendance()
        self.assertEqual(len(attendance), 1)
        self.assertFalse(attendance.construction_project_id)
        line = self._line()
        self.assertEqual(line.punch_source, 'mobile')
        self.assertFalse(line.project_override, "no project chosen: nothing locked")
