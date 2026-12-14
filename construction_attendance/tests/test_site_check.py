# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo import fields

from odoo.addons.hr_attendance.controllers.main import HrAttendance as HrAttendanceController
from odoo.tests import HttpCase, new_test_user, tagged

ROUTE = '/hr_attendance/systray_check_in_out'
# One degree of latitude is about 111 km: 0.001 is about 111 m, 0.01 about 1.1 km.
SITE = (10.0000000, 20.0000000)


def _geoip(mode, latitude=False, longitude=False, device_tracking_enabled=True):
    # No geocoder call and no network: only the position the test sends.
    return {'mode': mode, 'latitude': latitude, 'longitude': longitude}


@tagged('post_install', '-at_install', 'construction_attendance_site')
class TestSiteCheck(HttpCase):
    """A mobile check-in far from the project's site zone is flagged, never refused."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        company = cls.env.company
        cls.user = new_test_user(
            cls.env, 'site_check_user',
            'base.group_user,project.group_project_user',
            company_id=company.id, company_ids=[(6, 0, company.ids)])
        cls.employee = cls.env['hr.employee'].create({
            'name': "Site Worker", 'barcode': 'SITE520001',
            'company_id': company.id, 'user_id': cls.user.id})
        cls.project = cls.env['project.project'].create({
            'name': "Site Zone Project", 'company_id': company.id,
            'construction_site_latitude': SITE[0], 'construction_site_longitude': SITE[1],
            'construction_site_radius': 300})
        cls.bare_project = cls.env['project.project'].create(
            {'name': "No Zone Project", 'company_id': company.id})

    def setUp(self):
        super().setUp()
        self.authenticate('site_check_user', 'site_check_user')
        patcher = patch.object(HrAttendanceController, '_get_geoip_response',
                               staticmethod(_geoip))
        patcher.start()
        self.addCleanup(patcher.stop)

    def _check(self, **params):
        return self.make_jsonrpc_request(ROUTE, params)

    def _line(self):
        self.env.flush_all()
        line = self.env['construction.attendance.line'].sudo().search([
            ('employee_id', '=', self.employee.id)])
        line.invalidate_recordset()
        return line

    def test_inside_the_zone(self):
        self._check(latitude=SITE[0] + 0.001, longitude=SITE[1], construction_project_id=self.project.id)
        line = self._line()
        self.assertEqual(line.site_check, 'inside')
        self.assertTrue(0 < line.site_distance <= 300)

    def test_outside_the_zone_is_flagged_not_refused(self):
        result = self._check(latitude=SITE[0] + 0.01, longitude=SITE[1],
                             construction_project_id=self.project.id)
        self.assertEqual(self.employee.sudo().attendance_state, 'checked_in', result)
        attendance = self.env['hr.attendance'].sudo().search(
            [('employee_id', '=', self.employee.id)])
        self.assertEqual(len(attendance), 1, "the check-in is never refused")
        line = self._line()
        self.assertEqual(line.site_check, 'outside')
        self.assertTrue(1000 < line.site_distance < 1300, line.site_distance)

    def test_check_out_far_away_makes_the_line_outside(self):
        self._check(latitude=SITE[0], longitude=SITE[1], construction_project_id=self.project.id)
        self.assertEqual(self._line().site_check, 'inside')
        self._check(latitude=SITE[0] + 0.01, longitude=SITE[1])
        line = self._line()
        self.assertEqual(line.site_check, 'outside', "the worst of check-in and check-out wins")
        self.assertTrue(line.site_distance > 1000)

    def test_no_gps(self):
        self._check(construction_project_id=self.project.id)
        attendance = self.env['hr.attendance'].sudo().search(
            [('employee_id', '=', self.employee.id)])
        self.assertEqual(len(attendance), 1, "no GPS never refuses the check-in")
        self.assertEqual(self._line().site_check, 'no_location')

    def test_project_without_coordinates(self):
        self._check(latitude=SITE[0] + 0.01, longitude=SITE[1],
                    construction_project_id=self.bare_project.id)
        line = self._line()
        self.assertEqual(line.site_check, 'no_site')
        self.assertEqual(line.site_distance, 0)

    def test_device_line_keeps_the_check_empty(self):
        sheet = self.env['construction.attendance'].sudo()._construction_sheet_for(fields.Date.today())
        line = self.env['construction.attendance.line'].sudo().create({
            'external_id': sheet.id, 'employee_id': self.employee.id,
            'attendance_id': 'SITE520001', 'punch_source': 'device'})
        self.assertFalse(line.site_check)
