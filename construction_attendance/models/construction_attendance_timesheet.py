# -*- coding: utf-8 -*-
"""Turn the punches into timesheet hours per project.

hr.attendance knows who was on site and for how long; it has no project field
and never will - Odoo separates presence from allocation on purpose. The
project is on construction.attendance.line, put there by the machine the person punched
on. This carries it across: one timesheet line per employee per day per
project, so a site's hours can be read the day they happen instead of at the
end of the month.

THE LINES CARRY THEIR COST, priced the way Odoo prices any timesheet: the
hours at the employee's hourly cost at the salary of the line's own date
(gross / 30 / hours per day, the gross from the payslip covering the day, else
the payslip of its month, else the contract version of that day; the
employee's hourly cost only when none has a salary), overtime at its factor
(account_analytic_line.py). A punched hour and a typed one cost the same, and
Project Profitability (Timesheets), the analytic reports and the Progress and
Planning dashboard read that one amount. Earlier versions wrote the lines
with no money; such lines are priced with
account.analytic.line.construction_reprice_punched_hours, which a re-run of the period
also does.

These lines are the only labour a project is charged: the salary batch's
journal entry charges the employee's own analytic account and no project
(Construction Payroll, _je_dimension_amounts), so nothing counts it twice.

Run it from the scheduled action "Construction Attendance: Generate Project Timesheets",
or directly:

    env['construction.attendance'].construction_generate_timesheets()
    env['construction.attendance'].construction_generate_timesheets('2025-01-01', '2025-01-31')

Every punch of the day is added up (an employee who checks in twice is paid
for both stays), an overtime below zero counts as zero, and where the company
asks a manager to validate extra hours (Settings > Attendances > Extra Hours
Validation, "Approved by Manager") only the validated extra hours of the day
become the overtime line. Hours typed by hand on a project for an employee who
punched that day are refused (account_analytic_line.py): the day's hours come
from the machine.

Safe to run again over the same days: every line it wrote is tagged, and the
tagged lines in the period are cleared before it writes new ones.
"""
import logging
from datetime import timedelta

import psycopg2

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

