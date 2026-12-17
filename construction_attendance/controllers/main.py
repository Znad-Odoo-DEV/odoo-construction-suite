# -*- coding: utf-8 -*-
from odoo import http
from odoo.exceptions import AccessError, UserError
from odoo.http import request

from odoo.addons.hr_attendance.controllers.main import HrAttendance


class ConstructionHrAttendance(HrAttendance):

    @http.route('/hr_attendance/systray_check_in_out', type="jsonrpc", auth="user")
    def systray_attendance(self, latitude=False, longitude=False, check_in_image=None,
                           construction_project_id=False):
        """The attendance button, with the project the employee works on.

        The project is checked as the user: one he cannot read, or an archived
        one, is refused, so the button cannot name a project of another company.
        """
        env = request.env
        # The employee Odoo checks in: the user's in the active company.
        employee = env.user.with_company(self._get_active_company(request)).employee_id
        project = env['project.project']
        if construction_project_id:
            if type(construction_project_id) is not int:
                raise UserError(env._("The project is not valid."))
            # active_test is on: an archived project is not found.
            project = env['project.project'].search([('id', '=', construction_project_id)])
            if not project:
                raise UserError(env._("The project is not valid."))
            try:
                project.check_access('read')
            except AccessError:
                raise UserError(env._("You cannot check in on this project."))
        if (not project and employee.attendance_state != 'checked_in'
                and not env['ir.config_parameter'].sudo().get_bool(
                    'construction_attendance.mobile_project_optional')):
            raise UserError(env._("Choose the project you are working on to check in."))

        was_in = employee.attendance_state == 'checked_in'
        result = super().systray_attendance(
            latitude=latitude, longitude=longitude, check_in_image=check_in_image)
        if not was_in and project:
            employee.invalidate_recordset(['last_attendance_id', 'attendance_state'])
            attendance = employee.sudo().last_attendance_id
            if attendance and not attendance.check_out:
                attendance.write({'construction_project_id': project.id})
        return result
