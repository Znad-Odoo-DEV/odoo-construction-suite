# -*- coding: utf-8 -*-
"""Turn the punches into timesheet hours per project.

hr.attendance knows who was on site and for how long; it has no project field
and never will - Odoo separates presence from allocation on purpose. The
project is on construction.attendance.line, put there by the machine the person punched
on. This carries it across: one timesheet line per employee per day per
project, so a site's hours can be read the day they happen instead of at the
end of the month.

THE LINES CARRY HOURS, NOT MONEY. amount is forced to zero on purpose.

A timesheet IS an account.analytic.line, and so is the analytic side of the
payroll journal entry. Project profitability counts every analytic line on the
account - hr_timesheet does not exclude timesheets from that domain - so
letting both carry the salary would charge every site twice. The money stays
where it is auditable, on the payroll entry through the contract's analytic
account; these lines add the daily detail that entry cannot express. Cost per
project on any day is hours x hr.employee.hourly_cost, from two numbers that
are each recorded once.

Run it from the scheduled action "Construction Attendance: Generate Project Timesheets",
or directly:

    env['construction.attendance'].construction_generate_timesheets()
    env['construction.attendance'].construction_generate_timesheets('2025-01-01', '2025-01-31')

Safe to run again over the same days: every line it wrote is tagged, and the
tagged lines in the period are cleared before it writes new ones.
"""
import logging
from datetime import timedelta

import pytz

from odoo import api, fields, models

from .construction_attendance import site_tz

_logger = logging.getLogger(__name__)

# Marks the lines this generator owns. Without a field of our own on
# account.analytic.line, the name is what tells our lines apart from anything
# typed in by hand - so a re-run replaces its own work and touches nothing else.
TIMESHEET_TAG = '[BIO]'

# Without an explicit start, only this many days back are (re)generated.
DEFAULT_DAYS_BACK = 31

ANALYTIC_PLAN = 'Project'

# Lines written per transaction. Small enough that a failure costs little and
# progress is visible in the log, large enough that a three-month backfill of
# twenty-odd thousand lines finishes.
BATCH_SIZE = 500


