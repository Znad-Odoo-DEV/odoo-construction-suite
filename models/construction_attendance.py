# -*- coding: utf-8 -*-
from odoo import models, fields, api, _
from odoo.exceptions import AccessError
from datetime import date, timedelta, datetime
from collections import defaultdict
from markupsafe import Markup

# construction_attendance already depends on construction_payroll, so its 18.0/19.0 field-name
# helpers are reused here rather than duplicated.
from odoo.addons.construction_payroll.models.utils import group_users
import requests
import re
import pytz
import logging

_logger = logging.getLogger(__name__)

def site_tz(env):
    """Timezone of the site where the punch machines are installed.

    All local time reasoning (day boundaries, lunch break, off days) is done in
    it. Read from Settings (``construction_attendance.site_tz``), then the
    company's timezone, then UTC.
    """
    name = (env['ir.config_parameter'].sudo().get_param('construction_attendance.site_tz')
            or env.company.partner_id.tz or 'UTC')
    try:
        return pytz.timezone(name)
    except pytz.UnknownTimeZoneError:
        _logger.warning("Unknown site timezone %r, using UTC", name)
        return pytz.utc


# Context flags applied to automated (BioCloud sync) writes so machine-generated
# punches never spam the chatter audit trail nor the HR notifications.
SYNC_CONTEXT = {
    'tracking_disable': True,
    'mail_create_nolog': True,
    'mail_create_nosubscribe': True,
    'skip_punch_notification': True,
}

# Advisory-lock keys so concurrent syncs never write the same rows at once:
# one for the BioCloud fetch (writes lines), one shared by everything that
# writes hr.attendance (the transfer + the hr-sync helper).
BIOCLOCK_SYNC_LOCK = 570018199
HR_SYNC_LOCK = 570018200

# Working-time policy (change here to switch e.g. to Ramadan hours).
STANDARD_WORK_HOURS = 8.0          # daily hours before overtime starts
BREAK_HOURS = 1.0                  # unpaid lunch break deducted from the day
BREAK_AFTER_LOCAL_HOUR = 13        # deduct break only if the last punch is
                                   # at/after this local (site) hour

# Check-out within this many minutes of the check-in is really a single punch
# (the device sometimes logs the same tap a minute or two apart), so it counts
# as a missing check-out rather than a worked session.
MISSING_CHECKOUT_GAP_MINUTES = 15

# ---------------------------------------------------------------------------
# On-leave: which Time Off types make a day a leave day
# ---------------------------------------------------------------------------
# Every APPROVED hr.leave marks its days on leave EXCEPT sick leave, which is
# handled by the payroll as a paid/unpaid split rather than as absence from the
# roster. Matched on the type's name, lower-cased and stripped, because
# hr.leave.type offers no other stable handle - renaming a type therefore
# changes this behaviour silently: keep these names in line with your leave
# types.
SICK_LEAVE_TYPE_NAMES = ('sick time off', 'sick leave 50%')

# Only a fully approved leave counts. 'validate1' is the SECOND-approval state:
# one approver has signed and another has not, so the request is not yet granted.
APPROVED_LEAVE_STATE = 'validate'


def _is_sick_leave_type(leave_type):
    """Sick leave is the one kind that does not take somebody off the roster."""
    return (leave_type.name or '').strip().lower() in SICK_LEAVE_TYPE_NAMES


def _net_worked_hours(first_punch, last_punch, tz=pytz.utc):
    """Return net worked hours between two UTC punches.

    Subtracts the lunch break when the shift runs into the afternoon and never
    returns a negative value. ``first_punch`` / ``last_punch`` are the naive
    UTC datetimes stored by Odoo.
    """
    if not first_punch or not last_punch:
        return 0.0

    hours = (last_punch - first_punch).total_seconds() / 3600.0

    # A second tap within MISSING_CHECKOUT_GAP_MINUTES is the same punch logged
    # twice, not a worked session. Same rule as ``missing_checkout`` on the line,
    # so a day flagged as a missing check-out never reports worked minutes.
    if hours * 60.0 <= MISSING_CHECKOUT_GAP_MINUTES:
        return 0.0

    # Compare against local time: the stored punches are UTC, so convert
    # before checking the hour of day.
    last_local = pytz.utc.localize(last_punch).astimezone(tz)
    if last_local.hour >= BREAK_AFTER_LOCAL_HOUR:
        hours -= BREAK_HOURS

    return max(hours, 0.0)


def _normalize_badge(badge):
    """Reduce a badge to its comparable core: 'EMP-600' and 'emp600' both -> 'EMP600'.

    The punch machines and the Badge ID field disagree on separators and case,
    so everything that is not a letter or a digit is dropped before comparing.
    """
    if not badge:
        return ''
    return ''.join(c for c in badge if c.isalnum()).upper()


# What the sync writes on the line of somebody who is archived and punched
# anyway. The punch is real and the line is kept - the hr.attendance mirror is
# what leaves an archived employee out of the roster - but a person has to
# decide whether the archive was wrong, and that person is HR.
ARCHIVED_PUNCH_NOTE = (
    "Archived employee punched on %s. Please inform HR: if this person is "
    "still working, restore them on hr.employee (Employees > Archived)."
)


def _normalize_name(name):
    """Normalize a person name for matching: trim and collapse whitespace."""
    return ' '.join(name.split()) if name else ''


# Who is out of the daily attendance entirely: whatever the machines report,
# these people are not at work. On hr.employee a cancelled employee is
# archived, and leave is a dated fact read from hr.leave per line
# (_compute_on_leave).


def _is_inactive(employee):
    """True when the employee is archived.

    This is the one that decides whether a punch reaches hr.attendance, so it
    stays narrow: an employee still turning up is never in here.
    """
    return bool(employee) and not employee.active


def _is_off_roster(employee):
    """True when the employee is out of the roster for the ABSENCE rules.

    Archived. Being on leave is not in here: that is a dated fact with an
    approved hr.leave behind it, and _compute_absent reads it from ``on_leave``
    rather than from a tick that never expires.
    """
    return _is_inactive(employee)