# The overtime line of a day is told from the regular one by this end of its name.
OVERTIME_SUFFIX = ' - Overtime'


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
    # What people did by hand on the lines this generator replaces
    # ------------------------------------------------------------------
    @api.model
    def _construction_timesheet_key(self, employee_id, project_id, date, overtime):
        return (employee_id, project_id, date, bool(overtime))

    @api.model
    def _construction_remember_hand_work(self, stale):
        """What an engineer set by hand on the lines about to be replaced.

        One read for all of them. Returns (carry, ambiguous): carry maps
        (employee, project, date, is_overtime) to {'task': id, 'validated': bool}
        for a key whose lines name exactly one task (or were all validated);
        ambiguous counts the keys whose lines name several tasks, which keep
        no task rather than a guess.
        """
        if not stale:
            return {}, 0
        has_validated = 'validated' in stale._fields
        fields_list = ['employee_id', 'project_id', 'date', 'name', 'task_id']
        if has_validated:
            fields_list.append('validated')
        tasks = {}
        validated = {}
        for row in stale.read(fields_list):
            if not (row['employee_id'] and row['project_id']):
                continue
            key = self._construction_timesheet_key(
                row['employee_id'][0], row['project_id'][0], row['date'],
                (row['name'] or '').endswith(OVERTIME_SUFFIX))
            tasks.setdefault(key, set())
            if row['task_id']:
                tasks[key].add(row['task_id'][0])
            if has_validated:
                validated[key] = validated.get(key, True) and bool(row['validated'])
        carry = {}
        ambiguous = 0
        for key, task_ids in tasks.items():
            if len(task_ids) > 1:
                ambiguous += 1
            if len(task_ids) == 1 or validated.get(key):
                carry[key] = {
                    'task': next(iter(task_ids)) if len(task_ids) == 1 else False,
                    'validated': bool(validated.get(key)),
                }
        return carry, ambiguous

    @api.model
    def _construction_usable_tasks(self, carry):
        """{task id: project id} for the remembered tasks that are still active."""
        task_ids = {v['task'] for v in carry.values() if v['task']}
        if not task_ids:
            return {}
        tasks = self.env['project.task'].sudo().with_context(active_test=False).search_read(
            [('id', 'in', list(task_ids))], ['project_id', 'active'])
        return {t['id']: t['project_id'][0] for t in tasks
                if t['active'] and t['project_id']}

    def _construction_connection_lost(self, error):
        """The database connection is gone, not one line refused.

        A worker stopped for running too long, or a restart, closes the
        cursor; from then on every line fails the same way, and carrying on
        line by line through a closed cursor would log one error per line for
        one cause. A lost connection or an aborted transaction stops the run
        instead, so the failure is one traceback and the cron is retried
        whole.
        """
        return self.env.cr.closed or isinstance(
            error, (psycopg2.InterfaceError, psycopg2.OperationalError))

    @api.model
    def _construction_restore_validated(self, entries, flags):
        """Validate again the lines whose predecessor was validated.

        Only where timesheet_grid adds the field. A refusal leaves the lines
        unvalidated, the safe side, and must not cost the lines themselves.
        """
        todo = entries.browse()
        for entry, flag in zip(entries, flags):
            if flag:
                todo |= entry
        if not todo or 'validated' not in todo._fields:
            return
        try:
            with self.env.cr.savepoint():
                todo.write({'validated': True})
        except Exception as e:
            if self._construction_connection_lost(e):
                raise
            _logger.warning("timesheet: validation not restored: %s", e)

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
        # A task (and, where timesheet_grid is installed, the validation) set by
        # hand on one of these lines must outlive the re-run, so it is read
        # before the lines go and put back on the line that replaces it.
        carry, ambiguous = self._construction_remember_hand_work(stale)
        usable_tasks = self._construction_usable_tasks(carry)
        has_validated = 'validated' in Analytic._fields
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
            day = attendance_by_key.setdefault(
                (att.employee_id.id, self._attendance_local_day(att)),
                {'worked': 0.0, 'overtime': 0.0, 'validated': 0.0})
            day['worked'] += att.worked_hours or 0.0
            day['overtime'] += att.overtime_hours or 0.0
            day['validated'] += att.validated_overtime_hours or 0.0

        to_create = []
        to_validate = []  # parallel to to_create: put the validation back
        carried = 0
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

            # Overtime of a company that asks a manager to validate extra
            # hours counts only once validated (hr.attendance
            # validated_overtime_hours); a negative overtime is a short day,
            # not minus hours.
            if employee.company_id.attendance_overtime_validation == 'by_manager':
                overtime = attendance['validated']
            else:
                overtime = attendance['overtime']
            overtime = max(overtime, 0.0)
            regular = max(attendance['worked'] - overtime, 0.0)
            if regular <= 0 and overtime <= 0:
                report['no_hours'] += 1
                continue

            # The analytic account decides which company may carry the line;
            # following the account keeps Odoo's same-company rule satisfied
            # for every payroll.
            company = project.account_id.company_id or employee.company_id

            for hours, label in ((regular, project.name),
                                 (overtime, f"{project.name} - Overtime")):
                if hours <= 0:
                    continue
                is_overtime = label != project.name
                vals = {
                    'name': f"{TIMESHEET_TAG} {label}",
                    'employee_id': employee.id,
                    'project_id': project.id,
                    'date': line.date,
                    'unit_amount': hours,
                    'company_id': company.id,
                }
                kept = carry.get(self._construction_timesheet_key(
                    employee.id, project.id, line.date, is_overtime))
                restore = False
                if kept:
                    task_id = kept['task']
                    if task_id and usable_tasks.get(task_id) == project.id:
                        vals['task_id'] = task_id
                        carried += 1
                    restore = has_validated and kept['validated']
                to_validate.append(restore)
                to_create.append(vals)

        _logger.info("timesheet: %s line(s) to write", len(to_create))

        for start in range(0, len(to_create), BATCH_SIZE):
            batch = to_create[start:start + BATCH_SIZE]
            try:
                with self.env.cr.savepoint():
                    entries = Analytic.create(batch)
                    self._construction_restore_validated(
                        entries, to_validate[start:start + BATCH_SIZE])
                report['written'] += len(batch)
            except Exception as e:
                if self._construction_connection_lost(e):
                    raise
                # One bad line should not cost the batch, so fall back to
                # writing this batch a line at a time to isolate it.
                _logger.warning("timesheet batch failed, retrying one by one: %s", e)
                for offset, vals in enumerate(batch):
                    try:
                        with self.env.cr.savepoint():
                            entry = Analytic.create(vals)
                            self._construction_restore_validated(
                                entry, [to_validate[start + offset]])
                        report['written'] += 1
                    except Exception as inner:
                        if self._construction_connection_lost(inner):
                            raise
                        report['failed'] += 1
                        _logger.warning("timesheet failed for %s on %s: %s",
                                        vals['employee_id'], vals['date'], inner)
            self.env.cr.commit()
            _logger.info("timesheet: %s/%s written", report['written'], len(to_create))

        _logger.info(
            "timesheet: %s line(s) removed, %s written, %s task(s) carried over, "
            "%s key(s) with several tasks left without | skipped: "
            "%s no employee, %s no project, %s no hr.attendance, %s no hours, %s failed",
            removed, report['written'], carried, ambiguous, report['no_employee'], report['no_project'],
            report['no_attendance'], report['no_hours'], report['failed'],
        )
        return True
