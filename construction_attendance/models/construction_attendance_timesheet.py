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

Safe to run again over the same days: every line it wrote is tagged, and a
day's tagged lines are cleared before it writes the day's new ones.

The daily run writes the last RECENT_DAYS days and any older day whose punches
changed since its previous run, not the whole period since DEFAULT_DAYS_BACK days ago.
Every day is one transaction: its old lines go and its new lines come in the
same commit, so a run that stops anywhere leaves each day either as it was or
fully written. A run that cleared a whole period at once and committed the clearing with
its first batch could stop half-way and leave every later day without project
hours; that is why each day is its own transaction.

The scheduled run keeps the days it still owes (PENDING_PARAM) in the same
commit as each day it writes, and works in the time Odoo gives a scheduled
action (ir.cron._commit_progress): when that time is up it stops, and Odoo
calls it again at once, from the next day owed. Worked out again from scratch
on every call, a long backlog (after an update that rewrites every attendance
line, for example) would start from its first day on every call and never
reach the last one.

The lines of an employee who can no longer take a timesheet (archived, or in a
company the run cannot book in) are left as they are: Odoo refuses their
replacements, so a re-run of the day would remove them and write nothing back,
and the refused lines would send the day's whole batch to be written again one
line at a time.
"""
import json
import logging
from datetime import datetime, timedelta

import psycopg2

import pytz

from odoo import api, fields, models, modules

from .construction_attendance import site_tz, _site_segments, _split_hours

_logger = logging.getLogger(__name__)

# Marks the lines this generator owns. Without a field of our own on
# account.analytic.line, the name is what tells our lines apart from anything
# typed in by hand - so a re-run replaces its own work and touches nothing else.
TIMESHEET_TAG = '[BIO]'

# Without an explicit start, only this many days back are (re)generated, and
# the daily run looks for changed days no further back than this.
DEFAULT_DAYS_BACK = 31

ANALYTIC_PLAN = 'Project'

# Lines created per call within a day. A refused batch is written again a line
# at a time, so one bad line costs only itself.
BATCH_SIZE = 500

# The daily run writes again the last days, up to today on the site: late
# punches and corrections of the week reach the projects without a full rerun.
RECENT_DAYS = 10

# When the daily run last finished whole. An older day whose attendance line or
# hr.attendance was written after it (less CHANGE_MARGIN, for a write whose
# transaction began before the run did) is written again too.
LAST_RUN_PARAM = 'construction_attendance.timesheet_last_run'
CHANGE_MARGIN = timedelta(hours=1)

# The days the scheduled run still owes and since when it reads the changes,
# as JSON: {"from": "<UTC datetime>", "days": ["YYYY-MM-DD", ...]}. Written with
# each day it writes, removed when the run has written them all.
PENDING_PARAM = 'construction_attendance.timesheet_pending'

COUNT_KEYS = ('removed', 'written', 'carried', 'ambiguous', 'no_employee',
              'not_bookable', 'no_project', 'no_attendance', 'no_hours', 'failed')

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

        With dates, every day from date_from to date_to (both included); with
        date_from only, up to the newest attendance line. Without dates (the
        scheduled action), the days _construction_days_to_refresh names, and the run
        notes when it finished so the next one knows what changed since.

        Each day is written in its own transaction (_construction_generate_day, then a
        commit): a day that fails is put back as it was and the error goes up,
        the days before it stay written.
        """
        scheduled = not (date_from or date_to)
        started = fields.Datetime.now()
        if scheduled:
            days = self._construction_days_to_refresh()
        else:
            first = fields.Date.to_date(
                date_from or fields.Date.today() - timedelta(days=DEFAULT_DAYS_BACK))
            if date_to:
                last = fields.Date.to_date(date_to)
            else:
                newest = self.env['construction.attendance.line'].sudo().search(
                    [], order='date desc', limit=1)
                if not newest or not newest.date:
                    _logger.info("timesheet: no attendance lines at all, nothing to do")
                    return True
                last = newest.date
            days = [first + timedelta(days=n) for n in range((last - first).days + 1)]

        _logger.info("timesheet: generating %s day(s), %s .. %s", len(days),
                     days[0] if days else '-', days[-1] if days else '-')
        state = {'lookup': self._hr_employee_lookup(), 'projects': {}}
        totals = dict.fromkeys(COUNT_KEYS, 0)
        # Within a scheduled action, Odoo's time for one call
        # (ir.cron._commit_progress); a direct call has no limit.
        in_cron = scheduled and self.env.context.get('ir_cron_progress_id')
        for index, day in enumerate(days):
            left = days[index + 1:]
            # The savepoint puts the day back as it was when it fails (a lost
            # connection, or anything a line-by-line retry cannot isolate).
            with self.env.cr.savepoint():
                counts = self._construction_generate_day(day, state)
                if scheduled:
                    # In the day's own commit: a run stopped after it goes on
                    # from the next day, not from the first.
                    self._construction_set_pending(started, left)
            if in_cron:
                time_left = self.env['ir.cron']._commit_progress(1, remaining=len(left))
            else:
                self._construction_commit()
                time_left = float('inf')
            for key, value in counts.items():
                totals[key] += value
            if counts['removed'] or counts['written']:
                _logger.info("timesheet: %s: %s line(s) removed, %s written",
                             day, counts['removed'], counts['written'])
            if left and time_left <= 0:
                _logger.info("timesheet: time is up, %s day(s) left, from %s on the next call",
                             len(left), left[0])
                break
        else:
            if scheduled:
                ICP = self.env['ir.config_parameter'].sudo()
                ICP.set_param(LAST_RUN_PARAM, fields.Datetime.to_string(started))
                ICP.set_param(PENDING_PARAM, False)
                self._construction_commit()

        _logger.info(
            "timesheet: %s line(s) removed, %s written, %s task(s) carried over, "
            "%s key(s) with several tasks left without | skipped: "
            "%s no employee, %s archived or out of the companies, %s no project, "
            "%s no hr.attendance, %s no hours, %s failed",
            totals['removed'], totals['written'], totals['carried'], totals['ambiguous'],
            totals['no_employee'], totals['not_bookable'], totals['no_project'],
            totals['no_attendance'], totals['no_hours'], totals['failed'],
        )
        return True

    @api.model
    def _construction_days_to_refresh(self):
        """The days the daily run writes again, oldest first.

        The last RECENT_DAYS days up to today on the site, and every day from
        DEFAULT_DAYS_BACK days back on whose attendance line or hr.attendance was written
        since the previous whole run. A run that stopped before the end left
        the days it still owed and when its last call started (_construction_pending):
        then only those days, and the days changed since that call started,
        without CHANGE_MARGIN. The recent days are not added again, nor the
        days changed in the margin before that call: they were all in its
        days, written or still owed, and taking them again would make every
        call write the same first day again (for an hour after a change,
        through the margin) instead of going on. A punch deleted from an older
        day is not seen here; a run over that day's dates puts it right.
        """
        floor = fields.Date.today() - timedelta(days=DEFAULT_DAYS_BACK)
        today = datetime.now(site_tz(self.env)).date()

        pending_from, pending_days = self._construction_pending()
        if pending_from:
            days = set(pending_days)
            since = fields.Datetime.to_datetime(pending_from)
        else:
            days = {today - timedelta(days=n) for n in range(RECENT_DAYS)}
            last_run = self.env['ir.config_parameter'].sudo().get_param(LAST_RUN_PARAM)
            since = last_run and fields.Datetime.to_datetime(last_run) - CHANGE_MARGIN
        if since:
            for line in self.env['construction.attendance.line'].sudo().search_fetch(
                    [('write_date', '>=', since), ('date', '>=', floor)], ['date']):
                days.add(line.date)
            for att in self.env['hr.attendance'].sudo().search_fetch(
                    [('write_date', '>=', since),
                     ('check_in', '>=', self._day_window_utc(floor)[0])], ['check_in']):
                days.add(self._attendance_local_day(att))
        return sorted(day for day in days if day and floor <= day <= today)

    @api.model
    def _construction_pending(self):
        """(from, days) the scheduled run still owes, or (False, []).

        A value that cannot be read is logged and dropped: the run then writes
        the recent days and the changes since its last whole run, as before.
        """
        raw = self.env['ir.config_parameter'].sudo().get_param(PENDING_PARAM)
        if not raw:
            return False, []
        try:
            data = json.loads(raw)
            started = data['from']
            fields.Datetime.to_datetime(started)
            days = [fields.Date.to_date(day) for day in data.get('days') or []]
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            _logger.warning("timesheet: %s cannot be read, dropped: %s", PENDING_PARAM, e)
            return False, []
        return started, days

    @api.model
    def _construction_set_pending(self, started, days):
        """Note the days still owed, and that changes count from `started`."""
        self.env['ir.config_parameter'].sudo().set_param(PENDING_PARAM, json.dumps({
            'from': fields.Datetime.to_string(started),
            'days': [fields.Date.to_string(day) for day in days],
        }))

    def _construction_commit(self):
        """Keep what is written so far; not inside a test, which rolls back."""
        if not modules.module.current_test:
            self.env.cr.commit()

    @api.model
    def _construction_generate_day(self, day, state):
        """Replace the [BIO] lines of one day. Returns the day's counts.

        Hours come from hr.attendance, which is where Odoo works them out from
        the employee's schedule. worked_hours already includes the overtime, so
        the two lines are expected_hours and overtime_hours - adding
        worked_hours to overtime_hours would count the overtime twice.
        """
        Line = self.env['construction.attendance.line'].sudo()
        Analytic = self.env['account.analytic.line'].sudo()
        HrAttendance = self.env['hr.attendance'].sudo()
        Project = self.env['project.project'].sudo()
        counts = dict.fromkeys(COUNT_KEYS, 0)

        # Odoo books a timesheet only for an active employee of a company the
        # run is in (hr_timesheet, account.analytic.line create).
        companies = set(self.env.companies.ids)

        def bookable(employee):
            return employee.active and employee.company_id.id in companies

        # Clear the day's own previous output first, so a re-run after a
        # correction replaces rather than piles up. The lines of an employee
        # who can no longer take one stay: their replacement would be refused.
        stale = Analytic.search([
            ('date', '=', day), ('name', '=like', TIMESHEET_TAG + '%'),
        ]).filtered(lambda entry: bookable(entry.employee_id))
        counts['removed'] = len(stale)
        # A task (and, where timesheet_grid is installed, the validation) set by
        # hand on one of these lines must outlive the re-run, so it is read
        # before the lines go and put back on the line that replaces it.
        carry, counts['ambiguous'] = self._construction_remember_hand_work(stale)
        usable_tasks = self._construction_usable_tasks(carry)
        has_validated = 'validated' in Analytic._fields
        if stale:
            stale.unlink()

        lines = Line.search([
            ('date', '=', day),
            ('project_id', '!=', False),
            ('first_punch', '!=', False),
        ], order='id')

        # One query for the day instead of one per punch line.
        window_start, window_end = self._day_window_utc(day)
        attendance_by_key = {}
        for att in HrAttendance.search([
            ('check_in', '>=', window_start), ('check_in', '<', window_end),
        ]):
            totals = attendance_by_key.setdefault(
                (att.employee_id.id, self._attendance_local_day(att)),
                {'worked': 0.0, 'overtime': 0.0, 'validated': 0.0})
            totals['worked'] += att.worked_hours or 0.0
            totals['overtime'] += att.overtime_hours or 0.0
            totals['validated'] += att.validated_overtime_hours or 0.0

        to_create = []
        to_validate = []  # parallel to to_create: put the validation back
        for line in lines:
            employee = self._match_hr_employee(line, state['lookup'])
            if not employee:
                counts['no_employee'] += 1
                continue
            if not bookable(employee):
                counts['not_bookable'] += 1
                continue

            project = self._construction_timesheet_project(line.project_id, state['projects'])
            if not project:
                counts['no_project'] += 1
                continue

            attendance = attendance_by_key.get((employee.id, line.date))
            if not attendance:
                counts['no_attendance'] += 1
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
                counts['no_hours'] += 1
                continue

            # A day on several sites is split by the time spent on
            # each, the regular hours first and the overtime on the last ones;
            # a project set by hand keeps the whole day.
            parts = {project.id: [project, regular, overtime]}
            segments = [] if line.project_override else _site_segments(line.site_split)
            if len({site for site, _share in segments}) > 1:
                parts = {}
                for site_id, site_regular, site_overtime in _split_hours(
                        segments, regular, overtime):
                    site = self._construction_timesheet_project(
                        Project.browse(site_id).exists(), state['projects']) or project
                    part = parts.setdefault(site.id, [site, 0.0, 0.0])
                    part[1] += site_regular
                    part[2] += site_overtime

            for site, site_regular, site_overtime in parts.values():
                # The analytic account decides which company may carry the
                # line; following the account keeps Odoo's same-company rule
                # satisfied for all three payrolls.
                company = site.account_id.company_id or employee.company_id
                for hours, label in ((site_regular, site.name),
                                     (site_overtime, f"{site.name} - Overtime")):
                    if hours <= 0:
                        continue
                    is_overtime = label != site.name
                    vals = {
                        'name': f"{TIMESHEET_TAG} {label}",
                        'employee_id': employee.id,
                        'project_id': site.id,
                        'date': line.date,
                        'unit_amount': hours,
                        'company_id': company.id,
                    }
                    kept = carry.get(self._construction_timesheet_key(
                        employee.id, site.id, line.date, is_overtime))
                    restore = False
                    if kept:
                        task_id = kept['task']
                        if task_id and usable_tasks.get(task_id) == site.id:
                            vals['task_id'] = task_id
                            counts['carried'] += 1
                        restore = has_validated and kept['validated']
                    to_validate.append(restore)
                    to_create.append(vals)

        for start in range(0, len(to_create), BATCH_SIZE):
            batch = to_create[start:start + BATCH_SIZE]
            try:
                with self.env.cr.savepoint():
                    entries = Analytic.create(batch)
                    self._construction_restore_validated(
                        entries, to_validate[start:start + BATCH_SIZE])
                counts['written'] += len(batch)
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
                        counts['written'] += 1
                    except Exception as inner:
                        if self._construction_connection_lost(inner):
                            raise
                        counts['failed'] += 1
                        _logger.warning("timesheet failed for %s on %s: %s",
                                        vals['employee_id'], vals['date'], inner)
        return counts