class ConstructionAttendance(models.Model):
    _name = "construction.attendance"
    _description = "Attendance"
    _order = "date desc"

    # 19.0 dropped _sql_constraints outright and 18.0 has no models.Constraint,
    # so there is no single spelling. The branch must keep running on 18 until
    # the database is actually upgraded, hence the switch. Both forms produce
    # the same constraint, construction_attendance_unique_date.
    if hasattr(models, 'Constraint'):
        _unique_date = models.Constraint(
            'unique(date)',
            'Attendance record already exists for this date!',
        )
    else:
        _sql_constraints = [(
            'unique_date',
            'unique(date)',
            'Attendance record already exists for this date!',
        )]

    name = fields.Char(string="Name", required=True, default=lambda self: str(date.today()))
    date = fields.Date(string="Date", default=fields.Date.context_today)
    type = fields.Selection(
        [('Regular Day', 'Regular Day'), ('Off Day', 'Off Day')],
        string="Type",
        default=lambda self: 'Off Day' if date.today().weekday() == 4 else 'Regular Day'
    )
    day_name = fields.Char(string="Day Name", compute="_compute_day_name", store=True)
    line_ids = fields.One2many('construction.attendance.line', 'external_id', string="Attendance Lines")

    # --- Presentation-only statistics (no business logic; used by smart buttons) ---
    line_count = fields.Integer(string="Lines", compute="_compute_line_stats")
    present_count = fields.Integer(string="Present", compute="_compute_line_stats")
    absent_count = fields.Integer(string="Absent", compute="_compute_line_stats")
    on_leave_count = fields.Integer(string="On Leave", compute="_compute_line_stats")
    head_office_count = fields.Integer(string="Head Office", compute="_compute_line_stats")
    present_pct = fields.Float(string="Present %", compute="_compute_line_stats")
    absent_pct = fields.Float(string="Absent %", compute="_compute_line_stats")
    on_leave_pct = fields.Float(string="On Leave %", compute="_compute_line_stats")
    # True for HR Admin / system users: only they may edit the day header fields.
    is_editor = fields.Boolean(compute="_compute_is_editor")

    # ------------------------------------------------------------
    # ORM overrides
    # ------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        # Only auto-populate lines for records created without explicit lines.
        for record, vals in zip(records, vals_list):
            if not vals.get('line_ids'):
                record._populate_lines()
        return records

    @api.depends('date')
    def _compute_day_name(self):
        for rec in self:
            rec.day_name = rec.date.strftime('%A') if rec.date else ''

    @api.depends_context('uid')
    def _compute_is_editor(self):
        editor = (self.env.user.has_group('construction_attendance.group_construction_hr_admin')
                  or self.env.user.has_group('base.group_system'))
        for rec in self:
            rec.is_editor = editor

    @api.depends('line_ids', 'line_ids.absent', 'line_ids.on_leave',
                 'line_ids.head_office_staff', 'line_ids.first_punch')
    def _compute_line_stats(self):
        """Presentation-only counters and percentages (smart buttons / dashboard).

        Present is the people who punched. It used to be whatever was left of
        the headcount after absent and head office were taken away, which is a
        different number: the button said one thing and the list it opened
        showed another, because the drill-down has always filtered on
        first_punch. And once head office stopped meaning "has no badge", the
        leftover would have counted a badge-less labourer as present for
        never arriving. Four facts, each counted on its own.
        """
        for rec in self:
            lines = rec.line_ids
            total = len(lines)
            rec.line_count = total
            rec.present_count = len(lines.filtered('first_punch'))
            # Somebody archived since the day was made keeps the absent flag
            # the day gave them - the line is a photograph of that day and is
            # not rewritten (see _compute_absent, and commit 0a8466b) - but is
            # not counted: the number on the button is who is missing from the
            # roster as it stands, and a person who has left is not missing.
            rec.absent_count = len(lines.filtered(
                lambda l: l.absent and l.employee_id.active))
            rec.on_leave_count = len(lines.filtered('on_leave'))
            rec.head_office_count = len(lines.filtered('head_office_staff'))
            rec.present_pct = (rec.present_count / total * 100.0) if total else 0.0
            rec.absent_pct = (rec.absent_count / total * 100.0) if total else 0.0
            rec.on_leave_pct = (rec.on_leave_count / total * 100.0) if total else 0.0

    def action_view_lines(self):
        """Open this day's lines in a dedicated window (navigation helper).

        An optional ``line_filter`` context key restricts the list to a subset
        (present / absent / on_leave) so the smart buttons can drill down.
        """
        self.ensure_one()
        domain = [('external_id', '=', self.id)]
        line_filter = self.env.context.get('line_filter')
        if line_filter == 'present':
            domain += [('first_punch', '!=', False)]
        elif line_filter == 'absent':
            # The same people the button counted: absent, and still on the
            # roster today.
            domain += [('absent', '=', True), ('employee_id.active', '=', True)]
        elif line_filter == 'on_leave':
            domain += [('on_leave', '=', True)]
        elif line_filter == 'head_office':
            domain += [('head_office_staff', '=', True)]
        return {
            'type': 'ir.actions.act_window',
            'name': _('Attendance Lines'),
            'res_model': 'construction.attendance.line',
            'view_mode': 'list,form,pivot,graph',
            'domain': domain,
            'context': {'default_external_id': self.id},
        }

    # ------------------------------------------------------------
    # Cron entry points
    # ------------------------------------------------------------
    @api.model
    def create_daily_attendance(self):
        """Create one attendance record per day up to today (no gaps)."""
        today = fields.Date.context_today(self)
        last_record = self.search([], order="date desc", limit=1)
        # Never start after today: a single record carrying a future date (a typo
        # in a manual entry is enough) would otherwise leave the loop below with
        # nothing to do, and the daily records would silently stop being created.
        start_date = min(last_record.date, today) if last_record.date else today

        # One query for every already-existing date in the range.
        existing_dates = set(self.search([
            ('date', '>=', start_date),
            ('date', '<=', today),
        ]).mapped('date'))

        vals_list = []
        current_date = start_date
        while current_date <= today:
            if current_date not in existing_dates:
                vals_list.append({
                    'name': str(current_date),
                    'date': current_date,
                    'type': 'Off Day' if current_date.weekday() == 4 else 'Regular Day',
                })
            current_date += timedelta(days=1)

        if vals_list:
            self.create(vals_list)

    def run_daily_transfer(self):
        """Scheduled entry point: mirror the last day(s) into hr.attendance."""
        today = fields.Date.context_today(self)
        weekday = datetime.now(site_tz(self.env)).weekday()  # Monday=0 ... Sunday=6

        # On Saturday also reprocess Thursday/Friday (weekend catch-up).
        days_back = 2 if weekday == 5 else 1
        dates_to_process = [today - timedelta(days=n) for n in range(days_back + 1)]

        records = self.search([('date', 'in', dates_to_process)])
        if records:
            records.transfer_to_hr_attendance()

        # The two days above are rewritten whole. Everything older is only
        # ever looked at here - see _catch_up_hr_attendance. Its own savepoint:
        # a failure in the catch-up must never undo yesterday's transfer.
        try:
            with self.env.cr.savepoint():
                self._catch_up_hr_attendance()
        except Exception:                                          # noqa: BLE001
            _logger.exception("hr.attendance catch-up failed; the daily transfer stands")

    # ------------------------------------------------------------
    # The mirror must hold for every day, not only the last two
    # ------------------------------------------------------------
    CATCH_UP_DAYS_PARAM = 'construction_attendance.mirror_catch_up_days'
    CATCH_UP_DAYS_DEFAULT = 45

    def _catch_up_hr_attendance(self, days_back=None, dry_run=False):
        """Make hr.attendance agree with the punched lines of the last days.

        The daily transfer rewrites yesterday and today and nothing else, so a
        punch that settles after that - a time keeper correcting a day he
        found wrong on the third, a device that uploads its log late - was
        never mirrored, and the payroll, which reads hr.attendance, paid the
        employee as if absent.

        So every run also looks over the days before yesterday, back
        ``days_back`` (45 unless the parameter says otherwise), and puts right
        the two things that can be wrong with a punched line:

        - no hr.attendance at all for that employee and day;
        - exactly one line and exactly one hr.attendance, and they disagree on
          the check-in or the check-out - the line was corrected afterwards.

        Nothing else is touched: a day that agrees is not rewritten, a day
        with several lines or several records is left to the daily transfer,
        and an archived employee gets no row, as everywhere else. What is
        written is written by _sync_hr_attendance, the same function the daily
        transfer uses, so the rule for a missing check-out is the same.

        Returns {'missing', 'stale', 'fixed', 'still_missing', 'by_month'}.
        With ``dry_run`` it reports and writes nothing.
        """
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (HR_SYNC_LOCK,))
        if days_back is None:
            days_back = int(self.env['ir.config_parameter'].sudo().get_param(
                self.CATCH_UP_DAYS_PARAM, self.CATCH_UP_DAYS_DEFAULT) or self.CATCH_UP_DAYS_DEFAULT)
        today = fields.Date.context_today(self)
        start, end = today - timedelta(days=days_back), today - timedelta(days=2)
        result = {'missing': 0, 'stale': 0, 'fixed': 0, 'still_missing': 0,
                  'by_month': defaultdict(lambda: [0, 0])}
        if start > end:
            return result

        Line = self.env['construction.attendance.line'].sudo()
        HrAttendance = self.env['hr.attendance'].sudo()
        lookup = self._hr_employee_lookup()

        lines_by_key = defaultdict(list)
        for line in Line.search([('date', '>=', start), ('date', '<=', end),
                                 ('first_punch', '!=', False)]):
            employee = self._match_hr_employee(line, lookup)
            if not employee or _is_inactive(employee):
                continue
            lines_by_key[(employee.id, line.date)].append(line)
        if not lines_by_key:
            return result

        window_start = site_tz(self.env).localize(datetime.combine(start, datetime.min.time())) \
            .astimezone(pytz.utc).replace(tzinfo=None)
        window_end = site_tz(self.env).localize(datetime.combine(end + timedelta(days=1), datetime.min.time())) \
            .astimezone(pytz.utc).replace(tzinfo=None)
        records_by_key = defaultdict(list)
        for record in HrAttendance.search([
                ('employee_id', 'in', list({k[0] for k in lines_by_key})),
                ('check_in', '>=', window_start), ('check_in', '<', window_end)]):
            local_day = pytz.utc.localize(record.check_in).astimezone(site_tz(self.env)).date()
            records_by_key[(record.employee_id.id, local_day)].append(record)

        to_fix = defaultdict(list)         # attendance day -> [(key, line)]
        for key, lines in lines_by_key.items():
            records = records_by_key.get(key, [])
            if not records:
                kind = 'missing'
            elif len(lines) == 1 and len(records) == 1:
                line, record = lines[0], records[0]
                expected_out = line.first_punch if line.missing_checkout else line.last_punch
                if record.check_in == line.first_punch and record.check_out == expected_out:
                    continue
                kind = 'stale'
            else:
                continue
            result[kind] += 1
            month = key[1].strftime('%Y-%m')
            result['by_month'][month][0 if kind == 'missing' else 1] += 1
            to_fix[lines[0].external_id].append((key, lines[0]))

        if dry_run or not to_fix:
            return result

        for attendance, items in to_fix.items():
            hr_ctx = self._prepare_hr_attendance_sync(attendance, lookup)
            for key, line in items:
                self._sync_hr_attendance(line, hr_ctx)
        self.env.flush_all()
        HrAttendance.invalidate_model()
        for attendance, items in to_fix.items():
            for key, line in items:
                local = site_tz(self.env).localize(datetime.combine(key[1], datetime.min.time()))
                lo = local.astimezone(pytz.utc).replace(tzinfo=None)
                hi = (local + timedelta(days=1)).astimezone(pytz.utc).replace(tzinfo=None)
                if HrAttendance.search_count([('employee_id', '=', key[0]),
                                              ('check_in', '>=', lo), ('check_in', '<', hi)]):
                    result['fixed'] += 1
                else:
                    result['still_missing'] += 1
        log = _logger.warning if result['still_missing'] else _logger.info
        log("hr.attendance catch-up %s..%s: %s missing, %s stale, %s fixed, %s still missing",
            start, end, result['missing'], result['stale'], result['fixed'], result['still_missing'])
        self.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.last_catch_up',
            "%s missing=%s stale=%s fixed=%s still_missing=%s" % (
                today, result['missing'], result['stale'], result['fixed'], result['still_missing']))
        return result

    # ------------------------------------------------------------
    # Line population
    # ------------------------------------------------------------
    def _populate_lines(self):
        """Create one empty line per active employee.

        The roster is hr.employee: everyone not archived, whichever company.
        Employees are de-duplicated by Badge ID, so two records carrying the
        same badge never produce two lines for the same person. ``company_id``
        and ``staff`` are computed from ``employee_id`` and therefore do not
        need to be passed explicitly.

        hr_employee_id is the same employee, settled at birth: on_leave reads
        hr.leave through that link, and a line born without it would show an
        employee on approved leave as not on leave until the nightly sync
        caught up.

        "Not archived" is said outright rather than left to the default.
        search([]) drops archived rows only while active_test is on, and this
        runs inside create() under whatever context the caller had - a script
        reading archived people would have given every one of them a line on
        the day.
        """
        self.ensure_one()
        lines = []
        seen_badges = set()
        Employee = self.env['hr.employee'].sudo().with_context(active_test=True)
        for emp in Employee.search([('active', '=', True)]):
            badge = emp.barcode or ''
            key = _normalize_badge(badge)
            if key and key in seen_badges:
                continue
            if key:
                seen_badges.add(key)
            lines.append((0, 0, {
                'employee_id': emp.id,
                'attendance_id': badge,
                'hr_employee_id': emp.id,
            }))
        if lines:
            self.with_context(**SYNC_CONTEXT).write({'line_ids': lines})

    @staticmethod
    def _normalize_badge(value):
        """Strip separators and upper-case a badge/attendance id for matching."""
        return re.sub(r'[^A-Za-z0-9]', '', str(value)).upper() if value else ''

    @staticmethod
    def _archived_punch_note(employee, day):
        """The note for a punch from somebody who is archived; False otherwise.

        A line's note is cleared on every sync so it never carries a stale
        message. This is the one thing the sync itself writes there: the
        archive and the punch disagree, and HR is who settles it.
        """
        if employee and not employee.active:
            return ARCHIVED_PUNCH_NOTE % day
        return False

    # ------------------------------------------------------------
    # BioCloud synchronization
    # ------------------------------------------------------------
    def fetch_bioclock_data(self, start_date=None, end_date=None):
        """Pull punches from BioCloud and update the attendance lines.

        Which days are refreshed, in order of precedence:

        * an explicit ``start_date`` / ``end_date`` -- for a shell or a script
          replaying a known range;
        * the days of ``self`` when the method is called on records -- what the
          Sync button does, so one day (or a selection of days) can be replayed
          from the interface;
        * otherwise the last ``fetch_days_back`` days -- what the hourly cron
          does.

        The last case is the reason for the window: the cron used to refresh
        *every* day ever recorded on each run, so its cost grew with the history
        and it rewrote months of settled lines every hour.

        Each window is fetched in batched requests (one per ``fetch_batch_days``)
        and every punch is assigned to the record of its *own* local date.
        """
        # Automated changes must not trigger chatter tracking / HR notifications.
        self = self.with_context(**SYNC_CONTEXT)

        # Serialize concurrent fetches (hourly cron + a manual run) so they never
        # update the same lines at once and raise a serialization error.
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", (BIOCLOCK_SYNC_LOCK,))
        if not self.env.cr.fetchone()[0]:
            _logger.info("BioCloud sync skipped: another sync is already in progress.")
            return False

        params = self.env['ir.config_parameter'].sudo()
        url = params.get_param('construction_attendance.api_url')
        token = params.get_param('construction_attendance.api_token')
        timeout = int(params.get_param('construction_attendance.api_timeout') or 30)
        batch_days = max(int(params.get_param('construction_attendance.fetch_batch_days') or 31), 1)

        if not url or not token:
            _logger.warning("BioCloud sync skipped: API URL or token is not configured.")
            return False

        headers = {"token": token, "Content-Type": "application/json"}

        if start_date or end_date:
            start = fields.Date.to_date(start_date) or fields.Date.to_date(end_date)
            end = fields.Date.to_date(end_date) or start
            attendances = self.search([('date', '>=', start), ('date', '<=', end)])
        elif self:
            attendances = self
        else:
            days_back = max(int(params.get_param('construction_attendance.fetch_days_back') or 2), 0)
            today = fields.Date.context_today(self)
            attendances = self.search([
                ('date', '>=', today - timedelta(days=days_back)),
                ('date', '<=', today),
            ])

        if not attendances:
            return True
        attendance_by_date = {att.date: att for att in attendances}
        sorted_dates = sorted(attendance_by_date)

        # Employee lookup by normalized badge (single query). Archived
        # employees are matched too: a punch of theirs still gets its line,
        # and the hr.attendance mirror is what leaves them out.
        Employee = self.env['hr.employee'].sudo().with_context(active_test=False)
        badge_map = {
            self._normalize_badge(emp.barcode): emp
            for emp in Employee.search([('barcode', '!=', False)])
        }

        # Existing lines indexed by (attendance, employee) to avoid rebuilding
        # the lookup on every request.
        existing_lines = {
            (line.external_id.id, line.employee_id.id): line
            for att in attendances
            for line in att.line_ids
            if line.employee_id
        }

        new_lines_by_attendance = defaultdict(list)
        synced_count = 0
        errors = []

        # Fetch in date-range batches instead of one request per day.
        for start in range(0, len(sorted_dates), batch_days):
            chunk = sorted_dates[start:start + batch_days]
            start_dt = datetime.combine(chunk[0], datetime.min.time())
            end_dt = datetime.combine(chunk[-1], datetime.max.time())

            try:
                response = requests.post(url, headers=headers, json={
                    "StartDate": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "EndDate": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }, timeout=timeout)

                if response.status_code != 200:
                    _logger.warning(
                        "BioCloud request failed (HTTP %s) for %s..%s",
                        response.status_code, chunk[0], chunk[-1])
                    continue

                payload = response.json()
                transactions = payload.get("message") or payload.get("data") or []
            except Exception as e:
                errors.append(str(e))
                _logger.exception(e)
                continue

            # Group punches per (badge, local date).
            groups = defaultdict(list)
            for trx in transactions:
                if (trx.get("VerifyType") or '').lower() == 'interruption':
                    continue

                verify_time = trx.get("VerifyTime") or trx.get("VerifyDate")
                badge = self._normalize_badge(trx.get("BadgeNumber"))
                device = trx.get("DeviceSerialNumber") or trx.get("DeviceSerial")

                if not verify_time or not badge:
                    continue

                try:
                    verify_dt = datetime.fromisoformat(verify_time)
                except (ValueError, TypeError):
                    continue

                if verify_dt.tzinfo is None:
                    verify_dt = site_tz(self.env).localize(verify_dt)

                verify_dt_utc = verify_dt.astimezone(pytz.utc)
                verify_date = verify_dt.astimezone(site_tz(self.env)).date()
                groups[(badge, verify_date)].append((verify_dt_utc, device or ''))

            # Distribute each punch group to the attendance of its local date.
            for (badge, verify_date), events in groups.items():
                attendance = attendance_by_date.get(verify_date)
                employee = badge_map.get(badge)
                if not attendance or not employee:
                    continue

                events.sort(key=lambda ev: ev[0])
                line_vals = {
                    'employee_id': employee.id,
                    'attendance_id': employee.barcode or '',
                    'first_punch': fields.Datetime.to_string(events[0][0]),
                    'last_punch': fields.Datetime.to_string(events[-1][0]),
                    'device_first_punch': fields.Datetime.to_string(events[0][0]),
                    'device_last_punch': fields.Datetime.to_string(events[-1][0]),
                    'punch_machine_id': events[0][1],
                    # Cleared on every sync - except for an archived employee,
                    # whose punch is kept and flagged for HR. The mirror to
                    # hr.attendance still leaves them out.
                    'error_note': self._archived_punch_note(employee, verify_date),
                }

                line = existing_lines.get((attendance.id, employee.id))
                if line:
                    vals = line_vals
                    if line.manual_override:
                        # Hand-edited punches are protected: refresh everything
                        # except Check In / Check Out. The device pair is not in
                        # that list on purpose - it is the machine's record, and
                        # a correction to the working values is exactly when it
                        # matters that it still says what the machine said.
                        vals = {k: v for k, v in line_vals.items()
                                if k not in ('first_punch', 'last_punch')}
                    line.write(vals)
                else:
                    new_lines_by_attendance[attendance.id].append((0, 0, line_vals))
                synced_count += 1

        # Create all new lines with a single write per attendance record.
        for attendance in attendances:
            commands = new_lines_by_attendance.get(attendance.id)
            if commands:
                attendance.write({'line_ids': commands})

        _logger.info("BioCloud Sync Done | %s synced | %s errors", synced_count, len(errors))
        return True

    # ------------------------------------------------------------
    # Mirror the punches into hr.attendance
    # ------------------------------------------------------------
    def transfer_to_hr_attendance(self):
        """Mirror the day's punches into hr.attendance.

        hr.attendance is where the punches live, so the name says that.
        """
        # Serialize everything that writes hr.attendance (this transfer + the
        # hr-sync helper) so they never delete/create the same rows at once.
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (HR_SYNC_LOCK,))

        # Resolve hr.employee (by normalized name) once, and process days
        # oldest-first so each hr.attendance is closed before the next.
        hr_lookup = self._hr_employee_lookup()
        for attendance in self.sorted('date'):
            # hr.attendance is strictly a mirror of real punches: before touching
            # anything, drop every record for this day that has no backing line
            # with a check-in, so someone who never punched can never keep (or
            # inherit) an hr.attendance.
            self._purge_orphan_hr_attendance(attendance, hr_lookup)

            hr_ctx = self._prepare_hr_attendance_sync(attendance, hr_lookup)
            for line in attendance.line_ids:
                # Every punched line on its own, whether or not its company ever
                # had a sheet. A company with no sheet still has its punches reach hr.attendance.
                self._sync_hr_attendance(line, hr_ctx)

    # ------------------------------------------------------------
    # Extension: mirror transferred punches into hr.attendance
    # ------------------------------------------------------------
    def _hr_employee_lookup(self):
        """Build the badge and name indexes of hr.employee, once per run.

        Badge is the reliable key: it survives duplicate and near-duplicate
        names, which is why it is tried first. Names stay as a fallback for the
        employees whose Badge ID is still empty.

        A key shared by two employees is ambiguous and therefore dropped from
        the index entirely -- guessing between them is how punches end up on the
        wrong person.
        """
        by_badge, by_name = {}, {}
        badge_dupes, name_dupes = set(), set()

        for emp in self.env['hr.employee'].sudo().search([]):
            badge = _normalize_badge(emp.barcode)
            if badge:
                if badge in by_badge:
                    badge_dupes.add(badge)
                by_badge[badge] = emp
            name = _normalize_name(emp.name)
            if name:
                if name in by_name:
                    name_dupes.add(name)
                by_name[name] = emp

        for badge in badge_dupes:
            _logger.warning("hr.employee: Badge ID '%s' is used by several "
                            "employees; matching by badge disabled for it", badge)
            del by_badge[badge]
        for name in name_dupes:
            del by_name[name]

        return {'by_badge': by_badge, 'by_name': by_name}

    def _match_hr_employee(self, line, lookup):
        """The hr.employee behind an attendance line.

        The line names it outright now - employee_id is an hr.employee - and
        hr_employee_id, which the leave lookup and the mirror read, is the same
        record. A line whose employee link was lost still
        falls through to its badge; what that finds is written back so the
        next run reads it straight off.
        """
        if line.hr_employee_id:
            return line.hr_employee_id
        employee = line.employee_id
        if not employee and lookup:
            badge = _normalize_badge(line.attendance_id)
            employee = lookup['by_badge'].get(badge) if badge else None
        if employee:
            line.sudo().hr_employee_id = employee.id
        return employee or None

    def _day_window_utc(self, day):
        """Return the [start, end) UTC datetimes covering a local attendance day."""
        local_start = site_tz(self.env).localize(datetime.combine(day, datetime.min.time()))
        day_start = local_start.astimezone(pytz.utc).replace(tzinfo=None)
        day_end = (local_start + timedelta(days=1)).astimezone(pytz.utc).replace(tzinfo=None)
        return day_start, day_end

    def _purge_orphan_hr_attendance(self, attendance, lookup):
        """Delete every hr.attendance on this day with no backing check-in line.

        A record is legitimate only when a line for the same employee/day has a
        real check-in from a non-inactive employee. A line without a check-in is
        an orphan and is removed, so hr.attendance never shows a punch for
        someone who did not punch.

        The purge only ever reaches employees this module actually tracks -- the
        ones with a line on this day. Anyone else (office staff checking in from
        the systray, a record another team entered by hand) is none of our
        business and is left alone.
        """
        owned_ids = set()
        legit_ids = set()
        for line in attendance.line_ids:
            employee = self._match_hr_employee(line, lookup)
            if not employee:
                continue
            owned_ids.add(employee.id)
            if line.first_punch and not _is_inactive(line.employee_id):
                legit_ids.add(employee.id)

        if not owned_ids:
            return

        day_start, day_end = self._day_window_utc(attendance.date)
        HrAttendance = self.env['hr.attendance'].sudo()
        records = HrAttendance.search([
            ('employee_id', 'in', list(owned_ids)),
            ('check_in', '>=', day_start), ('check_in', '<', day_end),
        ])
        orphans = records.filtered(lambda a: a.employee_id.id not in legit_ids)
        if not orphans:
            return
        try:
            with self.env.cr.savepoint():
                count = len(orphans)
                orphans.unlink()
                _logger.info("hr.attendance: purged %s orphan record(s) on %s",
                             count, attendance.date)
        except Exception as e:
            _logger.warning("hr.attendance orphan purge failed on %s: %s",
                            attendance.date, e)

    def _prepare_hr_attendance_sync(self, attendance, lookup):
        """Pre-load the per-day lookups needed to sync into hr.attendance.

        hr.employee is matched by Badge ID, falling back to the normalized name.
        Returns ``None`` when there is nothing to sync.

        Scope covers *every* line (not only punched ones), so an employee with no
        check-in still gets any stale hr.attendance of that day removed.
        """
        lines = attendance.line_ids
        if not lines:
            return None

        # In-scope employees for this day.
        emp_ids = set()
        for line in lines:
            emp = self._match_hr_employee(line, lookup)
            if emp:
                emp_ids.add(emp.id)
        if not emp_ids:
            return None

        # Day window in UTC (derived from the local site timezone).
        local_start = site_tz(self.env).localize(datetime.combine(attendance.date, datetime.min.time()))
        day_start = local_start.astimezone(pytz.utc).replace(tzinfo=None)
        day_end = (local_start + timedelta(days=1)).astimezone(pytz.utc).replace(tzinfo=None)

        HrAttendance = self.env['hr.attendance'].sudo()
        existing = HrAttendance.search([
            ('employee_id', 'in', list(emp_ids)),
            ('check_in', '>=', day_start),
            ('check_in', '<', day_end),
        ])
        # Keep *all* existing attendances per employee so re-syncing removes every
        # stale record before creating the fresh one.
        existing_by_employee = {}
        for att in existing:
            existing_by_employee[att.employee_id.id] = \
                existing_by_employee.get(att.employee_id.id, HrAttendance) | att

        return {
            'lookup': lookup,
            'existing_by_employee': existing_by_employee,
            'created_by_employee': {},
        }

    def _sync_hr_attendance(self, line, hr_ctx):
        """Replace the employee's attendance for this day with a fresh record.

        Writes only check_in / check_out. Overtime is NOT set here: Odoo's
        hr.attendance computes it from the employee's Working Schedule. Fully
        isolated in savepoints so one employee's hr.attendance problem can never
        stop the rest of the day being mirrored.
        """
        if not hr_ctx or not line.employee_id:
            return

        employee = self._match_hr_employee(line, hr_ctx['lookup'])
        if not employee:
            _logger.info("hr.attendance skipped: no hr.employee for badge '%s' / line %s",
                         line.attendance_id or '-', line.id)
            return

        HrAttendance = self.env['hr.attendance'].sudo()
        emp_id = employee.id
        created = hr_ctx['created_by_employee']

        # Remove any stale record for this employee/day up front (even if we skip
        # re-creating it below), so leftover / open records never block later days.
        if emp_id not in created:
            stale = hr_ctx['existing_by_employee'].pop(emp_id, None)
            if stale:
                try:
                    with self.env.cr.savepoint():
                        stale.unlink()
                except Exception as e:
                    _logger.warning("hr.attendance cleanup failed for '%s': %s",
                                    employee.display_name, e)

        # No check-in on the construction.attendance.line -> never mirror to hr.attendance
        # (any stale record for this employee/day was just removed above).
        if not line.first_punch:
            return

        # An archived employee is out of the daily attendance entirely: never
        # give them an hr.attendance, and any stale one for the day was already
        # removed above. Someone on approved leave who punched anyway is NOT in
        # here - the punch is real, and hr.leave already says they were away.
        if _is_inactive(line.employee_id):
            return

        # Without a real check-out, close the attendance at the check-in itself:
        # worked time stays 0 and no *open* record is left behind (an open record
        # would block every later day via Odoo's "hasn't checked out" rule).
        #
        # What counts as "no check-out" is the line's own rule: a second tap
        # within MISSING_CHECKOUT_GAP_MINUTES is the same punch logged twice, not
        # a worked session. Reading missing_checkout keeps hr.attendance and the
        # line in agreement -- otherwise a double tap two minutes apart is a
        # missing check-out on the line but two worked minutes in hr.attendance.
        if line.missing_checkout:
            check_out = line.first_punch
        else:
            check_out = line.last_punch

        base_vals = {'check_in': line.first_punch, 'check_out': check_out}
        # Read the name now. Entering the savepoint flushes, so by the time the
        # handler runs the transaction may already be aborted, and reading a
        # field there raises InFailedSqlTransaction on top of the real error -
        # which is then the one the user sees. A warning that hides what it is
        # warning about is worse than no warning, and that is how a foreign key
        # complaint reached somebody's screen as a transaction error.
        who = employee.display_name
        try:
            with self.env.cr.savepoint():
                if emp_id in created:
                    # Same employee already handled in this run: refresh it.
                    attendance = created[emp_id]
                    attendance.write(base_vals)
                else:
                    attendance = HrAttendance.create(dict(base_vals, employee_id=emp_id))
                    created[emp_id] = attendance
        except Exception as e:
            _logger.warning("hr.attendance sync failed for '%s': %s", who, e)
            return


