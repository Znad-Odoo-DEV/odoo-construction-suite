# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, models, fields, api, _
from odoo.exceptions import AccessError
from datetime import date, timedelta, datetime
from collections import defaultdict
from markupsafe import Markup
import functools
import json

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
    name = (env['ir.config_parameter'].sudo().get_str('construction_attendance.site_tz')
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


def _as_odoobot(method):
    """Run an automated job as OdooBot.

    What the job posts, and the tracking of what it changes, then shows
    OdooBot and not a person. Without it they show the user of the request
    the job runs in: a staging branch starts its scheduled actions through a
    request of a user, and an ADMS machine posts through a public one. The
    project a punch brings to a line is a tracked computed field, computed
    when the changes are flushed, so the job flushes them itself, as OdooBot
    and with tracking on, before it returns."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        # Superuser as well, as these jobs read and write every company's
        # lines: the scheduled actions already ran so.
        bot = self.with_user(SUPERUSER_ID).sudo()
        result = method(bot, *args, **kwargs)
        bot.with_context(tracking_disable=False, mail_notrack=False).env.flush_all()
        return result
    return wrapper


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
# Daily follow-up: absences in a row that HR hears about. The first count is
# a setting; seven is told as well, the number of days the UAE Labour Law
# (Art. 44) sets for leaving without notice after an absence without reason.
DEFAULT_ABSENCE_DAYS = 3
LEGAL_ABSENCE_DAYS = 7
# Rows listed in one message; the rest are found with the day's filters.
FOLLOW_UP_MAX_ROWS = 60
# BioCloud punch log. A machine whose clock was reset (a power cut puts
# it back to 1970) stamps its punches with that date; BioCloud is read by the
# punch's own date, so such punches are asked for separately, by date range:
# before the valid year, or more than a day ahead. The check runs on the first
# sync of each hour (minute below this), so no parameter is written every hour.
CLOCK_CHECK_MINUTE = 10
CLOCK_FUTURE_DAYS = 3650
# A badge that matches no employee is told at once only for a recent punch; a
# replay of an old month does not ring for every old badge.
NEW_BADGE_ALERT_DAYS = 2
# Nightly re-sync of the days before today, for the punches a machine uploads
# late; the 10-minute sync reads only the last days.
DEFAULT_SWEEP_DAYS = 14
# Night shift. For somebody on a working schedule marked Night Shift,
# or punching on a machine of a site whose working hours are one, a punch
# before this local hour belongs to the day before: the night is one line.
NIGHT_DAY_CHANGE_HOUR = 12
# A night crosses midnight, so the afternoon rule of the break cannot apply:
# a night at least this long has the break deducted.
NIGHT_BREAK_MIN_HOURS = 6.0
# Day status: less than this many hours worked is a half day.
HALF_DAY_HOURS = 4.0
# The quick sync every two minutes reads this many minutes back.
FAST_SYNC_MINUTES = 15
# A machine whose clock was wrong marks the lines with no punch, on the days
# it took the punches, for this many days back at most.
CLOCK_ISSUE_MAX_DAYS = 3
# The usual site of somebody with no punch: his last punched day this far back.
USUAL_SITE_DAYS = 14
# Several sites: a stay shorter than this on a site (a tap on another site's
# machine on the way) is not a site of the day; its time stays with the site
# around it.
SITE_MIN_MINUTES = 15

# ---------------------------------------------------------------------------
# On-leave: which Time Off types make a day a leave day
# ---------------------------------------------------------------------------
# Every APPROVED hr.leave marks its days on leave EXCEPT sick leave, which is
# handled by the payroll as a paid/unpaid split rather than as absence from the
# roster. Matched on the type's name, lower-cased and stripped, because
# hr.work.entry.type offers no other stable handle - renaming a type therefore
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
    first_local = pytz.utc.localize(first_punch).astimezone(tz)
    if last_local.date() > first_local.date():
        # A night shift ends the next morning: its break is taken when the
        # night is long enough to have one.
        if hours >= NIGHT_BREAK_MIN_HOURS:
            hours -= BREAK_HOURS
    elif last_local.hour >= BREAK_AFTER_LOCAL_HOUR:
        hours -= BREAK_HOURS

    return max(hours, 0.0)


def _work_day(local_dt, employee_id, serial, night):
    """The day a punch counts for: its own local date, or the day before for
    a punch before noon of somebody on a night shift (``night`` is what
    ConstructionAttendance._construction_night_context returns: the employees on a night
    schedule and the serials of the machines of the night sites)."""
    day = local_dt.date()
    if night and local_dt.hour < NIGHT_DAY_CHANGE_HOUR and (
            employee_id in night[0] or (serial and serial in night[1])):
        return day - timedelta(days=1)
    return day


def _site_segments(site_split):
    """[(project id, share)] from a line's Several Sites value, in the order
    of the day; [] when the line has none or the value cannot be read."""
    if not site_split:
        return []
    try:
        return [(int(project), float(share)) for project, share in json.loads(site_split)]
    except (ValueError, TypeError):
        return []


def _split_hours(segments, regular, overtime):
    """[(project id, regular, overtime)] of a day worked on several sites.

    Each site gets its share of the day's hours, in the order of the day: the
    regular hours are the first ones, the overtime the last ones. A site met
    twice gets both parts. The totals stay exactly ``regular`` and
    ``overtime``: the last site takes what is left."""
    total = regular + overtime
    result = {}
    left = regular
    for project, share in segments:
        hours = total * share
        part = min(hours, left)
        left -= part
        acc = result.setdefault(project, [0.0, 0.0])
        acc[0] += part
        acc[1] += hours - part
    if not result:
        return []
    projects = list(result)
    last = projects[-1]
    result[last][0] = max(regular - sum(result[p][0] for p in projects[:-1]), 0.0)
    result[last][1] = max(overtime - sum(result[p][1] for p in projects[:-1]), 0.0)
    return [(p, result[p][0], result[p][1]) for p in projects]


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
    head_office_count = fields.Integer(string="Head Office", compute="_compute_line_stats",
                                       help="Lines of employees whose Employee Type is Employee "
                                            "(office / engineer staff).")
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
                 'line_ids.employee_type', 'line_ids.first_punch')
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
            rec.head_office_count = len(lines.filtered(lambda l: l.employee_type == 'employee'))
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
            domain += [('employee_type', '=', 'employee')]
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

    def run_hourly_transfer(self):
        """Hourly entry point: mirror today alone into hr.attendance.

        The punches arrive every few minutes but the daily transfer mirrors
        them into hr.attendance once a day, so the Employees cards could not
        show who is in. Today is mirrored every hour as well: a check-in with
        no check-out is open (present, green) and closes when the check-out
        punch arrives. The daily run still rewrites yesterday and today and
        looks over the older days.

        Past midnight, before the first punch of the day, there is no sheet
        for today yet; if a record is still open from before, yesterday is
        mirrored again instead, which closes it.
        """
        today = datetime.now(site_tz(self.env)).date()
        days = self.search([('date', '=', today)])
        if not days:
            today_start, _today_end = self._day_window_utc(today)
            if self.env['hr.attendance'].sudo().search_count([
                    ('check_out', '=', False), ('check_in', '<', today_start)], limit=1):
                days = self.search([('date', '=', today - timedelta(days=1))])
        if days:
            days.transfer_to_hr_attendance()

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
            days_back = self.env['ir.config_parameter'].sudo().get_int(
                self.CATCH_UP_DAYS_PARAM) or self.CATCH_UP_DAYS_DEFAULT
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
        self.env['ir.config_parameter'].sudo().set_str(
            'construction_attendance.last_catch_up',
            "%s missing=%s stale=%s fixed=%s still_missing=%s" % (
                today, result['missing'], result['stale'], result['fixed'], result['still_missing']))
        return result

    # ------------------------------------------------------------
    # Daily follow-up: missing check-outs and absences in a row
    # ------------------------------------------------------------
    @api.model
    @_as_odoobot
    def _construction_daily_follow_up(self):
        """Morning job: yesterday's missing check-outs, the employees whose
        absence in a row reached the alert count, and the badges that punched
        and match no employee, one message per company to its time keepers
        and the HR administrators. Off with the alerts switch in Settings."""
        Machine = self.env['construction.attendance.machine']
        today = pytz.utc.localize(fields.Datetime.now()).astimezone(site_tz(self.env)).date()
        day = today - timedelta(days=1)
        # Before the absences are counted, and with the alerts off as well:
        # payroll reads the mark.
        self._construction_guarded(self._construction_mark_machine_offline, day)
        if not Machine._construction_alerts_on():
            return
        self._construction_machine_issue_digest(day)
        self._construction_missing_checkout_digest(day)
        self._construction_absence_streak_alert(day)
        self._construction_unknown_badge_digest(day)

    @api.model
    def _construction_mark_machine_offline(self, day):
        """Mark Machine Offline the absent lines of ``day`` of the people whose
        usual site had no punch at all that day while other machines had: the
        site's machine was off (power, network), not its whole crew away.

        The usual site is the project of the person's last punched line in the
        USUAL_SITE_DAYS days before. A site with another machine that punched
        that day is not off. Nothing is marked on a day with no punch on any
        machine: that is BioCloud or the sync, which the sync's own alert
        tells. Returns the lines marked."""
        Line = self.env['construction.attendance.line'].sudo().with_context(**SYNC_CONTEXT)
        Punch = self.env['construction.attendance.punch'].sudo()
        punched = {serial for (serial,) in Punch._read_group(
            [('local_date', '=', day), ('clock_error', '=', False)], ['serial'])}
        if not punched:
            return Line.browse()
        machines = self.env['construction.attendance.machine'].sudo().search(
            [('project_id', '!=', False)])
        working = {m.project_id.id for m in machines if m.machine_id in punched}
        off = {m.project_id.id for m in machines if m.machine_id not in punched} - working
        if not off:
            return Line.browse()
        absent = Line.search([
            ('date', '=', day), ('absent', '=', True),
            ('machine_issue', '=', False), ('employee_id', '!=', False),
        ])
        absent = self._construction_working_lines(absent)
        if not absent:
            return Line.browse()
        usual = {}
        for line in Line.search([
                ('employee_id', 'in', absent.employee_id.ids),
                ('date', '>=', day - timedelta(days=USUAL_SITE_DAYS)), ('date', '<', day),
                ('first_punch', '!=', False), ('project_id', '!=', False)],
                order='date desc, id desc'):
            usual.setdefault(line.employee_id.id, line.project_id.id)
        marked = absent.filtered(lambda l: usual.get(l.employee_id.id) in off)
        if marked:
            marked.write({'machine_issue': 'offline'})
        return marked

    @api.model
    def _construction_machine_issue_digest(self, day):
        """The lines of ``day`` not counted absent because of a machine
        problem, one message per company, so HR settles each one."""
        lines = self.env['construction.attendance.line'].sudo().search([
            ('date', '=', day), ('machine_issue', '!=', False), ('first_punch', '=', False),
        ], order='project_id, employee_id')
        if not lines:
            return
        Machine = self.env['construction.attendance.machine']
        sheet = lines[0].external_id
        labels = dict(lines._fields['machine_issue']._description_selection(self.env))
        for company, company_lines in lines.grouped('company_id').items():
            rows = [(line.employee_id.display_name, labels.get(line.machine_issue, '-'))
                    for line in company_lines]
            Machine._construction_notify(
                self.env._("Not counted absent on %(day)s, machine problem: %(count)s",
                           day=day.strftime('%d/%m/%Y'), count=len(rows)),
                Markup('<p>%s</p>%s<p>%s</p>') % (
                    self.env._("These employees have no punch on %(day)s, but the machine of "
                               "their site was off or its clock was wrong, so they are not "
                               "counted absent:", day=day.strftime('%d/%m/%Y')),
                    self._construction_follow_up_table(
                        [self.env._("Employee"), self.env._("Machine Problem")], rows),
                    self.env._("Check with the site: set the Check In and Check Out of whoever "
                               "worked, and clear Machine Problem on whoever did not, so the "
                               "day counts as absent (filter Machine Problem)."),
                ),
                Machine._construction_alert_users(company or None), record=sheet)

    @api.model
    def _construction_follow_up_table(self, headers, rows):
        head = Markup('').join(Markup('<th style="text-align:left;padding:2px 8px">%s</th>') % h
                               for h in headers)
        body = Markup('').join(
            Markup('<tr>%s</tr>') % Markup('').join(
                Markup('<td style="padding:2px 8px">%s</td>') % cell for cell in row)
            for row in rows[:FOLLOW_UP_MAX_ROWS])
        table = Markup('<table><tr>%s</tr>%s</table>') % (head, body)
        if len(rows) > FOLLOW_UP_MAX_ROWS:
            table += Markup('<p>%s</p>') % self.env._(
                "... and %(count)s more.", count=len(rows) - FOLLOW_UP_MAX_ROWS)
        return table

    @api.model
    def _construction_missing_checkout_digest(self, day):
        """The lines of ``day`` with a check-in and no check-out, so the time
        keepers correct them before payroll reads the day."""
        sheet = self.sudo().search([('date', '=', day)], limit=1)
        if not sheet:
            return
        Machine = self.env['construction.attendance.machine']
        lines = self.env['construction.attendance.line'].sudo().search([
            ('external_id', '=', sheet.id),
            ('missing_checkout', '=', True),
            ('employee_id.active', '=', True),
        ], order='project_id, employee_id')
        for company, company_lines in lines.grouped('company_id').items():
            rows = [(line.employee_id.display_name, line.project_id.display_name or '-',
                     Machine._construction_local(line.first_punch))
                    for line in company_lines]
            Machine._construction_notify(
                self.env._("Missing check-out on %(day)s: %(count)s",
                           day=day.strftime('%d/%m/%Y'), count=len(rows)),
                Markup('<p>%s</p>%s<p>%s</p>') % (
                    self.env._("These employees checked in on %(day)s and never checked out:",
                               day=day.strftime('%d/%m/%Y')),
                    self._construction_follow_up_table(
                        [self.env._("Employee"), self.env._("Project"), self.env._("Check In")],
                        rows),
                    self.env._("Correct their Check Out on the day (filter Missing Check-Out) "
                               "before payroll reads it: until then the day counts no hours."),
                ),
                Machine._construction_alert_users(company or None), record=sheet)

    @api.model
    def _construction_unknown_badge_digest(self, day):
        """The badges that punched on ``day`` and match no employee, one
        message per company of the machine's project: until each is put on
        an employee (or removed from the machine), its punches reach no line."""
        punches = self.env['construction.attendance.punch'].sudo().search([
            ('local_date', '=', day), ('employee_id', '=', False),
            ('clock_error', '=', False)], order='punch_time, id')
        if not punches:
            return
        Machine = self.env['construction.attendance.machine']
        sheet = self.sudo().search([('date', '=', day)], limit=1)
        by_company = defaultdict(list)
        for punch in punches:
            by_company[punch.machine_id.project_id.company_id].append(punch)
        for company, company_punches in by_company.items():
            groups = defaultdict(list)
            for punch in company_punches:
                groups[(punch.badge, punch.serial)].append(punch)
            rows = []
            for (badge, serial), items in groups.items():
                machine = items[0].machine_id
                rows.append((
                    badge, items[0].bio_name or '-',
                    machine._construction_label() if machine else (items[0].device_alias or serial),
                    len(items),
                    "%s - %s" % (Machine._construction_local(items[0].punch_time)[11:],
                                 Machine._construction_local(items[-1].punch_time)[11:]),
                ))
            badges = {badge for badge, _serial in groups}
            Machine._construction_notify(
                self.env._("Unknown badges on %(day)s: %(count)s",
                           day=day.strftime('%d/%m/%Y'), count=len(badges)),
                Markup('<p>%s</p>%s<p>%s</p>') % (
                    self.env._("These badges punched on %(day)s and match no employee:",
                               day=day.strftime('%d/%m/%Y')),
                    self._construction_follow_up_table(
                        [self.env._("Badge"), self.env._("Name on the Machine"),
                         self.env._("Machine"), self.env._("Punches"), self.env._("First - Last")],
                        rows),
                    self.env._(
                        "A badge of an employee goes in the Badge ID of the employee; then "
                        "sync the day and the punches reach the attendance. A badge nobody "
                        "knows should be checked on the machine: who enrolled it, and with "
                        "which rights."),
                ),
                Machine._construction_alert_users(company or None), record=sheet or None)

    @api.model
    def _construction_absence_streak_alert(self, day):
        """The employees absent on ``day`` whose absence in a row, counted on
        their company's working days (Fridays and public holidays left out,
        approved leave breaks it), has just reached the alert count, or seven.
        Each count is told once: on the morning after the day it is reached."""
        params = self.env['ir.config_parameter'].sudo()
        first = max(params.get_int('construction_attendance.absence_alert_days',
                                   DEFAULT_ABSENCE_DAYS), 1)
        marks = {first, LEGAL_ABSENCE_DAYS} if first < LEGAL_ABSENCE_DAYS else {first}
        depth = max(marks)

        Line = self.env['construction.attendance.line'].sudo()
        absent = Line.search([
            ('date', '=', day), ('absent', '=', True),
            ('employee_type', '!=', 'employee'), ('employee_id.active', '=', True),
        ])
        if not absent:
            return
        # Far enough back for the deepest count with its Fridays and holidays.
        start = day - timedelta(days=depth * 2 + 14)
        by_employee = defaultdict(dict)
        for line in Line.search([('employee_id', 'in', absent.employee_id.ids),
                                 ('date', '>=', start), ('date', '<=', day)]):
            by_employee[line.employee_id.id][line.date] = line

        Machine = self.env['construction.attendance.machine']
        working = {}

        def works(company, d):
            key = (company.id, d)
            if key not in working:
                working[key] = Machine._construction_is_working_day(company, d)
            return working[key]

        hits = defaultdict(list)
        for line in absent:
            employee = line.employee_id
            company = employee.company_id or self.env.company
            if not works(company, day) or line.attendance_type == 'Off Day':
                continue
            streak, since, d = 0, day, day
            while d >= start and streak <= depth:
                other = by_employee[employee.id].get(d)
                # A day off of the company, or a day the sheet marks off.
                if works(company, d) and not (other and other.attendance_type == 'Off Day'):
                    if not other or not other.absent:
                        break
                    streak, since = streak + 1, d
                d -= timedelta(days=1)
            if streak in marks:
                hits[employee.company_id].append((line, streak, since))

        for company, items in hits.items():
            rows = [(line.employee_id.display_name, str(streak), since.strftime('%d/%m/%Y'),
                     line.project_id.display_name or '-')
                    for line, streak, since in sorted(items, key=lambda i: -i[1])]
            body = Markup('<p>%s</p>%s') % (
                self.env._("These employees have been absent, without approved leave, "
                           "on the working days in a row shown:"),
                self._construction_follow_up_table(
                    [self.env._("Employee"), self.env._("Days in a Row"),
                     self.env._("Since"), self.env._("Project")], rows))
            if any(streak >= LEGAL_ABSENCE_DAYS for _l, streak, _s in items):
                body += Markup('<p>%s</p>') % self.env._(
                    "Seven days in a row is the absence after which the UAE Labour Law "
                    "(Art. 44) allows ending the contract without notice. HR decides; "
                    "check first that no leave or sick note is missing.")
            Machine._construction_notify(
                self.env._("Absent days in a row: %(count)s employee(s)", count=len(rows)),
                body, Machine._construction_alert_users(company or None))

    # ------------------------------------------------------------
    # Line population
    # ------------------------------------------------------------
    def _populate_lines(self):
        """Create one empty line per active employee.

        The roster is hr.employee: everyone not archived, whichever company.
        Employees are de-duplicated by Badge ID, so two records carrying the
        same badge never produce two lines for the same person. ``company_id``
        and ``employee_type`` are computed from ``employee_id`` and therefore do not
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
    def _construction_changed_line_vals(line, vals):
        """Only the values that differ from what the line holds.

        The sync runs every 10 minutes over the last days, so most of its
        writes would set what is already there, and every write of a punch
        recomputes the line's worked time, overtime and absence."""
        changed = {}
        for name, value in vals.items():
            field = line._fields[name]
            current = line[name]
            if field.type == 'many2one':
                current = current.id
            elif field.type == 'datetime':
                current = fields.Datetime.to_string(current) if current else False
            if (current or False) != (value or False):
                changed[name] = value
        return changed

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
    # Machines that send their punches straight to Odoo (ADMS)
    # ------------------------------------------------------------
    @api.model
    def _construction_sheet_for(self, day):
        """The attendance sheet of a local day; created when it is missing.

        The way create_daily_attendance makes the sheet of one date. Called as
        superuser by whoever writes punches (the mobile check-in, the ADMS
        push): the person punching needs no right on the sheets payroll reads.
        """
        sheet = self.search([('date', '=', day)], limit=1)
        if not sheet:
            sheet = self.create({
                'name': str(day), 'date': day,
                'type': 'Off Day' if day.weekday() == 4 else 'Regular Day',
            })
        return sheet

    @api.model
    @api.model
    def _construction_night_context(self):
        """Who works nights, for _work_day: (the ids of the employees whose
        working schedule is marked Night Shift, the serials of the machines of
        the projects whose Site Working Hours are one). None when no schedule
        is marked, which spares every other search."""
        calendars = self.env['resource.calendar'].sudo().with_context(active_test=False).search(
            [('construction_night_shift', '=', True)])
        if not calendars:
            return None
        employees = self.env['hr.employee'].sudo().with_context(active_test=False).search(
            [('resource_calendar_id', 'in', calendars.ids)])
        machines = self.env['construction.attendance.machine'].sudo().with_context(active_test=False).search(
            [('project_id.construction_resource_calendar_id', 'in', calendars.ids)])
        return (frozenset(employees.ids),
                frozenset(serial for serial in machines.mapped('machine_id') if serial))

    @staticmethod
    def _construction_site_split(events, project_by_serial):
        """The share of the day spent on each site, as stored on the line
        (Several Sites): a JSON list of [project id, share] in the order of the
        day, False when the day was spent on one site.

        The time between two punches goes to the site of the first one, so a
        worker who punches out on one site and in on the next has the travel
        on the site he left. A punch whose machine has no project carries on
        the site before it. A stay shorter than SITE_MIN_MINUTES is no site of
        its own: its time goes to the site before it (after it, for the
        first)."""
        def merged(parts):
            result = []
            for project, seconds in parts:
                if result and result[-1][0] == project:
                    result[-1][1] += seconds
                else:
                    result.append([project, seconds])
            return result

        segments = []
        current = None
        for (when, serial), (after, _next) in zip(events, events[1:]):
            current = project_by_serial.get(serial) or current
            seconds = (after - when).total_seconds()
            if current and seconds > 0:
                segments.append((current, seconds))
        segments = merged(segments)
        while len(segments) > 1:
            short = min(range(len(segments)), key=lambda i: segments[i][1])
            if segments[short][1] >= SITE_MIN_MINUTES * 60:
                break
            seconds = segments.pop(short)[1]
            segments[short - 1 if short else 0][1] += seconds
            segments = merged(segments)
        if len({project for project, _seconds in segments}) < 2:
            return False
        total = sum(seconds for _project, seconds in segments)
        return json.dumps([[project, round(seconds / total, 4)]
                           for project, seconds in segments])

    def _construction_device_line_vals(self, employee, day, events, project_by_serial):
        """The values both syncs write on a line from its punches of the day,
        ``events`` = [(UTC time, machine serial)] in time order."""
        first = fields.Datetime.to_string(events[0][0])
        last = fields.Datetime.to_string(events[-1][0])
        return {
            'employee_id': employee.id,
            'attendance_id': employee.barcode or '',
            'first_punch': first,
            'last_punch': last,
            'device_first_punch': first,
            'device_last_punch': last,
            'punch_machine_id': events[0][1],
            # A device punch always wins over a mobile one for the times, and
            # from now on the line says so.
            'punch_source': 'device',
            # Cleared on every sync - except for an archived employee, whose
            # punch is kept and flagged for HR. The mirror to hr.attendance
            # still leaves them out.
            'error_note': self._archived_punch_note(employee, day),
            'site_split': self._construction_site_split(events, project_by_serial),
            # A punch came: the day is no longer waiting on a machine problem.
            'machine_issue': False,
        }

    def _construction_write_device_line(self, line, line_vals):
        """Write ``line_vals`` on ``line``, only what changed. Hand-edited
        punches are protected: everything is refreshed except Check In / Check
        Out. The device pair is not in that list on purpose - it is the
        machine's record, and a correction to the working values is exactly
        when it matters that it still says what the machine said."""
        vals = line_vals
        if line.manual_override:
            vals = {k: v for k, v in line_vals.items()
                    if k not in ('first_punch', 'last_punch')}
        vals = self._construction_changed_line_vals(line, vals)
        if vals:
            line.write(vals)

    @_as_odoobot
    def _construction_apply_device_punches(self, pairs):
        """Rebuild the lines touched by new punches of ``pairs`` = {(employee
        id, local date of the punch)}, from the Device Punches: the ADMS push
        and the quick BioCloud sync store every punch there.

        A punch counts for its work day (_work_day): for a night shift the
        morning's punches rebuild the line of the day before. A day's punches
        may come from both sources while machines move from BioCloud to Odoo,
        and an employee may punch in on one machine and out on the other. So
        the times are the earliest and the latest of every stored punch of the
        work day and of the device times the line already holds (from before
        the punch log). The values written are the ones the full sync writes,
        with the same protection of a hand-made correction.
        """
        pairs = {(emp, day) for emp, day in pairs if emp and day}
        if not pairs:
            return
        Sheet = self.sudo().with_context(**SYNC_CONTEXT)
        Line = self.env['construction.attendance.line'].sudo().with_context(**SYNC_CONTEXT)
        night = self._construction_night_context()
        employee_ids = {emp for emp, _day in pairs}
        span = {day for _emp, day in pairs}
        if night:
            # A work day's night ends the next morning; a morning's punch
            # belongs to the night before.
            span |= {day + timedelta(days=step) for day in set(span) for step in (-1, 1)}
        employees = {
            emp.id: emp for emp in self.env['hr.employee'].sudo().with_context(
                active_test=False).browse(employee_ids)}

        rows = []
        targets = set(pairs)
        for punch in self.env['construction.attendance.punch'].sudo().search([
                ('employee_id', 'in', list(employee_ids)),
                ('local_date', 'in', list(span)),
                ('clock_error', '=', False)], order='punch_time, id'):
            emp_id = punch.employee_id.id
            local = pytz.utc.localize(punch.punch_time).astimezone(site_tz(self.env))
            work_day = _work_day(local, emp_id, punch.serial, night)
            rows.append((emp_id, work_day, punch.punch_time, punch.serial or ''))
            if (emp_id, punch.local_date) in pairs:
                targets.add((emp_id, work_day))
        stored = defaultdict(list)
        for emp_id, work_day, when, serial in rows:
            if (emp_id, work_day) in targets:
                stored[(emp_id, work_day)].append((when, serial))

        days = {day for _emp, day in targets}
        sheets = {day: Sheet._construction_sheet_for(day) for day in sorted(days)}
        lines = {
            (line.external_id.id, line.employee_id.id): line
            for line in Line.search([
                ('external_id', 'in', [sheet.id for sheet in sheets.values()]),
                ('employee_id', 'in', list(employee_ids))])
        }
        project_by_serial = self.env['construction.attendance.machine'].get_machine_project_map()

        for emp_id, day in sorted(targets, key=lambda pair: (pair[1], pair[0])):
            employee = employees.get(emp_id)
            if not employee:
                continue
            sheet = sheets[day]
            line = lines.get((sheet.id, emp_id))
            events = list(stored[(emp_id, day)])
            if line and line.punch_source == 'device':
                if line.device_first_punch:
                    events.append((line.device_first_punch, line.punch_machine_id or ''))
                if line.device_last_punch:
                    events.append((line.device_last_punch, ''))
            if not events:
                continue
            events.sort(key=lambda ev: ev[0])
            line_vals = self._construction_device_line_vals(employee, day, events, project_by_serial)
            if line:
                self._construction_write_device_line(line, line_vals)
            else:
                lines[(sheet.id, emp_id)] = Line.create(
                    dict(line_vals, external_id=sheet.id))

    # ------------------------------------------------------------
    # BioCloud synchronization
    # ------------------------------------------------------------
    def _check_sync_rights(self):
        """Sync and Transfer run as superuser, so who may start them is checked
        here: the groups that see the two buttons. A button's groups only hide
        it; the method stays callable by RPC."""
        if self.env.su or any(self.env.user.has_group(xmlid)
                              for xmlid in PROJECT_EDITOR_GROUPS):
            return
        raise AccessError(_("Only a Time Keeper, an Construction HR Admin or an "
                            "administrator can sync or transfer attendance."))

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
        # The scheduled sync (every 10 minutes) calls this on the empty model
        # with no dates; only that run checks today's sheet and the silent
        # machines.
        scheduled = not self and not start_date and not end_date
        Machine = self.env['construction.attendance.machine'].sudo()

        # A time keeper replays a day like the hourly cron does: as superuser.
        # Under their own rights the staff lines and the other companies' lines
        # are hidden by the record rules, so the sync would take them for
        # missing and try to create them a second time, which their missing
        # create right then refuses.
        self._check_sync_rights()
        # Automated changes must not trigger chatter tracking / HR notifications.
        self = self.sudo().with_context(**SYNC_CONTEXT)

        # Serialize concurrent fetches (hourly cron + a manual run) so they never
        # update the same lines at once and raise a serialization error.
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", (BIOCLOCK_SYNC_LOCK,))
        if not self.env.cr.fetchone()[0]:
            _logger.info("BioCloud sync skipped: another sync is already in progress.")
            return False

        params = self.env['ir.config_parameter'].sudo()
        url = params.get_str('construction_attendance.api_url')
        token = params.get_str('construction_attendance.api_token')
        timeout = params.get_int('construction_attendance.api_timeout') or 30
        batch_days = max(params.get_int('construction_attendance.fetch_batch_days') or 31, 1)

        if not url or not token:
            _logger.warning("BioCloud sync skipped: API URL or token is not configured.")
            Machine._construction_sync_result(_("The BioCloud API URL or token is not set."))
            return False

        headers = {"token": token, "Content-Type": "application/json"}

        today = fields.Date.context_today(self)
        if start_date or end_date:
            start = fields.Date.to_date(start_date) or fields.Date.to_date(end_date)
            end = fields.Date.to_date(end_date) or start
            attendances = self.search([('date', '>=', start), ('date', '<=', end)])
        elif self:
            attendances = self
        else:
            # The daily job makes each day's sheet; when its run was missed, the
            # punches of the day had nowhere to go and were dropped. This run
            # makes the missing days itself (nothing to do when they exist),
            # in its own savepoint so a clash with the daily job costs nothing.
            try:
                with self.env.cr.savepoint():
                    self.create_daily_attendance()
            except Exception as e:
                _logger.warning("BioCloud sync could not make the missing days: %s", e)
            days_back = max(params.get_int('construction_attendance.fetch_days_back') or 2, 0)
            attendances = self.search([
                ('date', '>=', today - timedelta(days=days_back)),
                ('date', '<=', today),
            ])

        # Why this run failed, if it did (the last reason wins). A punch of a
        # day with no attendance sheet is dropped, so a missing sheet for today
        # is a failure of the hourly run like an unreachable BioCloud.
        failure = None
        if scheduled and today not in attendances.mapped('date'):
            failure = _("There is no attendance day for %(day)s, so its punches are not stored.",
                        day=today)

        if not attendances:
            if scheduled:
                Machine._construction_sync_result(failure)
            return True
        attendance_by_date = {att.date: att for att in attendances}
        sorted_dates = sorted(attendance_by_date)

        badge_map = self._construction_badge_map()
        night = self._construction_night_context()
        project_by_serial = Machine.get_machine_project_map()

        # Existing lines indexed by (attendance, employee) to avoid rebuilding
        # the lookup on every request. The cached list of a day's lines is
        # shared by every user of the transaction: read earlier under the
        # caller's record rules (a time keeper does not see the staff or the
        # other companies), it would leave the hidden lines out and they would
        # be created a second time. So it is read again here, as superuser.
        attendances.invalidate_recordset(['line_ids'])
        existing_lines = {
            (line.external_id.id, line.employee_id.id): line
            for att in attendances
            for line in att.line_ids
            if line.employee_id
        }

        new_lines_by_attendance = defaultdict(list)
        synced_count = 0
        errors = []
        # Newest punch per machine serial (naive UTC), whoever punched: a punch
        # whose badge matches nobody still shows that the machine works.
        last_by_device = {}
        # Every punch read, for the punch log (Device Punches).
        bio_punches = []

        # Fetch in date-range batches instead of one request per day.
        for start in range(0, len(sorted_dates), batch_days):
            chunk = sorted_dates[start:start + batch_days]
            start_dt = datetime.combine(chunk[0], datetime.min.time())
            end_dt = datetime.combine(chunk[-1], datetime.max.time())
            if night:
                # The last night of the batch ends the next morning.
                end_dt = datetime.combine(chunk[-1] + timedelta(days=1), datetime.min.time()) \
                    + timedelta(hours=NIGHT_DAY_CHANGE_HOUR) - timedelta(seconds=1)

            try:
                response = requests.post(url, headers=headers, json={
                    "StartDate": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "EndDate": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }, timeout=timeout)

                if response.status_code != 200:
                    _logger.warning(
                        "BioCloud request failed (HTTP %s) for %s..%s",
                        response.status_code, chunk[0], chunk[-1])
                    failure = _("BioCloud answered HTTP %(code)s for %(start)s to %(end)s.",
                                code=response.status_code, start=chunk[0], end=chunk[-1])
                    continue

                payload = response.json()
                transactions = payload.get("message") or payload.get("data") or []
            except Exception as e:
                errors.append(str(e))
                _logger.exception(e)
                failure = str(e)
                continue

            # Group punches per (badge, local date).
            groups = defaultdict(list)
            for trx in transactions:
                if (trx.get("VerifyType") or '').lower() == 'interruption':
                    continue

                badge = self._normalize_badge(trx.get("BadgeNumber"))
                device = trx.get("DeviceSerialNumber") or trx.get("DeviceSerial")

                verify_dt = self._construction_bio_time(trx)
                if not verify_dt:
                    continue

                verify_dt_utc = verify_dt.astimezone(pytz.utc)
                if device:
                    naive_utc = verify_dt_utc.replace(tzinfo=None)
                    if naive_utc > last_by_device.get(device, datetime.min):
                        last_by_device[device] = naive_utc
                punch_vals = self._construction_bio_punch_vals(trx, verify_dt, badge_map)
                if punch_vals:
                    bio_punches.append(punch_vals)

                if not badge:
                    continue
                employee = badge_map.get(badge)
                work_day = _work_day(verify_dt.astimezone(site_tz(self.env)),
                                     employee.id if employee else None, device, night)
                groups[(badge, work_day)].append((verify_dt_utc, device or ''))

            # The punches of the machines that send straight to Odoo (ADMS)
            # join the same groups, so this run's overwrite of a line keeps
            # them: one search for the whole batch. The BioCloud punches of
            # the log are left out: the line follows what BioCloud returns.
            last_day = chunk[-1] + timedelta(days=1) if night else chunk[-1]
            for punch in self.env['construction.attendance.punch'].sudo().search([
                    ('source', '=', 'adms'), ('employee_id', '!=', False),
                    ('local_date', '>=', chunk[0]), ('local_date', '<=', last_day)]):
                badge = self._normalize_badge(punch.employee_id.barcode)
                if badge:
                    local = pytz.utc.localize(punch.punch_time).astimezone(site_tz(self.env))
                    work_day = _work_day(local, punch.employee_id.id, punch.serial, night)
                    groups[(badge, work_day)].append(
                        (pytz.utc.localize(punch.punch_time), punch.serial or ''))

            # Distribute each punch group to the attendance of its work day.
            # Only the days of this batch: the morning after it (read for the
            # night shifts) and the morning before it (a night of the day
            # before) are another batch's, or no batch's.
            for (badge, work_day), events in groups.items():
                if not chunk[0] <= work_day <= chunk[-1]:
                    continue
                attendance = attendance_by_date.get(work_day)
                employee = badge_map.get(badge)
                if not attendance or not employee:
                    continue

                events.sort(key=lambda ev: ev[0])
                line_vals = self._construction_device_line_vals(
                    employee, work_day, events, project_by_serial)

                line = existing_lines.get((attendance.id, employee.id))
                if line:
                    self._construction_write_device_line(line, line_vals)
                else:
                    new_lines_by_attendance[attendance.id].append((0, 0, line_vals))
                synced_count += 1

        # Create all new lines with a single write per attendance record.
        for attendance in attendances:
            commands = new_lines_by_attendance.get(attendance.id)
            if commands:
                attendance.write({'line_ids': commands})

        _logger.info("BioCloud Sync Done | %s synced | %s errors", synced_count, len(errors))

        # The punch log. The first run ever stores what it reads as the
        # starting point and tells nobody: every badge would look new.
        if bio_punches:
            first_log = not params.get_str('construction_attendance.punch_log_since')
            new_punches = self._construction_store_bio_punches(bio_punches, badge_map)
            if first_log:
                params.set_str('construction_attendance.punch_log_since',
                               fields.Datetime.to_string(fields.Datetime.now()))
            elif new_punches:
                self._construction_guarded(self._construction_alert_new_badges, new_punches)

        # Machine health and sync health. The punches that did come in count
        # even when another batch failed; the machine checks run only after a
        # clean scheduled run, or a BioCloud outage would report every machine.
        Machine._construction_record_punches(last_by_device)
        Machine._construction_sync_result(failure)
        if scheduled and not failure:
            Machine._construction_check_silent()
            self._construction_guarded(self._construction_check_clock_errors)
            self._construction_guarded(Machine._construction_check_evening)
        return True

    @api.model
    def _construction_guarded(self, check, *args):
        """Run a check of the sync in its own savepoint: when it fails, the
        lines the sync just wrote are kept and the failure is only logged."""
        try:
            with self.env.cr.savepoint():
                return check(*args)
        except Exception:
            _logger.exception("BioCloud sync: %s failed.", getattr(check, '__name__', check))
            return None

    @api.model
    def _construction_badge_map(self):
        """{normalized badge: employee} in one query. Archived employees are
        matched too: a punch of theirs still gets its line, and the
        hr.attendance mirror is what leaves them out."""
        Employee = self.env['hr.employee'].sudo().with_context(active_test=False)
        return {
            self._normalize_badge(emp.barcode): emp
            for emp in Employee.search([('barcode', '!=', False)])
        }

    @api.model
    def _construction_bio_time(self, trx):
        """The time of a BioCloud transaction as an aware datetime (BioCloud
        gives the machine's local time without a zone), or None."""
        verify_time = trx.get("VerifyTime") or trx.get("VerifyDate")
        if not verify_time:
            return None
        try:
            verify_dt = datetime.fromisoformat(verify_time)
        except (ValueError, TypeError):
            return None
        if verify_dt.tzinfo is None:
            verify_dt = site_tz(self.env).localize(verify_dt)
        return verify_dt

    @api.model
    def _construction_bio_punch_vals(self, trx, verify_dt, badge_map, clock_error=False):
        """The Device Punch values of one BioCloud transaction, or None when
        it names no machine or no badge. The badge is kept as the machine
        wrote it, like the ADMS punches; it is matched normalized."""
        serial = str(trx.get("DeviceSerialNumber") or trx.get("DeviceSerial") or '').strip()
        badge = str(trx.get("BadgeNumber") or '').strip()[:64]
        if not serial or not badge:
            return None
        employee = badge_map.get(self._normalize_badge(badge))
        try:
            bio_id = int(trx.get("Id") or 0)
        except (TypeError, ValueError):
            bio_id = 0
        return {
            'source': 'biocloud',
            'serial': serial[:64],
            'badge': badge,
            'punch_time': fields.Datetime.to_string(
                verify_dt.astimezone(pytz.utc).replace(tzinfo=None)),
            'local_date': False if clock_error else verify_dt.astimezone(site_tz(self.env)).date(),
            'status': str(trx.get("Status") or '')[:64] or False,
            'verify': str(trx.get("VerifyType") or '')[:64] or False,
            'employee_id': employee.id if employee else False,
            'biocloud_id': bio_id or False,
            'device_alias': str(trx.get("DeviceAliasName") or '')[:64] or False,
            'bio_name': str(trx.get("EmployeeName") or '')[:128] or False,
            'clock_error': clock_error,
        }

    @api.model
    def _construction_store_bio_punches(self, vals_list, badge_map):
        """Store the BioCloud punches not stored yet and return them.

        A punch is the same when its machine, badge and time are, whoever
        stored it first (a machine on ADMS that BioCloud still reads): one
        search over the batch's machines and times. A badge put on an employee
        after its punches came in gives those punches of the batch's time
        range their employee now."""
        Punch = self.env['construction.attendance.punch'].sudo()
        if not vals_list:
            return Punch
        serials = list({vals['serial'] for vals in vals_list})
        times = [vals['punch_time'] for vals in vals_list]
        window = [('serial', 'in', serials),
                  ('punch_time', '>=', min(times)), ('punch_time', '<=', max(times))]
        known = set()
        unmatched = defaultdict(lambda: Punch)
        for punch in Punch.search(window):
            known.add((punch.serial, punch.badge, fields.Datetime.to_string(punch.punch_time)))
            if not punch.employee_id and punch.source == 'biocloud':
                employee = badge_map.get(self._normalize_badge(punch.badge))
                if employee:
                    unmatched[employee] |= punch
        for employee, punches in unmatched.items():
            punches.write({'employee_id': employee.id})

        fresh = {}
        for vals in vals_list:
            key = (vals['serial'], vals['badge'], vals['punch_time'])
            if key not in known:
                fresh.setdefault(key, vals)
        if not fresh:
            return Punch
        machines = {
            machine.machine_id: machine.id
            for machine in self.env['construction.attendance.machine'].sudo().with_context(
                active_test=False).search([('machine_id', 'in', serials)])}
        for vals in fresh.values():
            vals['machine_id'] = machines.get(vals['serial'], False)
        try:
            with self.env.cr.savepoint():
                return Punch.create(list(fresh.values()))
        except Exception:
            # The log never costs the lines this run wrote.
            _logger.exception("BioCloud punches not stored in the punch log.")
            return Punch

    @api.model
    def _construction_alert_new_badges(self, punches):
        """Tell once about a badge that matches no employee, at its first
        recent punch: someone punches who is not on the payroll, or an
        employee's Badge ID is missing."""
        Machine = self.env['construction.attendance.machine']
        if not Machine._construction_alerts_on():
            return
        today = pytz.utc.localize(fields.Datetime.now()).astimezone(site_tz(self.env)).date()
        recent = today - timedelta(days=NEW_BADGE_ALERT_DAYS)
        unknown = punches.filtered(lambda p: not p.employee_id and not p.clock_error
                                   and p.local_date and p.local_date >= recent)
        if not unknown:
            return
        Punch = self.env['construction.attendance.punch'].sudo()
        seen = {badge for badge, in Punch._read_group(
            [('badge', 'in', list(set(unknown.mapped('badge')))),
             ('id', 'not in', punches.ids)], ['badge'])}
        for badge, group in unknown.sorted('punch_time').grouped('badge').items():
            if badge in seen:
                continue
            first = group[0]
            machine = first.machine_id
            company = machine.project_id.company_id or self.env.company
            label = machine._construction_label() if machine else (first.device_alias or first.serial)
            Machine._construction_notify(
                self.env._("Unknown badge on an attendance machine: %(badge)s", badge=badge),
                Markup("<p>%s</p><p>%s</p>") % (
                    self.env._(
                        "Badge %(badge)s (name on the machine: %(name)s) punched on "
                        "%(machine)s at %(time)s, and no employee has this badge.",
                        badge=badge, name=first.bio_name or '-', machine=label,
                        time=Machine._construction_local(first.punch_time)),
                    self.env._(
                        "If it is an employee, put the badge in the Badge ID of the "
                        "employee and sync the day: the punches then reach the "
                        "attendance. If nobody knows it, check on the machine who "
                        "enrolled it and with which rights. This message is sent once "
                        "per badge; the morning follow-up lists the unknown badges of "
                        "each day."),
                ),
                Machine._construction_alert_users(company), record=machine or None)

    @api.model
    def _construction_clock_valid_year(self, today):
        """Punches dated before this year are taken as a wrong clock. The
        setting; when it is empty, the year before the current one."""
        value = self.env['ir.config_parameter'].sudo().get_int(
            'construction_attendance.clock_valid_year')
        return value if 1970 < value <= today.year else today.year - 1

    @api.model
    def _construction_check_clock_errors(self, now=None):
        """Ask BioCloud, on the first sync of each hour, for the punches a
        machine stamped with a wrong clock: dated before the valid year, or
        more than a day ahead. They belong to no day, so they are stored as
        Wrong Clock, never put on a line, and the people concerned are told
        per machine, with between which correct punches the machine took them.

        The first check ever stores what it finds as the starting point and
        tells nobody. Returns the punches it stored."""
        Punch = self.env['construction.attendance.punch'].sudo()
        params = self.env['ir.config_parameter'].sudo()
        now = now or fields.Datetime.now()
        if now.minute >= CLOCK_CHECK_MINUTE:
            return Punch
        url = params.get_str('construction_attendance.api_url')
        token = params.get_str('construction_attendance.api_token')
        if not url or not token:
            return Punch
        timeout = params.get_int('construction_attendance.api_timeout') or 30
        headers = {"token": token, "Content-Type": "application/json"}

        today = pytz.utc.localize(now).astimezone(site_tz(self.env)).date()
        valid_year = self._construction_clock_valid_year(today)
        ranges = [
            (datetime(1970, 1, 1), datetime(valid_year - 1, 12, 31, 23, 59, 59)),
            (datetime.combine(today + timedelta(days=2), datetime.min.time()),
             datetime.combine(today + timedelta(days=CLOCK_FUTURE_DAYS), datetime.max.time())),
        ]
        badge_map = self._construction_badge_map()
        vals_list = []
        for start_dt, end_dt in ranges:
            try:
                response = requests.post(url, headers=headers, json={
                    "StartDate": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                    "EndDate": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                }, timeout=timeout)
                if response.status_code != 200:
                    _logger.warning("BioCloud clock check: HTTP %s.", response.status_code)
                    return Punch
                payload = response.json()
                transactions = payload.get("message") or payload.get("data") or []
            except Exception as e:
                _logger.warning("BioCloud clock check failed: %s", e)
                return Punch
            for trx in transactions:
                if (trx.get("VerifyType") or '').lower() == 'interruption':
                    continue
                verify_dt = self._construction_bio_time(trx)
                if not verify_dt:
                    continue
                vals = self._construction_bio_punch_vals(trx, verify_dt, badge_map, clock_error=True)
                if vals:
                    vals_list.append(vals)

        new = self._construction_store_bio_punches(vals_list, badge_map)
        if not params.get_str('construction_attendance.clock_log_since'):
            params.set_str('construction_attendance.clock_log_since', fields.Datetime.to_string(now))
        elif new:
            self._construction_guarded(self._construction_mark_clock_issue, new, today)
            self._construction_clock_error_alert(new)
        return new

    @api.model
    def _construction_working_lines(self, lines):
        """The lines whose day is a working day of their company: not the
        Friday of the sheet, not a public holiday, not a rest day of the
        company's working schedule. A day off is never a machine problem."""
        Machine = self.env['construction.attendance.machine']
        works = {}

        def working(line):
            if line.attendance_type == 'Off Day' or not line.date:
                return False
            company = line.company_id or self.env.company
            key = (company.id, line.date)
            if key not in works:
                works[key] = Machine._construction_is_working_day(company, line.date)
            return works[key]

        return lines.filtered(working)

    @api.model
    def _construction_mark_clock_issue(self, punches, today):
        """Mark Wrong Clock the lines with no punch of the people whose punches
        a machine stamped with a wrong date, on the days it took them: by the
        order BioCloud received them, between the machine's correct punches
        around them (at most CLOCK_ISSUE_MAX_DAYS days, never before the
        previous month). Such a line is not absent until HR decides. Returns
        the lines marked."""
        Punch = self.env['construction.attendance.punch'].sudo()
        Line = self.env['construction.attendance.line'].sudo().with_context(**SYNC_CONTEXT)
        oldest = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        marked = Line.browse()

        def local_day(value):
            return pytz.utc.localize(value).astimezone(site_tz(self.env)).date()

        for serial, group in punches.grouped('serial').items():
            employees = group.employee_id
            ids = [bio_id for bio_id in group.mapped('biocloud_id') if bio_id]
            if not employees or not ids:
                continue
            after, before = Punch._construction_made_window(serial, min(ids), max(ids))
            if not after and not before:
                # No correct punch of the machine around them: nobody knows
                # which days they were taken (old history, often), so no day
                # is marked; the alert still lists them.
                continue
            last = min(local_day(before), today) if before else today
            first = local_day(after) if after else last
            first = max(first, last - timedelta(days=CLOCK_ISSUE_MAX_DAYS - 1), oldest)
            if first > last:
                continue
            lines = Line.search([
                ('employee_id', 'in', employees.ids),
                ('date', '>=', first), ('date', '<=', last),
                ('first_punch', '=', False), ('on_leave', '=', False),
                ('machine_issue', '=', False),
            ])
            lines = self._construction_working_lines(lines)
            if lines:
                lines.write({'machine_issue': 'clock'})
                marked |= lines
        return marked

    @api.model
    def _construction_clock_error_alert(self, punches):
        """One message per machine about its new Wrong Clock punches."""
        Machine = self.env['construction.attendance.machine']
        if not Machine._construction_alerts_on():
            return
        Punch = self.env['construction.attendance.punch'].sudo()
        for serial, group in punches.sorted('punch_time').grouped('serial').items():
            machine = group.machine_id[:1]
            company = machine.project_id.company_id or self.env.company
            label = machine._construction_label() if machine else (group[0].device_alias or serial)
            ids = [bio_id for bio_id in group.mapped('biocloud_id') if bio_id]
            after, before = Punch._construction_made_window(serial, min(ids), max(ids)) \
                if ids else (False, False)
            people = {punch.employee_id.id or punch.badge for punch in group}
            rows = [(punch.employee_id.display_name or punch.badge, punch.bio_name or '-',
                     Machine._construction_local(punch.punch_time)) for punch in group]
            Machine._construction_notify(
                self.env._("Attendance machine clock wrong: %(machine)s",
                           machine=machine.machine_id or serial),
                Markup("<p>%s</p><p>%s</p>%s<p>%s</p>") % (
                    self.env._(
                        "Machine %(machine)s sent %(count)s punch(es) of %(people)s "
                        "person(s) stamped with a wrong date, from %(first)s to %(last)s "
                        "by its clock.",
                        machine=label, count=len(group), people=len(people),
                        first=Machine._construction_local(group[0].punch_time),
                        last=Machine._construction_local(group[-1].punch_time)),
                    self.env._(
                        "By the order BioCloud received them, they were taken after "
                        "%(after)s and before %(before)s (the machine's correct punches "
                        "around them).",
                        after=Machine._construction_local(after), before=Machine._construction_local(before)),
                    self._construction_follow_up_table(
                        [self.env._("Employee / Badge"), self.env._("Name on the Machine"),
                         self.env._("Machine Time")], rows),
                    self.env._(
                        "Its clock was probably reset by a power cut: set the machine's "
                        "date and time. These punches are on no day; correct the "
                        "employees' lines by hand (Device Punches, filter Wrong Clock, "
                        "lists them)."),
                ),
                Machine._construction_alert_users(company), record=machine or None)

    @api.model
    @_as_odoobot
    def _construction_scheduled_sync(self):
        """The BioCloud sync every 10 minutes (scheduled action), as OdooBot."""
        return self.fetch_bioclock_data()

    @api.model
    @_as_odoobot
    def _construction_nightly_sweep(self):
        """Nightly: sync again the days before today, as many as the Nightly
        Re-sync setting says (0 turns it off), for the punches a machine
        uploads late after a lost connection or a power cut; the 10-minute
        sync reads only the last days. When the 10-minute sync holds the lock
        at that moment, the sweep runs again five minutes later."""
        params = self.env['ir.config_parameter'].sudo()
        days = params.get_int('construction_attendance.sweep_days', DEFAULT_SWEEP_DAYS)
        if days <= 0:
            return
        if not (params.get_str('construction_attendance.api_url')
                and params.get_str('construction_attendance.api_token')):
            return
        today = pytz.utc.localize(fields.Datetime.now()).astimezone(site_tz(self.env)).date()
        done = self.fetch_bioclock_data(start_date=today - timedelta(days=days),
                                        end_date=today - timedelta(days=1))
        if done is False:
            cron = self.env.ref('construction_attendance.ir_cron_construction_nightly_sweep',
                                raise_if_not_found=False)
            if cron:
                cron._trigger(fields.Datetime.now() + timedelta(minutes=5))

    @api.model
    @_as_odoobot
    def _construction_fast_sync(self):
        """Every two minutes: the punches of the last FAST_SYNC_MINUTES
        minutes, read from BioCloud, stored in the Device Punches and put on
        their lines at once, so a punch is in Odoo within about two minutes.

        Only that: the full sync every ten minutes still reads the last days,
        and it alone checks the machines, the clocks and the sync's health. A
        run finding the full sync (or another quick one) at work, BioCloud
        unreachable, or no punch log yet, does nothing: the next run or the
        full sync makes up for it."""
        params = self.env['ir.config_parameter'].sudo()
        url = params.get_str('construction_attendance.api_url')
        token = params.get_str('construction_attendance.api_token')
        # The full sync makes the punch log's starting point first; before it,
        # every badge would be told as new.
        if not url or not token or not params.get_str('construction_attendance.punch_log_since'):
            return False
        self = self.sudo().with_context(**SYNC_CONTEXT)
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(%s)", (BIOCLOCK_SYNC_LOCK,))
        if not self.env.cr.fetchone()[0]:
            return False
        timeout = params.get_int('construction_attendance.api_timeout') or 30
        now = pytz.utc.localize(fields.Datetime.now()).astimezone(site_tz(self.env)).replace(tzinfo=None)
        try:
            response = requests.post(url, headers={
                "token": token, "Content-Type": "application/json",
            }, json={
                "StartDate": (now - timedelta(minutes=FAST_SYNC_MINUTES)).strftime("%Y-%m-%d %H:%M:%S"),
                "EndDate": (now + timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S"),
            }, timeout=timeout)
            if response.status_code != 200:
                _logger.info("BioCloud quick sync: HTTP %s.", response.status_code)
                return False
            payload = response.json()
            transactions = payload.get("message") or payload.get("data") or []
        except Exception as e:
            _logger.info("BioCloud quick sync failed: %s", e)
            return False

        badge_map = self._construction_badge_map()
        vals_list = []
        last_by_device = {}
        for trx in transactions:
            if (trx.get("VerifyType") or '').lower() == 'interruption':
                continue
            verify_dt = self._construction_bio_time(trx)
            if not verify_dt:
                continue
            device = trx.get("DeviceSerialNumber") or trx.get("DeviceSerial")
            if device:
                naive_utc = verify_dt.astimezone(pytz.utc).replace(tzinfo=None)
                if naive_utc > last_by_device.get(device, datetime.min):
                    last_by_device[device] = naive_utc
            vals = self._construction_bio_punch_vals(trx, verify_dt, badge_map)
            if vals:
                vals_list.append(vals)
        if not vals_list:
            return True
        new = self._construction_store_bio_punches(vals_list, badge_map)
        if new:
            self._construction_guarded(self._construction_alert_new_badges, new)
            self._construction_apply_device_punches({
                (punch.employee_id.id, punch.local_date)
                for punch in new if punch.employee_id and punch.local_date})
        self.env['construction.attendance.machine'].sudo()._construction_record_punches(last_by_device)
        return True

    # ------------------------------------------------------------
    # Mirror the punches into hr.attendance
    # ------------------------------------------------------------
    def transfer_to_hr_attendance(self):
        """Mirror the day's punches into hr.attendance.

        hr.attendance is where the punches live, so the name says that.
        """
        # As superuser, like the cron: the whole day is mirrored, not only the
        # lines the record rules let the user who pressed the button see.
        self._check_sync_rights()
        self = self.sudo()
        # The cached list of lines may come from the user's own read, under
        # their record rules: read it again as superuser (see the sync).
        self.invalidate_recordset(['line_ids'])

        # Serialize everything that writes hr.attendance (this transfer + the
        # hr-sync helper) so they never delete/create the same rows at once.
        self.env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (HR_SYNC_LOCK,))

        # Today's check-in with no check-out is left open (see the sync). If an
        # open record of an earlier day is still there - a run was missed, or
        # only today was transferred by hand - its day is mirrored again first,
        # which closes it, so it can never block the days after it.
        days = self._with_days_of_open_attendance()

        # Resolve hr.employee (by normalized name) once, and process days
        # oldest-first so each hr.attendance is closed before the next.
        hr_lookup = self._hr_employee_lookup()
        for attendance in days.sorted('date'):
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

    def _with_days_of_open_attendance(self):
        """``self`` and the sheets of the days that still hold an open
        hr.attendance from before the first day of ``self``.

        Those records are closed at their check-in first, so none of them
        can stop a later day being written ("hasn't checked out"); their days
        are then mirrored again with the rest, oldest-first, which puts the
        real check-out back when the line has one. An open record with no
        sheet for its day stays closed at its check-in.
        """
        if not self:
            return self
        first_start, _first_end = self._day_window_utc(min(self.mapped('date')))
        stale = self.env['hr.attendance'].sudo().search([
            ('check_out', '=', False), ('check_in', '<', first_start)])
        if not stale:
            return self
        for att in stale:
            att.check_out = att.check_in
        local_days = {
            pytz.utc.localize(att.check_in).astimezone(site_tz(self.env)).date()
            for att in stale
        }
        _logger.info("hr.attendance: %d open record(s) from before %s closed, "
                     "their days mirrored again: %s", len(stale),
                     min(self.mapped('date')), sorted(local_days))
        return self | self.search([('date', 'in', sorted(local_days))])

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
            if line.punch_source == 'mobile':
                # A mobile check-in is the native record itself: it is the
                # source of the line, so it is never an orphan of it.
                continue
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
            if line.punch_source == 'mobile':
                # The native record of a mobile check-in stays as it is.
                continue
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
        # The line came from the employee's own check-in in Odoo, which is
        # the source and keeps its GPS: mirroring it back would replace the
        # native record with a copy that has none.
        if line.punch_source == 'mobile':
            return

        employee = self._match_hr_employee(line, hr_ctx['lookup'])
        if not employee:
            _logger.info("hr.attendance skipped: no hr.employee for badge '%s' / line %s",
                         line.attendance_id or '-', line.id)
            return

        # construction_from_transfer: the record is the mirror of a line, so the
        # mobile check-in hook must not turn it back into a line.
        HrAttendance = self.env['hr.attendance'].sudo().with_context(construction_from_transfer=True)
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
            self._construction_note_hr_sync_error(line, False)
            return

        # An archived employee is out of the daily attendance entirely: never
        # give them an hr.attendance, and any stale one for the day was already
        # removed above. Someone on approved leave who punched anyway is NOT in
        # here - the punch is real, and hr.leave already says they were away.
        if _is_inactive(line.employee_id):
            self._construction_note_hr_sync_error(line, False)
            return

        # Without a real check-out:
        # - today (site time), the attendance is left OPEN: the employee punched
        #   in and has not punched out yet, so Odoo shows them present (green)
        #   on the Employees cards;
        # - any earlier day, it is closed at the check-in itself: worked time
        #   stays 0 and no open record is left behind (an open record would
        #   block every later day via Odoo's "hasn't checked out" rule). Days
        #   are mirrored oldest-first and transfer_to_hr_attendance re-mirrors
        #   the day of any open record left from before, so yesterday's open
        #   record is always closed before today's is written.
        #
        # What counts as "no check-out" is the line's own rule: a second tap
        # within MISSING_CHECKOUT_GAP_MINUTES is the same punch logged twice, not
        # a worked session. Reading missing_checkout keeps hr.attendance and the
        # line in agreement -- otherwise a double tap two minutes apart is a
        # missing check-out on the line but two worked minutes in hr.attendance.
        if line.missing_checkout:
            is_today = line.date == datetime.now(site_tz(self.env)).date()
            check_out = False if is_today else line.first_punch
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
            self._construction_note_hr_sync_error(
                line, self._construction_hr_sync_reason(emp_id, base_vals, e))
            return
        self._construction_note_hr_sync_error(line, False)

    def _construction_hr_sync_reason(self, employee_id, vals, error):
        """Why Attendance refused the line, for the people who can fix it: the
        attendance in the way in local time (Odoo's own message gives it in
        the time zone of whoever ran the transfer, the cron's being UTC), or
        Odoo's message when there is none."""
        end = vals['check_out'] or vals['check_in']
        other = self.env['hr.attendance'].sudo().search([
            ('employee_id', '=', employee_id), ('check_in', '<=', end),
            '|', ('check_out', '=', False), ('check_out', '>=', vals['check_in']),
        ], order='check_in', limit=1)
        if not other:
            return _("Not copied to Attendance: %(error)s", error=error)

        def local(value):
            if not value:
                return _("no check-out")
            return pytz.utc.localize(value).astimezone(site_tz(self.env)).strftime('%d/%m/%Y %H:%M')
        return _("Not copied to Attendance: the employee already has attendance "
                 "#%(id)s from %(start)s to %(end)s. Correct one of the two.",
                 id=other.id, start=local(other.check_in), end=local(other.check_out))

    def _construction_note_hr_sync_error(self, line, error):
        """Keep on the line why it is not in Attendance (False once it is).
        Silent, and never the reason a transfer stops."""
        if (line.hr_sync_error or False) == (error or False):
            return
        try:
            with self.env.cr.savepoint():
                line.sudo().with_context(**SYNC_CONTEXT).write({'hr_sync_error': error or False})
        except Exception as e:
            _logger.warning("Could not keep the transfer error on line %s: %s", line.id, e)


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
    # Where the times come from. A device line is what the BioCloud machine
    # recorded; a mobile line is the employee's own check-in from the Odoo
    # attendance button, with the project he chose. The transfer to
    # hr.attendance leaves a mobile line's native record alone.
    punch_source = fields.Selection(
        [('device', 'Device'), ('mobile', 'Mobile')],
        string="Punch Source", default='device', readonly=True)
    mobile_location = fields.Char(
        string="Mobile Location", readonly=True,
        help="Latitude, longitude of the check-in, then of the check-out.")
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
    on_leave = fields.Boolean(compute="_compute_on_leave", store=True)
    # Office or labour is what the employee IS: Odoo's own Employee Type on
    # the employee's current contract version. Odoo's Employee and Business
    # Leader types = office / engineer / management staff (the monthly staff
    # sheet, no overtime); the Worker type,
    # every other type and no type at all are paid like labour (see
    # construction_payroll's hr.employee). It replaces the Staff and Head
    # office staff fields, two copies of the same answer. The employee's type
    # is for HR managers only, so the line keeps its own answer, read as the
    # system: time keepers filter on it and their rule hides the office staff
    # lines through it. Two values only: the line needs office or labour, not
    # which of Odoo's types.
    employee_type = fields.Selection(
        selection=[('employee', 'Office Staff'), ('worker', 'Labour')],
        string="Employee Type", compute="_compute_employee_type", store=True,
        index=True, compute_sudo=True,
        help="Office Staff: the employee's Employee Type is Odoo's Employee or "
             "Business Leader type, "
             "handled by the monthly staff attendance sheet rather than by "
             "punches. Labour: any other type, or none.")
    missing_checkout = fields.Boolean(
        string="Missing Check-Out", compute="_compute_missing_checkout", store=True,
        help="Checked in but never checked out: a single punch was recorded, so "
             "the check-out equals the check-in.")
    late_minutes = fields.Integer(
        string="Late (min)", compute="_compute_late_early", store=True,
        help="Minutes between the start of the employee's working schedule and "
             "the check-in, counted in full once they pass the grace minutes "
             "of the settings, 0 within the grace. 0 on a day off, on leave, "
             "for office staff, on a flexible schedule and on a day with one "
             "punch only (Missing Check-Out).")
    early_leave_minutes = fields.Integer(
        string="Left Early (min)", compute="_compute_late_early", store=True,
        help="Minutes between the check-out and the end of the employee's "
             "working schedule, with the same grace and the same exceptions "
             "as Late; also 0 when the check-out is missing.")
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
    # Why the line was not copied to Attendance (hr.attendance) on its last
    # transfer; cleared when it is. Apart from error_note, which every BioCloud
    # sync writes again.
    hr_sync_error = fields.Char(
        string="Not in Attendance", readonly=True, copy=False,
        help="Why this line could not be copied to Attendance on its last "
             "transfer, usually another attendance of the employee at the same "
             "time. Correct one of the two: the next transfer clears this.")

    # Several sites in one day: the share of the day spent on each
    # project's machine, punch to punch, written by the syncs. The timesheets
    # split the day's hours on it; the line's project stays the first site.
    site_split = fields.Char(
        string="Site Shares", readonly=True, copy=False,
        help="Technical: [project id, share of the day] in the order of the day.")
    multi_site = fields.Boolean(
        string="Several Sites", compute='_compute_multi_site', store=True,
        help="The employee punched on machines of more than one project this day. "
             "The timesheets split the day's hours by the time spent on each site.")
    site_split_display = fields.Char(
        string="Sites", compute='_compute_site_split_display',
        help="The share of the day spent on each site, from one punch to the next.")
    # A machine problem keeps a day with no punch from counting as absent
    # until HR decides: Wrong Clock is set when the machine stamped the
    # employee's punches with a wrong date, Machine Offline when his usual
    # site had no punch at all that day. Cleared by the next punch of the day,
    # or by HR to count the day absent.
    machine_issue = fields.Selection(
        [('clock', "Wrong Clock"), ('offline', "Machine Offline")],
        string="Machine Problem", tracking=True, copy=False,
        help="Set by the sync on a day with no punch when the machine had a "
             "problem: Wrong Clock (it stamped the punches with a wrong date) or "
             "Machine Offline (no punch at all on the employee's usual site). "
             "The day is not counted absent while it is set. Set the Check In "
             "and Check Out if the employee worked; clear it if he did not, and "
             "the day counts as absent.")
    day_status = fields.Selection(
        [('present', "Present"), ('short', "Short Day"), ('half', "Half Day"),
         ('no_out', "Missing Check-Out"), ('leave', "On Leave"),
         ('machine', "Machine Problem"), ('rest', "Day Off"),
         ('holiday', "Public Holiday"), ('absent', "Absent")],
        string="Day Status", compute='_compute_day_status', store=True, index=True,
        help="Present: a whole day worked (8 hours, less the late grace). Short "
             "Day: 4 hours or more. Half Day: less than 4 hours. Missing "
             "Check-Out: one punch only. Without a punch: On Leave, Machine "
             "Problem, Day Off (Friday), Public Holiday, or Absent.")

    punch_trail = fields.Char(
        string="Punches", compute='_compute_punch_trail', compute_sudo=True,
        help="Every punch of the employee on the day in the Device Punches, with "
             "the machine it was made on . The line shows the machine "
             "of the first punch only.")

    @api.depends('employee_id', 'date')
    def _compute_punch_trail(self):
        """One search for all the lines shown: the punches of their employees
        on their days, as "06:01 SITE_A_1 · 16:02 SITE_A_2"."""
        lines = self.filtered(lambda l: l.employee_id and l.date)
        (self - lines).punch_trail = False
        if not lines:
            return
        night = self.env['construction.attendance']._construction_night_context()
        days = set(lines.mapped('date'))
        if night:
            days |= {day + timedelta(days=1) for day in days}
        trail = defaultdict(list)
        for punch in self.env['construction.attendance.punch'].sudo().search([
                ('employee_id', 'in', lines.employee_id.ids),
                ('local_date', 'in', list(days)),
                ('clock_error', '=', False)], order='punch_time, id'):
            local = pytz.utc.localize(punch.punch_time).astimezone(site_tz(self.env))
            work_day = _work_day(local, punch.employee_id.id, punch.serial, night)
            when = local.strftime('%H:%M') if work_day == local.date() \
                else local.strftime('%d/%m %H:%M')
            where = punch.device_alias or punch.machine_id.project_id.name or punch.serial
            trail[(punch.employee_id.id, work_day)].append("%s %s" % (when, where))
        for line in lines:
            line.punch_trail = " · ".join(trail.get((line.employee_id.id, line.date), [])) or False

    @staticmethod
    def _site_totals(site_split):
        """{project id: share of the day}, a site met twice counted once."""
        totals = {}
        for project, share in _site_segments(site_split):
            totals[project] = totals.get(project, 0.0) + share
        return totals

    @api.depends('site_split')
    def _compute_multi_site(self):
        for line in self:
            line.multi_site = len(self._site_totals(line.site_split)) > 1

    @api.depends('site_split')
    def _compute_site_split_display(self):
        totals = {line.id: self._site_totals(line.site_split) for line in self}
        project_ids = {project for parts in totals.values() for project in parts}
        names = {project.id: project.name for project in
                 self.env['project.project'].sudo().browse(project_ids).exists()}
        for line in self:
            parts = totals[line.id]
            line.site_split_display = " · ".join(
                "%s %d%%" % (names.get(project, '?'), round(share * 100))
                for project, share in parts.items()) if len(parts) > 1 else False

    @api.depends('first_punch', 'last_punch', 'missing_checkout', 'total_time', 'total_ot',
                 'on_leave', 'machine_issue', 'attendance_type', 'absent', 'date')
    def _compute_day_status(self):
        """What the day was, in one word, read from the line's own figures.
        For a day with no punch, the company's public holidays and working
        schedule tell a holiday or a rest day from an absence, as payroll
        reads them."""
        grace = self.env['ir.config_parameter'].sudo().get_int(
            'construction_attendance.late_grace_minutes', 15)
        whole_day = STANDARD_WORK_HOURS - grace / 60.0
        Machine = self.env['construction.attendance.machine']
        working = {}
        for line in self:
            if line.first_punch:
                worked = (line.total_time or 0.0) + (line.total_ot or 0.0)
                if line.missing_checkout:
                    line.day_status = 'no_out'
                elif line.attendance_type == 'Off Day' or worked >= whole_day:
                    line.day_status = 'present'
                elif worked >= HALF_DAY_HOURS:
                    line.day_status = 'short'
                else:
                    line.day_status = 'half'
            elif line.on_leave:
                line.day_status = 'leave'
            elif line.machine_issue:
                line.day_status = 'machine'
            elif line.attendance_type == 'Off Day' or (line.date and line.date.weekday() == 4):
                line.day_status = 'rest'
            elif not line.date:
                line.day_status = False
            else:
                company = line.company_id or self.env.company
                key = (company.id, line.date)
                if key not in working:
                    # A day the company does not work: a public holiday, or
                    # a rest day of its working schedule.
                    working[key] = 'work' if Machine._construction_is_working_day(company, line.date) \
                        else 'holiday' if company._construction_public_holidays(
                            line.date, line.date, calendar=company.resource_calendar_id) \
                        else 'rest'
                if working[key] != 'work':
                    line.day_status = working[key]
                elif line.absent:
                    line.day_status = 'absent'
                else:
                    line.day_status = False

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

    @api.depends('first_punch', 'last_punch', 'on_leave', 'missing_checkout',
                 'employee_type', 'attendance_type', 'date', 'employee_id',
                 'project_id')
    def _compute_late_early(self):
        """Minutes late at the start and early at the end of the schedule.

        The schedule is the site's working hours when its project has them (a
        building that opens at 08:00 while the sites start at 07:00), else the
        employee's working schedule, else the company's; read for the day of
        the line: earliest start and latest end of its working rows. Odoo 20
        keeps no time zone on a schedule, so its hours are read in the sites'
        time zone, as the line's date is. A change of the schedule itself is
        not followed, the sync
        rewrites the recent days; a change of the site's hours recomputes the
        open months (project write).
        """
        grace = self.env['ir.config_parameter'].sudo().get_int(
            'construction_attendance.late_grace_minutes', 15)
        # One lookup per (calendar, weekday) for the whole batch, per date
        # for a schedule of dated rows (Variable).
        days = {}
        for rec in self:
            rec.late_minutes = 0
            rec.early_leave_minutes = 0
            # One punch only: it may be the check-in or the check-out, so no
            # figure is given; Missing Check-Out flags it for the time keeper,
            # and the corrected day gets its minutes.
            if (not rec.first_punch or not rec.date or rec.on_leave or rec.missing_checkout
                    or rec.employee_type == 'employee' or rec.attendance_type == 'Off Day'):
                continue
            employee = rec.employee_id
            calendar = (rec.project_id.construction_resource_calendar_id
                        or employee.resource_calendar_id
                        or employee.company_id.resource_calendar_id)
            if not calendar or calendar._is_flexible():
                continue
            key = ((calendar.id, rec.date) if calendar.calendar_type == 'variable'
                   else (calendar.id, rec.date.weekday()))
            if key not in days:
                days[key] = self._construction_schedule_hours(calendar, rec.date)
            if not days[key]:
                continue
            tz = site_tz(self.env)
            # Add the hours to the naive midnight and localize again, so a
            # change of the clock inside the day cannot shift the schedule.
            start = tz.localize(datetime.combine(rec.date, datetime.min.time())
                                + timedelta(hours=days[key][0]))
            end = tz.localize(datetime.combine(rec.date, datetime.min.time())
                              + timedelta(hours=days[key][1]))
            first = pytz.utc.localize(rec.first_punch)
            # A check-in after the end of the schedule is another shift, not
            # a late arrival.
            if first < end:
                late = int((first - start).total_seconds() // 60)
                rec.late_minutes = late if late > grace else 0
            if rec.last_punch:
                last = pytz.utc.localize(rec.last_punch)
                early = int((end - last).total_seconds() // 60)
                rec.early_leave_minutes = early if early > grace else 0

    @api.model
    def _construction_schedule_hours(self, calendar, day):
        """(start, end) of the working schedule on ``day``, in hours from its
        midnight: the earliest start and the latest end of the day's working
        rows (Odoo 20 has no break rows: a break is a gap between two rows;
        rows given in hours only, with no times, are left out). For a
        schedule marked Night Shift, the evening's rows
        (from noon) give the start and the morning rows the end, past 24. None
        when the schedule has no work that day."""
        def rows(date):
            # The weekly rows of that weekday, or the dated and repeating rows
            # that fall on that date.
            return calendar.attendance_ids._filter_by_date(
                date, lambda a: a._is_work_period() and not a.duration_based)

        today = rows(day)
        if not calendar.construction_night_shift:
            return ((min(today.mapped('hour_from')), max(today.mapped('hour_to')))
                    if today else None)
        evening = today.filtered(lambda a: a.hour_from >= NIGHT_DAY_CHANGE_HOUR)
        if not evening:
            return None
        # The night ends the next morning: the next day's morning rows; or the
        # day's own, for a schedule that writes each night on the day it
        # starts (so that Odoo counts one working day per night, and the
        # night of Thursday needs no rows on the Friday off).
        def morning_of(date_rows):
            return date_rows.filtered(lambda a: a.hour_from < NIGHT_DAY_CHANGE_HOUR)

        morning = morning_of(rows(day + timedelta(days=1))) or morning_of(today)
        end = (24 + max(morning.mapped('hour_to')) if morning
               else max(evening.mapped('hour_to')))
        return (min(evening.mapped('hour_from')), end)

    @api.model
    def _construction_recompute_late_early(self, domain=None):
        """Recompute late and early minutes of the lines from the first day of
        the previous month: the months payroll still reads. Older lines keep
        their figures."""
        first = fields.Date.context_today(self).replace(day=1)
        since = (first - timedelta(days=1)).replace(day=1)
        lines = self.sudo().search(list(domain or []) + [('date', '>=', since)])
        for name in ('late_minutes', 'early_leave_minutes'):
            self.env.add_to_compute(lines._fields[name], lines)
        lines.flush_recordset(['late_minutes', 'early_leave_minutes'])
        return lines

    @api.depends('first_punch', 'on_leave', 'external_id', 'attendance_id', 'employee_id',
                 'machine_issue')
    def _compute_absent(self):
        for rec in self:
            emp = rec.employee_id
            # Never count as absent: on leave for this day (from an approved
            # hr.leave), no attendance id (badge), the employee is archived,
            # or a machine problem HR has not settled yet.
            exempt = (
                rec.on_leave
                or not rec.attendance_id
                or _is_off_roster(emp)
                or rec.machine_issue
            )
            if exempt:
                rec.absent = False
            elif rec.external_id and rec.external_id.date and rec.external_id.date.weekday() == 4:
                # Friday off-day: never counted as absent.
                rec.absent = False
            else:
                rec.absent = not bool(rec.first_punch)

    @api.depends('employee_id.current_version_id.employee_type_id')
    def _compute_employee_type(self):
        # An office employee on leave is still office: the day's four counts
        # do not need to add up to the headcount, present is counted from the
        # punches. A line with no employee has no type. Run as the system
        # (compute_sudo), as the type is for HR managers only.
        office = self.employee_id._construction_office_staff()
        for rec in self:
            if not rec.employee_id:
                rec.employee_type = False
            else:
                rec.employee_type = 'employee' if rec.employee_id in office else 'worker'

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
            if _is_sick_leave_type(leave.work_entry_type_id):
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

            