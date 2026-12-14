# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_site_latitude = fields.Float(
        string="Site Latitude", digits=(10, 7),
        help="Copy the coordinates from Google Maps (right-click the site). "
             "Leave empty for no check.")
    construction_site_longitude = fields.Float(
        string="Site Longitude", digits=(10, 7),
        help="Copy the coordinates from Google Maps (right-click the site). "
             "Leave empty for no check.")
    construction_site_radius = fields.Integer(
        string="Site Radius (m)", default=300,
        help="A mobile check-in or check-out farther than this from the site "
             "is flagged for the time keeper. It is never refused.")
    construction_resource_calendar_id = fields.Many2one(
        'resource.calendar', string="Site Working Hours", check_company=True,
        help="The working hours of this site when they differ from the "
             "employees' own working schedule (a building that opens at 08:00, "
             "for example). Late arrival and early leave on the site's lines "
             "are measured against them. Leave empty to use each employee's "
             "schedule.")

    def write(self, vals):
        result = super().write(vals)
        if 'construction_resource_calendar_id' in vals:
            # The lines do not follow the project by themselves: recompute the
            # months payroll still reads.
            self.env['construction.attendance.line']._construction_recompute_late_early(
                [('project_id', 'in', self.ids)])
        return result