# ------------------------------------------------------------
# Attendance Line
# ------------------------------------------------------------
# Who may set an attendance line's project by hand.
PROJECT_EDITOR_GROUPS = (
    'construction_attendance.group_construction_time_keeper',
    'construction_attendance.group_construction_hr_admin',
    'base.group_system',
)


class ConstructionAttendanceLine(models.Model):
    _name = "construction.attendance.line"
    _description = "Attendance Line"
    _inherit = ['mail.thread', 'mail.activity.mixin']

    external_id = fields.Many2one('construction.attendance', ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string="Employee", index=True)
    # The photo, read off hr.employee. Related and not stored: a day has four
    # hundred lines and a copy of every face on each of them would be the
    # biggest thing in the table for the least important column. The small
    # size, because it is looked at as an avatar - on the form beside the
    # name, in the list beside the row - and a full-size portrait there is
    # a slow list.
    employee_avatar = fields.Image(
        string="Photo", related='employee_id.image_128', readonly=True)
    hr_employee_id = fields.Many2one(
        'hr.employee', string="HR Employee", index=True,
        help="The Odoo employee this punch belongs to. Resolved once from the "
             "Badge ID and then kept, so no later run has to guess by name.")
    company_id = fields.Many2one('res.company', compute="_compute_company", store=True)
    attendance_id = fields.Char()
    # --- Presentation-only related fields (no business logic; enable reporting/grouping) ---
    date = fields.Date(related='external_id.date', store=True, index=True, string="Date")
    attendance_type = fields.Selection(related='external_id.type', store=True, string="Day Type")
    project_id = fields.Many2one(
        'project.project', compute="_compute_project", store=True, readonly=False,
        tracking=True)
    punch_machine_id = fields.Char()
    first_punch = fields.Datetime(string="Check In", tracking=True)
    last_punch = fields.Datetime(string="Check Out", tracking=True)
    # What the machine actually recorded, written by the BioCloud sync and by
    # nothing else. first_punch / last_punch above are the working values a
    # time keeper may correct; these stay as the device reported them, so the
    # correction and the evidence it corrected can be read side by side.
    device_first_punch = fields.Datetime(string="Punch In (Device)", readonly=True)
    device_last_punch = fields.Datetime(string="Punch Out (Device)", readonly=True)
    total_time = fields.Float(compute="_compute_worktime", store=True)
    total_ot = fields.Float(compute="_compute_worktime", store=True)
    absent = fields.Boolean(compute="_compute_absent", store=True)
    staff = fields.Boolean(compute="_compute_staff", store=True)
    on_leave = fields.Boolean(compute="_compute_on_leave", store=True)
    # Head office is what the employee IS, read from the Workforce field on
    # hr.employee - not a guess made from the badge column being empty.
    #
    # It used to be the guess. "No badge, not on leave, not archived" was
    # taken to mean head office, and for a while it was a fair proxy: office
    # staff were the people who did not clock in. It stopped being one the
    # moment a labourer arrived on site before his badge was registered - he
    # went into the head office count that day, and the head office count is
    # the one the payroll office reads. The Workforce field is the
    # classification that payroll already trusts for who is on the staff sheet
    # and who is paid overtime; this reads the same one.
    head_office_staff = fields.Boolean(
        string="Head office staff", compute="_compute_head_office_staff", store=True,
        help="The employee's Workforce is Office / Engineer Staff. Handled by "
             "the monthly staff attendance sheet rather than by punches.")
    missing_checkout = fields.Boolean(
        string="Missing Check-Out", compute="_compute_missing_checkout", store=True,
        help="Checked in but never checked out: a single punch was recorded, so "
             "the check-out equals the check-in.")
    manual_override = fields.Boolean(
        string="Manual Override", copy=False, readonly=True,
        help="Turns on automatically the moment Check In or Check Out is edited "
             "by hand. While on, the BioCloud sync never overwrites this line's "
             "punches. This lock is permanent and cannot be turned off.")
    # The same lock as Manual Override, for the project and for nothing else:
    # a line can have its project set by hand while its punches still follow
    # the machine, and the other way round.
    project_override = fields.Boolean(
        string="Manual Project", copy=False, readonly=True,
        help="Turns on automatically the moment the Project is changed by "
             "hand. While on, the project no longer follows the punch machine: "
             "the BioCloud sync and every other action leave it as it was set. "
             "This lock is permanent and cannot be turned off.")
    error_note = fields.Text()

    @api.depends('employee_id.company_id')
    def _compute_company(self):
        for rec in self:
            rec.company_id = rec.employee_id.company_id.id if rec.employee_id else False

    @api.depends('punch_machine_id')
    def _compute_project(self):
        # Resolve the machine -> project map once for the whole recordset.
        mapping = self.env['construction.attendance.machine'].get_machine_project_map()
        for rec in self:
            if rec.project_override:
                # Set by hand: the machine no longer decides it.
                continue
            rec.project_id = mapping.get(rec.punch_machine_id, False)

    @api.depends('first_punch', 'last_punch', 'attendance_type')
    def _compute_worktime(self):
        """Compute regular time (capped at the standard day) and overtime.

        On off days (Friday) there is no standard shift: every worked hour is
        overtime, so regular time stays 0.
        """
        tz = site_tz(self.env)
        for rec in self:
            worked = _net_worked_hours(rec.first_punch, rec.last_punch, tz)
            if rec.attendance_type == 'Off Day':
                rec.total_time = 0.0
                rec.total_ot = worked
            else:
                rec.total_time = min(worked, STANDARD_WORK_HOURS)
                rec.total_ot = max(worked - STANDARD_WORK_HOURS, 0.0)

    @api.depends('first_punch', 'last_punch')
    def _compute_missing_checkout(self):
        """A check-in with no real check-out.

        The importer stores last_punch as the day's last event, so a single
        punch leaves last_punch equal to (or a minute or two after) first_punch.
        Anything within MISSING_CHECKOUT_GAP of the check-in is treated as the
        same punch -> a missing check-out.
        """
        threshold = timedelta(minutes=MISSING_CHECKOUT_GAP_MINUTES)
        for rec in self:
            rec.missing_checkout = bool(rec.first_punch) and (
                not rec.last_punch
                or (rec.last_punch - rec.first_punch) <= threshold)

    @api.depends('first_punch', 'on_leave', 'external_id', 'attendance_id', 'employee_id')
    def _compute_absent(self):
        for rec in self:
            emp = rec.employee_id
            # Never count as absent: on leave for this day (from an approved
            # hr.leave), no attendance id (badge), or the employee is archived.
            exempt = (
                rec.on_leave
                or not rec.attendance_id
                or _is_off_roster(emp)
            )
            if exempt:
                rec.absent = False
            elif rec.external_id and rec.external_id.date and rec.external_id.date.weekday() == 4:
                # Friday off-day: never counted as absent.
                rec.absent = False
            else:
                rec.absent = not bool(rec.first_punch)

    @api.depends('employee_id.construction_is_office_staff')
    def _compute_head_office_staff(self):
        # Not "and not on leave": an office employee on leave is still office.
        # The old exclusion existed so that the day's four counts would add up
        # to the headcount, and they no longer need to - present is counted
        # from the punches now, not left over from the others.
        for rec in self:
            rec.head_office_staff = bool(rec.employee_id.construction_is_office_staff)

    @api.depends('employee_id.construction_is_office_staff')
    def _compute_staff(self):
        for rec in self:
            rec.staff = rec.employee_id.construction_is_office_staff if rec.employee_id else False

    @api.depends('hr_employee_id', 'date')
    def _compute_on_leave(self):
        """On leave on THIS day, from the approved Time Off records.

        A day is a leave day when an APPROVED hr.leave of a non-sick type
        covers it. Sick leave is excluded because payroll settles it as a
        paid/unpaid split, not as absence from the roster.

        It deliberately does not count other states:

        - it never looks at 'confirm' or 'validate1'. A request awaiting a
          signature is not a granted leave, and treating it as one would pay
          for days nobody approved.
                """
        live = self.filtered(lambda r: r.hr_employee_id and r.date)
        for rec in self - live:
            # Nothing to match on: hold whatever is stored rather than
            # inventing a value for it.
            rec.on_leave = rec.on_leave if rec.date else False
        if not live:
            return

        dates = live.mapped('date')
        leaves = self.env['hr.leave'].sudo().search([
            ('employee_id', 'in', live.hr_employee_id.ids),
            ('state', '=', APPROVED_LEAVE_STATE),
            ('request_date_from', '<=', max(dates)),
            ('request_date_to', '>=', min(dates)),
        ])
        spans = defaultdict(list)
        for leave in leaves:
            if _is_sick_leave_type(leave.holiday_status_id):
                continue
            if not (leave.request_date_from and leave.request_date_to):
                continue
            spans[leave.employee_id.id].append(
                (leave.request_date_from, leave.request_date_to))
        for rec in live:
            rec.on_leave = any(
                start <= rec.date <= stop
                for start, stop in spans.get(rec.hr_employee_id.id, ()))

    # ------------------------------------------------------------
    # Audit trail & notifications on manual punch edits
    # ------------------------------------------------------------
    def write(self, vals):
        """Notify the HR Admin when Check In / Check Out is edited manually.

        Field tracking (``tracking=True``) already records the change in the
        chatter (who / old / new / when). Here we additionally push a
        notification to the HR administrators. Automated BioCloud writes carry
        ``skip_punch_notification`` and are ignored.
        """
        punch_fields = {'first_punch', 'last_punch'}
        manual_edit = bool(punch_fields & vals.keys()) and not self.env.context.get('skip_punch_notification')

        # Manual Override is a one-way lock: a hand-edited punch turns it on and
        # from then on the BioCloud sync leaves this line's Check In / Check Out
        # alone. It can never be turned back off.
        if manual_edit:
            vals = dict(vals, manual_override=True)
        elif not vals.get('manual_override', True):
            vals = {k: v for k, v in vals.items() if k != 'manual_override'}

        # The project has its own one-way lock. A computed value never comes
        # through write(), so a project in vals is always somebody's choice;
        # the lines it really changes on keep it from then on.
        if not vals.get('project_override', True):
            vals = {k: v for k, v in vals.items() if k != 'project_override'}
        project_set = self.browse()
        if 'project_id' in vals and not self.env.su and not any(
                self.env.user.has_group(xmlid) for xmlid in PROJECT_EDITOR_GROUPS):
            raise AccessError(_("Only a Time Keeper, a Construction HR Admin or an "
                                "administrator can change the project of an "
                                "attendance line."))
        if 'project_id' in vals and not vals.get('project_override'):
            new_project = vals['project_id'] or False
            project_set = self.filtered(
                lambda rec: not rec.project_override and rec.project_id.id != new_project)

        notify = manual_edit
        previous = {}
        if notify:
            previous = {rec.id: (rec.first_punch, rec.last_punch) for rec in self}

        res = super().write(vals)

        if project_set:
            super(ConstructionAttendanceLine, project_set).write({'project_override': True})
        if notify:
            self._notify_punch_change(previous)
        return res

    def _notify_punch_change(self, previous):
        """Send an HR-admin notification summarising each punch change.

        Runs with ``sudo()`` so a time keeper (who may lack read access to the
        employee model or the HR Admin group membership) can still trigger the
        notification without hitting an access error. The message author stays
        the real editor.
        """
        hr_admin = self.env.ref('construction_attendance.group_construction_hr_admin', raise_if_not_found=False)
        if not hr_admin:
            return
        partner_ids = group_users(hr_admin.sudo()).partner_id.ids
        if not partner_ids:
            return

        editor = self.env.user.display_name
        for rec in self:
            rec_sudo = rec.sudo()
            old_in, old_out = previous.get(rec.id, (False, False))
            if old_in == rec_sudo.first_punch and old_out == rec_sudo.last_punch:
                continue  # nothing actually changed

            employee = rec_sudo.employee_id.display_name or rec_sudo.attendance_id or _('Unknown')
            body = Markup(
                "<p><b>Attendance punch modified</b></p>"
                "<ul>"
                "<li><b>Employee:</b> %(employee)s</li>"
                "<li><b>Date:</b> %(date)s</li>"
                "<li><b>Check In:</b> %(old_in)s &#8594; %(new_in)s</li>"
                "<li><b>Check Out:</b> %(old_out)s &#8594; %(new_out)s</li>"
                "<li><b>Modified by:</b> %(editor)s</li>"
                "</ul>"
            ) % {
                'employee': employee,
                'date': rec_sudo.date or '-',
                'old_in': self._format_punch(old_in),
                'new_in': self._format_punch(rec_sudo.first_punch),
                'old_out': self._format_punch(old_out),
                'new_out': self._format_punch(rec_sudo.last_punch),
                'editor': editor,
            }
            rec_sudo.message_notify(
                partner_ids=partner_ids,
                subject=_("Attendance punch modified: %s") % employee,
                body=body,
            )

    def _format_punch(self, value):
        """Render a stored UTC punch in local (site) time for humans."""
        if not value:
            return '-'
        return pytz.utc.localize(value).astimezone(site_tz(self.env)).strftime('%Y-%m-%d %H:%M:%S')

            