# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

import pytz

from odoo import api, fields, models

from .construction_attendance import site_tz, SYNC_CONTEXT


class HrAttendance(models.Model):
    _inherit = 'hr.attendance'

    construction_project_id = fields.Many2one(
        'project.project', string="Project", index=True,
        help="The project the employee chose when checking in from the Odoo "
             "attendance button.")

    # ------------------------------------------------------------
    # A check-in from the attendance button reaches the attendance lines
    # ------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._construction_mobile_to_lines()
        return records

    def write(self, vals):
        res = super().write(vals)
        if {'check_in', 'check_out', 'construction_project_id'} & vals.keys():
            self._construction_mobile_to_lines()
        return res

    def _construction_mobile_to_lines(self):
        """Upsert the attendance line of each employee/day these records are on.

        Only a check-in made from the attendance button counts (in_mode
        'systray'). The records the transfer makes from a line are marked and
        skipped, or a device line would come back as a mobile one.
        """
        if self.env.context.get('construction_from_transfer'):
            return
        days = {(rec.employee_id.id,
                 pytz.utc.localize(rec.check_in).astimezone(site_tz(self.env)).date())
                for rec in self if rec.in_mode == 'systray' and rec.check_in}
        for employee_id, day in days:
            self._construction_mobile_line_for(employee_id, day)

    @api.model
    def _construction_mobile_line_for(self, employee_id, day):
        """Bring one employee's mobile check-ins of a local day into the line.

        The line is rebuilt from every button check-in of the day, so a second
        check-in or a check-out extends the same line.
        """
        # Superuser on purpose: the employee only needs the right to check in,
        # not to write the sheets that payroll reads.
        Sheet = self.env['construction.attendance'].sudo().with_context(**SYNC_CONTEXT)
        sheet = Sheet._construction_sheet_for(day)
        start_local = site_tz(self.env).localize(datetime.combine(day, datetime.min.time()))
        start = start_local.astimezone(pytz.utc).replace(tzinfo=None)
        end = (start_local + timedelta(days=1)).astimezone(pytz.utc).replace(tzinfo=None)
        records = self.env['hr.attendance'].sudo().search([
            ('employee_id', '=', employee_id), ('in_mode', '=', 'systray'),
            ('check_in', '>=', start), ('check_in', '<', end),
        ], order='check_in')
        if not records:
            return

        line = sheet.line_ids.filtered(lambda l: l.employee_id.id == employee_id)[:1]
        # A device punch is the machine's own record and always wins for the
        # times: leave such a line as the sync made it.
        if line and line.punch_source == 'device' and (
                line.punch_machine_id or line.device_first_punch):
            return

        first, last = records[0], records[-1]
        projects = records.filtered('construction_project_id')
        location = "%s, %s" % (first.in_latitude, first.in_longitude)
        if last.check_out and (last.out_latitude or last.out_longitude):
            location += " / %s, %s" % (last.out_latitude, last.out_longitude)
        vals = {
            'first_punch': fields.Datetime.to_string(first.check_in),
            # Still open: the line shows the check-in, like a missing check-out.
            'last_punch': fields.Datetime.to_string(
                max(r.check_out or r.check_in for r in records)),
            'punch_source': 'mobile',
            'mobile_location': location,
        }
        if projects:
            # project_override: the machine map never wipes the chosen project.
            vals.update(project_id=projects[-1].construction_project_id.id, project_override=True)

        Line = self.env['construction.attendance.line'].sudo().with_context(**SYNC_CONTEXT)
        if line:
            # Only what changed: every write recomputes the line's worked time.
            changed = sheet._construction_changed_line_vals(line, vals)
            if changed:
                line.write(changed)
        else:
            employee = self.env['hr.employee'].sudo().browse(employee_id)
            line = Line.create(dict(vals, external_id=sheet.id, employee_id=employee_id,
                                    attendance_id=employee.barcode or ''))
        # Flag a position far from the site of the project (never a refusal).
        if projects:
            line._construction_apply_site_check(records, projects[-1].construction_project_id)