class ConstructionAttendance(models.Model):
    _inherit = 'construction.attendance'

    # ------------------------------------------------------------------
    # Project resolution
    # ------------------------------------------------------------------
    @api.model
    def _construction_timesheet_project(self, project, cache):
        """The project a punch is booked against, ready to take timesheets.

        The attendance line carries project.project itself now, so there is
        nothing left to resolve - only the analytic account to make sure of,
        which is what Odoo refuses a timesheet without.
        """
        if not project:
            return None
        if project.id in cache:
            return cache[project.id]

        name = (project.name or '').strip()
        project = project.sudo()
        if not project.account_id:
            # Odoo refuses a timesheet whose project has no active analytic
            # account. Created without a company so that every company
            # can book hours against the same site.
            plan = self.env['account.analytic.plan'].sudo().search(
                [('name', '=', ANALYTIC_PLAN), ('parent_id', '=', False)], limit=1)
            if plan:
                project.account_id = self.env['account.analytic.account'].sudo().create({
                    'name': name,
                    'plan_id': plan.id,
                    'company_id': False,
                }).id
                _logger.info("timesheet: created analytic account for %s", name)

        cache[project.id] = project
        return project

    @api.model
    def _attendance_local_day(self, attendance):
        """The site-local day a punch belongs to.

        Not hr.attendance.date: that field only exists from 19.0, and it is
        computed in the employee's own timezone. _day_window_utc, which decides
        which punches are read at all, works in the site timezone - so the key
        that pairs a punch with an construction.attendance.line has to be worked out the
        same way, or the two disagree at the edges of the day.
        """
        return pytz.utc.localize(attendance.check_in).astimezone(site_tz(self.env)).date()

    # ------------------------------------------------------------------
    # Generation
    # ------------------------------------------------------------------
    @api.model
    def construction_generate_timesheets(self, date_from=None, date_to=None):
        """Write one regular and one overtime line per employee, day and project.

        Hours come from hr.attendance, which is where Odoo works them out from
        the employee's schedule. worked_hours already includes the overtime, so
        the two lines are expected_hours and overtime_hours - adding
        worked_hours to overtime_hours would count the overtime twice.
        """
        Line = self.env['construction.attendance.line'].sudo()
        Analytic = self.env['account.analytic.line'].sudo()
        HrAttendance = self.env['hr.attendance'].sudo()

        date_from = date_from or (fields.Date.today() - timedelta(days=DEFAULT_DAYS_BACK))
        if not date_to:
            last = Line.search([], order='date desc', limit=1)
            if not last or not last.date:
                _logger.info("timesheet: no attendance lines at all, nothing to do")
                return True
            date_to = last.date
        date_from = fields.Date.to_date(date_from)
        date_to = fields.Date.to_date(date_to)

        _logger.info("timesheet: generating for %s .. %s", date_from, date_to)

        # Clear our own previous output for the period first, so a re-run after
        # a correction replaces rather than piles up.
        stale = Analytic.search([
            ('date', '>=', date_from), ('date', '<=', date_to),
            ('name', '=like', TIMESHEET_TAG + '%'),
        ])
        removed = len(stale)
        if stale:
            stale.unlink()

        lines = Line.search([
            ('date', '>=', date_from), ('date', '<=', date_to),
            ('project_id', '!=', False),
            ('first_punch', '!=', False),
        ], order='date, id')

        lookup = self._hr_employee_lookup()
        project_cache = {}
        report = {'written': 0, 'no_employee': 0, 'no_project': 0,
                  'no_attendance': 0, 'no_hours': 0, 'failed': 0}

        # One query for the whole period instead of one per punch line. Three
        # months is around thirteen thousand lines; searching hr.attendance for
        # each of them, and creating each timesheet in its own savepoint, is
        # what made the first full run get killed before it finished.
        window_start, _ = self._day_window_utc(date_from)
        _, window_end = self._day_window_utc(date_to)
        attendance_by_key = {}
        for att in HrAttendance.search([
            ('check_in', '>=', window_start), ('check_in', '<', window_end),
        ]):
            attendance_by_key.setdefault(
                (att.employee_id.id, self._attendance_local_day(att)), att)

        to_create = []
        for line in lines:
            employee = self._match_hr_employee(line, lookup)
            if not employee:
                report['no_employee'] += 1
                continue

            project = self._construction_timesheet_project(line.project_id, project_cache)
            if not project:
                report['no_project'] += 1
                continue

            attendance = attendance_by_key.get((employee.id, line.date))
            if not attendance:
                report['no_attendance'] += 1
                continue

            overtime = attendance.overtime_hours or 0.0
            regular = (attendance.worked_hours or 0.0) - overtime
            if regular <= 0 and overtime <= 0:
                report['no_hours'] += 1
                continue

            # The analytic account decides which company may carry the line;
            # with no money on it, following the account keeps Odoo's
            # same-company rule satisfied for every payroll.
            company = project.account_id.company_id or employee.company_id

            for hours, label in ((regular, project.name),
                                 (overtime, f"{project.name} - Overtime")):
                if hours <= 0:
                    continue
                to_create.append({
                    'name': f"{TIMESHEET_TAG} {label}",
                    'employee_id': employee.id,
                    'project_id': project.id,
                    'date': line.date,
                    'unit_amount': hours,
                    'company_id': company.id,
                })

        _logger.info("timesheet: %s line(s) to write", len(to_create))

        for start in range(0, len(to_create), BATCH_SIZE):
            batch = to_create[start:start + BATCH_SIZE]
            try:
                with self.env.cr.savepoint():
                    entries = Analytic.create(batch)
                    # Second write, amount on its own. Odoo recomputes the
                    # amount only when unit_amount, employee_id or account_id
                    # is among the written values, so writing it alone is what
                    # makes the zero stick.
                    entries.write({'amount': 0.0})
                report['written'] += len(batch)
            except Exception as e:
                # One bad line should not cost the batch, so fall back to
                # writing this batch a line at a time to isolate it.
                _logger.warning("timesheet batch failed, retrying one by one: %s", e)
                for vals in batch:
                    try:
                        with self.env.cr.savepoint():
                            entry = Analytic.create(vals)
                            entry.write({'amount': 0.0})
                        report['written'] += 1
                    except Exception as inner:
                        report['failed'] += 1
                        _logger.warning("timesheet failed for %s on %s: %s",
                                        vals['employee_id'], vals['date'], inner)
            self.env.cr.commit()
            _logger.info("timesheet: %s/%s written", report['written'], len(to_create))

        _logger.info(
            "timesheet: %s line(s) removed, %s written | skipped: "
            "%s no employee, %s no project, %s no hr.attendance, %s no hours, %s failed",
            removed, report['written'], report['no_employee'], report['no_project'],
            report['no_attendance'], report['no_hours'], report['failed'],
        )
        return True
