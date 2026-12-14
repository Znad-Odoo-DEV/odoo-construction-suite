# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

import pytz
from markupsafe import Markup

from odoo import models, fields, api
from odoo.exceptions import AccessError
from odoo.tools import str2bool

from odoo.addons.construction_payroll.models.utils import group_users
from .construction_attendance import site_tz, _as_odoobot

# Who is told when a machine goes silent or the BioCloud sync fails. The HR
# administrators hear about every machine; a time keeper only about the
# machines of the companies they work in.
ALERT_ADMIN_GROUP = 'construction_attendance.group_construction_hr_admin'
ALERT_KEEPER_GROUPS = (
    'construction_attendance.group_construction_time_keeper',
)

# Defaults of the alert settings (Settings > Construction Attendance > Alerts).
DEFAULT_ALERT_HOUR = 10.0       # local (site) hour after which a machine with no punch today is silent
DEFAULT_DORMANT_DAYS = 14       # a machine quiet for longer is treated as out of use, not as broken
DEFAULT_FAILED_RUNS = 6         # consecutive failed syncs before the alert (one hour at one run every 10 minutes)
DEFAULT_EVENING_HOUR = 18.5     # local hour of the evening check: today's check-outs should be in
EVENING_MIDDAY_HOUR = 12        # a punch before it checks in, one after it checks out
EVENING_MIN_PEOPLE = 5          # fewer people in the morning: too few to judge the machine


class ConstructionAttendanceMachine(models.Model):
    """Configuration for biometric attendance devices.

    Each record maps a physical
    machine (identified by its serial number) to a project so the mapping can
    be managed from the UI and extended without touching the code.

    The hourly BioCloud sync also keeps each machine's newest punch, so a
    machine that stops sending punches on a working day is reported the same
    day instead of being found at the end of the month by the payroll.
    """
    _name = "construction.attendance.machine"
    _description = "Attendance Machine"
    _order = "machine_id"

    machine_id = fields.Char(
        string="Machine ID",
        required=True,
        index=True,
        help="Device serial number as reported by BioCloud "
             "(e.g. ABC1234567890).",
    )
    project_id = fields.Many2one(
        'project.project',
        string="Project",
        help="Project the punches from this machine belong to.",
    )
    active = fields.Boolean(default=True)
    note = fields.Text(string="Notes")
    last_punch = fields.Datetime(
        string="Last Punch", readonly=True, copy=False,
        help="The newest punch BioCloud returned for this machine, whoever "
             "punched. Written by the BioCloud sync.")
    silent = fields.Boolean(
        string="Silent", readonly=True, copy=False,
        help="On when the machine sent no punch today by the alert hour "
             "(Settings > Construction Attendance > Alerts). Fridays and public holidays "
             "are checked too, because sites sometimes work on them, unless the "
             "Skip Days Off setting is on. The HR administrators "
             "and the time keepers of its company are told once; it turns off "
             "by itself with the machine's next punch.")

    evening_alert_date = fields.Date(
        string="No Check-Outs Reported On", readonly=True, copy=False,
        help="The last day the evening check reported that the people who "
             "checked in on this machine in the morning have (almost) no punch "
             "since midday: the machine had probably lost its connection. "
             "Reported once a day.")

    push_enabled = fields.Boolean(
        string="Sends to Odoo (ADMS)", copy=False,
        help="Turn on when this machine sends its punches straight to Odoo "
             "(its Cloud Server setting points at this Odoo). A machine that "
             "is off here is refused by the ADMS address, so nothing is "
             "accepted from a serial number you did not list. Leave it off "
             "for machines that still go through BioCloud.")
    push_last_seen = fields.Datetime(
        string="Last Contact", readonly=True, copy=False,
        help="The last time the machine talked to Odoo over ADMS (it does so "
             "every 30 seconds or so, with or without punches).")
    push_last_ip = fields.Char(string="Last IP Address", readonly=True, copy=False)
    push_attlog_stamp = fields.Char(
        string="Punch Stamp", readonly=True, copy=False,
        help="The position of the last punch Odoo received from the machine; "
             "the machine resumes from it.")

    # ------------------------------------------------------------
    # Machine information (a small device inventory)
    # ------------------------------------------------------------
    model_name = fields.Char(string="Model", copy=False,
                             help="The machine's model, e.g. the ZKTeco type printed on it.")
    install_date = fields.Date(string="Installed On", copy=False)
    responsible_id = fields.Many2one(
        'res.users', string="Responsible", copy=False, ondelete='set null',
        help="Who looks after this machine (power, network, enrolment).")
    warranty_end = fields.Date(string="Warranty Until", copy=False)

    # Reported by the machine itself on its ADMS poll (INFO parameter).
    push_firmware = fields.Char(string="Firmware", readonly=True, copy=False)
    push_user_count = fields.Integer(string="Users on the Machine", readonly=True, copy=False)
    push_fp_count = fields.Integer(string="Fingerprints", readonly=True, copy=False)
    push_face_count = fields.Integer(string="Faces", readonly=True, copy=False)
    push_device_ip = fields.Char(string="Machine Network IP", readonly=True, copy=False,
                                 help="The address the machine says it has on its own network.")

    # Read from the Device Punches (not stored, one grouped read for all machines).
    bio_alias = fields.Char(string="BioCloud Name", compute='_compute_activity', compute_sudo=True,
                            help="The name BioCloud gives this machine, from its newest punch.")
    today_punches = fields.Integer(string="Punches Today", compute='_compute_activity', compute_sudo=True)
    today_people = fields.Integer(string="People Today", compute='_compute_activity', compute_sudo=True)
    week_people = fields.Integer(string="People (7 Days)", compute='_compute_activity', compute_sudo=True)
    clock_errors_30d = fields.Integer(string="Wrong Clock (30 Days)", compute='_compute_activity',
                                      compute_sudo=True)
    unknown_badges_7d = fields.Integer(
        string="Unknown Badges (7 Days)", compute='_compute_activity', compute_sudo=True,
        help="Different badges punched on this machine in the last 7 days that belong to no employee.")
    verify_methods = fields.Char(string="Verify Methods", compute='_compute_activity', compute_sudo=True,
                                 help="How people verified on this machine in the last 30 days.")
    health = fields.Selection(
        [('clock', "Clock Wrong"), ('silent', "Silent"), ('no_out', "No Check-Outs Today"),
         ('unused', "Out of Use"), ('ok', "Working")],
        string="Status", compute='_compute_activity', compute_sudo=True,
        help="Clock Wrong: a punch with a wrong machine clock came in the last 24 hours. "
             "Silent: no punch today by the alert hour. No Check-Outs Today: the evening "
             "check found the morning's people without a punch since midday. Out of Use: "
             "no punch ever, or none for longer than the dormant period. The first that "
             "applies is shown.")

    # See the note in construction_attendance.py: one spelling per series, same
    # resulting constraint, construction_attendance_machine_unique_machine_id.
    if hasattr(models, 'Constraint'):
        _unique_machine_id = models.Constraint(
            'unique(machine_id)',
            'A machine with this ID already exists!',
        )
    else:
        _sql_constraints = [(
            'unique_machine_id',
            'unique(machine_id)',
            'A machine with this ID already exists!',
        )]

    def action_send_employees(self):
        """Queue every active employee with a badge on the machines picked
        (ADMS ones only). Fingerprints are not copied: the finger is enrolled
        at the machine."""
        user = self.env.user
        if not (user.has_group('base.group_system') or user.has_group(ALERT_ADMIN_GROUP)):
            raise AccessError(self.env._("Only HR administrators can send employees to a machine."))
        machines = self.filtered(lambda m: m.push_enabled and m.active)
        employees = self.env['hr.employee'].sudo().search([('barcode', '!=', False)])
        Command = self.env['construction.attendance.device.command']
        queued = Command._construction_queue(
            machines, [('add_user', emp, emp.barcode) for emp in employees]) \
            if machines and employees else 0
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': self.env._("Employees sent to the machine"),
                'message': self.env._(
                    "%(count)s command(s) queued. The machine takes them within a minute. "
                    "Fingerprints are not copied: each new employee enrolls the finger at the machine.",
                    count=queued),
                'type': 'success', 'sticky': False,
            },
        }

    # ------------------------------------------------------------
    # Machine information: ADMS INFO and the activity figures
    # ------------------------------------------------------------
    @staticmethod
    def _construction_parse_info(info):
        """The values of the INFO parameter a ZKTeco machine sends with its
        ADMS poll (/iclock/getrequest), as a dict of field values.

        INFO is comma separated: 0 firmware version, 1 users, 2 fingerprints,
        3 attendance records, 4 machine IP, 5 fingerprint algorithm, 6 face
        algorithm, 7 faces required, 8 faces, 9 flags. Used here: 0, 1, 2, 4
        and 8. A missing or non-numeric part is left out; nothing raises
        (a machine's text is data, never trusted)."""
        parts = [p.strip() for p in (info or '')[:512].split(',')]
        vals = {}

        def part(index):
            return parts[index] if index < len(parts) else ''

        if part(0):
            vals['push_firmware'] = part(0)[:64]
        if part(4):
            vals['push_device_ip'] = part(4)[:64]
        for index, name in ((1, 'push_user_count'), (2, 'push_fp_count'), (8, 'push_face_count')):
            raw = part(index)
            if raw.isascii() and raw.isdigit() and len(raw) <= 9:
                vals[name] = int(raw)
        return vals

    def _construction_note_info(self, info):
        """Keep the machine's own report; write only what changed, so the poll
        every 30 seconds does not write every time."""
        self.ensure_one()
        vals = self._construction_parse_info(info)
        changed = {k: v for k, v in vals.items() if self[k] != v}
        if changed:
            self.write(changed)

    def action_open_punches(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Device Punches: %(machine)s", machine=self.machine_id),
            'res_model': 'construction.attendance.punch',
            'view_mode': 'list,form',
            'domain': [('serial', '=', self.machine_id)],
        }

    @api.depends('silent', 'evening_alert_date', 'last_punch', 'machine_id')
    def _compute_activity(self):
        """All the figures from the punch log, counted by the database for the
        whole recordset (a handful of grouped reads, never a query per machine
        and never the punches themselves: the list of machines shows them)."""
        Punch = self.env['construction.attendance.punch'].sudo()
        now = fields.Datetime.now()
        today = pytz.utc.localize(now).astimezone(site_tz(self.env)).date()
        week_start = today - timedelta(days=6)
        serials = [s for s in self.mapped('machine_id') if s]
        params = self.env['ir.config_parameter'].sudo()
        try:
            dormant_days = int(params.get_param('construction_attendance.alert_dormant_days')
                               or DEFAULT_DORMANT_DAYS)
        except ValueError:
            dormant_days = DEFAULT_DORMANT_DAYS

        today_stats, week_people, unknown, verify, errors, alias = {}, {}, {}, {}, {}, {}
        if serials:
            good = [('serial', 'in', serials), ('clock_error', '=', False)]
            for serial, count, people in Punch._read_group(
                    good + [('local_date', '=', today)], ['serial'],
                    ['__count', 'badge:count_distinct']):
                today_stats[serial] = (count, people)
            week = good + [('local_date', '>=', week_start)]
            for serial, people in Punch._read_group(week, ['serial'], ['badge:count_distinct']):
                week_people[serial] = people
            for serial, people in Punch._read_group(
                    week + [('employee_id', '=', False)], ['serial'], ['badge:count_distinct']):
                unknown[serial] = people
            for serial, method in Punch._read_group(
                    good + [('local_date', '>=', today - timedelta(days=30)),
                            ('verify', '!=', False)], ['serial', 'verify']):
                verify.setdefault(serial, []).append(method)
            for serial, count, newest in Punch._read_group(
                    [('serial', 'in', serials), ('clock_error', '=', True),
                     ('create_date', '>=', now - timedelta(days=30))],
                    ['serial'], ['__count', 'create_date:max']):
                errors[serial] = (count, newest)
            # The name BioCloud gives the machine, from its newest named punch.
            newest_ids = [max_id for _serial, max_id in Punch._read_group(
                [('serial', 'in', serials), ('device_alias', '!=', False)],
                ['serial'], ['id:max'])]
            for row in Punch.browse(newest_ids).read(['serial', 'device_alias']):
                alias[row['serial']] = row['device_alias']

        cutoff = now - timedelta(days=dormant_days)
        for machine in self:
            serial = machine.machine_id
            count, people = today_stats.get(serial, (0, 0))
            error_count, last_error = errors.get(serial, (0, False))
            machine.bio_alias = alias.get(serial) or False
            machine.today_punches = count
            machine.today_people = people
            machine.week_people = week_people.get(serial, 0)
            machine.unknown_badges_7d = unknown.get(serial, 0)
            machine.verify_methods = ', '.join(sorted(verify.get(serial, ()))) or False
            machine.clock_errors_30d = error_count
            if last_error and last_error >= now - timedelta(hours=24):
                machine.health = 'clock'
            elif machine.silent:
                machine.health = 'silent'
            elif machine.evening_alert_date and machine.evening_alert_date == today:
                machine.health = 'no_out'
            elif not machine.last_punch or machine.last_punch < cutoff:
                machine.health = 'unused'
            else:
                machine.health = 'ok'

    @api.model
    def get_machine_project_map(self):
        """Return ``{machine_id: project_id}`` for all active machines.

        Built with a single query so callers can resolve a project without
        searching the database once per attendance line.
        """
        return {
            machine.machine_id: machine.project_id.id
            for machine in self.search([])
            if machine.project_id
        }

    # ------------------------------------------------------------
    # Alerts: silent machines and a failing BioCloud sync
    # ------------------------------------------------------------
    @api.model
    def _construction_alerts_on(self):
        return not str2bool(self.env['ir.config_parameter'].sudo().get_param(
            'construction_attendance.alert_disabled', 'False'))

    @api.model
    def _construction_alert_users(self, company=None):
        """The active internal users to tell: every HR administrator, and the
        time keepers who work in ``company`` (all of them when no company)."""
        def members(xmlid):
            group = self.env.ref(xmlid, raise_if_not_found=False)
            users = group_users(group.sudo()) if group else self.env['res.users']
            return users.filtered(lambda u: u.active and not u.share)

        users = members(ALERT_ADMIN_GROUP)
        for xmlid in ALERT_KEEPER_GROUPS:
            keepers = members(xmlid)
            if company:
                keepers = keepers.filtered(lambda u: company in u.company_ids)
            users |= keepers
        return users

    @api.model
    def _construction_notify(self, subject, body, users, record=None):
        """An inbox notification (and an email for those who chose email)."""
        if not users:
            return
        self.env['mail.thread'].sudo().message_notify(
            model=record._name if record else False,
            res_id=record.id if record else False,
            partner_ids=users.partner_id.ids,
            subject=subject,
            body=body,
        )

    @api.model
    def _construction_local(self, dt):
        """A stored (naive UTC) datetime as site wall time."""
        if not dt:
            return '-'
        return pytz.utc.localize(dt).astimezone(site_tz(self.env)).strftime('%Y-%m-%d %H:%M')

    def _construction_label(self):
        self.ensure_one()
        if self.project_id:
            return "%s (%s)" % (self.machine_id, self.project_id.display_name)
        return self.machine_id

    @api.model
    @_as_odoobot
    def _construction_record_punches(self, last_by_serial):
        """Move each machine's Last Punch forward to the newest punch of this
        sync. A silent machine that punches again is back: its Silent flag is
        cleared and the people told about it are told it works again.

        ``last_by_serial``: ``{serial: naive UTC datetime}``.
        """
        if not last_by_serial:
            return
        machines = self.sudo().with_context(active_test=False).search(
            [('machine_id', 'in', list(last_by_serial))])
        for machine in machines:
            newest = last_by_serial[machine.machine_id]
            if machine.last_punch and newest <= machine.last_punch:
                continue
            was_silent = machine.silent
            machine.write({'last_punch': newest, 'silent': False})
            if was_silent and self._construction_alerts_on():
                company = machine.project_id.company_id or self.env.company
                self._construction_notify(
                    self.env._("Attendance machine back: %(machine)s",
                               machine=machine.machine_id),
                    Markup("<p>%s</p>") % self.env._(
                        "Machine %(machine)s sends punches again. Newest punch: %(time)s.",
                        machine=machine._construction_label(), time=self._construction_local(newest)),
                    self._construction_alert_users(company), record=machine)

    @api.model
    def _construction_is_working_day(self, company, day):
        """True when ``day`` is a working day of the company's working
        schedule and no public holiday of that schedule covers it.

        The public holidays are read where the attendance sheet and the
        payslips read them, construction_payroll's res.company._construction_public_holidays,
        so a day is a holiday for every module or for none (one place, one module)."""
        calendar = company.resource_calendar_id
        if not calendar or calendar.flexible_hours:
            works = day.weekday() != 4      # Friday is the weekly rest day at Construction
        elif hasattr(calendar, '_works_on_date'):
            works = calendar._works_on_date(day)
        else:
            works = str(day.weekday()) in calendar.attendance_ids.mapped('dayofweek')
        if not works:
            return False
        return not company._construction_public_holidays(day, day, calendar=calendar)

    @api.model
    def _construction_sync_result(self, error=None):
        """Keep the health of the BioCloud sync, one call per sync run.

        A failed run counts; after the configured number of failed runs in a
        row everybody concerned is told once. The first run that works again
        clears the count and tells them it works again. A run that works
        while nothing failed before writes nothing, so the hourly cron does not
        touch the parameters (and their cache) every hour.
        """
        params = self.env['ir.config_parameter'].sudo()
        failures = int(params.get_param('construction_attendance.sync_failures') or 0)
        if not error:
            if failures:
                alerted = params.get_param('construction_attendance.sync_alerted')
                for key in ('sync_failures', 'sync_failing_since',
                            'sync_last_error', 'sync_alerted'):
                    params.set_param('construction_attendance.' + key, False)
                if alerted and self._construction_alerts_on():
                    self._construction_notify(
                        self.env._("BioCloud sync works again"),
                        Markup("<p>%s</p>") % self.env._(
                            "The BioCloud sync works again; the punches of the days it "
                            "missed come in with the next runs."),
                        self._construction_alert_users())
            return

        now = fields.Datetime.to_string(fields.Datetime.now())
        failures += 1
        params.set_param('construction_attendance.sync_failures', str(failures))
        if failures == 1:
            params.set_param('construction_attendance.sync_failing_since', now)
        params.set_param('construction_attendance.sync_last_error', ("%s UTC: %s" % (now, error))[:500])
        threshold = int(params.get_param('construction_attendance.alert_failed_runs') or DEFAULT_FAILED_RUNS)
        if (failures >= threshold and not params.get_param('construction_attendance.sync_alerted')
                and self._construction_alerts_on()):
            params.set_param('construction_attendance.sync_alerted', 'True')
            since = fields.Datetime.to_datetime(params.get_param('construction_attendance.sync_failing_since'))
            self._construction_notify(
                self.env._("BioCloud sync is failing"),
                Markup("<p>%s</p><p>%s</p><p>%s</p>") % (
                    self.env._("The last %(runs)s BioCloud syncs failed, the first at %(since)s.",
                               runs=failures, since=self._construction_local(since)),
                    self.env._("Last error: %(error)s", error=error),
                    self.env._(
                        "Until it works again no punch reaches the attendance. Check the "
                        "API URL and token in Settings > Construction Attendance and that BioCloud "
                        "is reachable."),
                ),
                self._construction_alert_users())

    @api.model
    def _construction_check_silent(self, now=None):
        """Mark as silent, and report once, every active machine that sent no
        punch today once the alert hour has passed. Every day is checked,
        Fridays and public holidays included, because sites sometimes work on
        them; the Skip Days Off setting leaves out the days that are not
        working days of the machine's company. A machine never seen punching,
        or quiet for longer than the dormant period, is out of use and left
        alone."""
        if not self._construction_alerts_on():
            return self.browse()
        params = self.env['ir.config_parameter'].sudo()
        alert_hour = float(params.get_param('construction_attendance.alert_hour') or DEFAULT_ALERT_HOUR)
        dormant_days = int(params.get_param('construction_attendance.alert_dormant_days') or DEFAULT_DORMANT_DAYS)
        skip_days_off = str2bool(params.get_param('construction_attendance.alert_skip_days_off', 'False'))

        now = now or fields.Datetime.now()
        now_local = pytz.utc.localize(now).astimezone(site_tz(self.env))
        if now_local.hour + now_local.minute / 60.0 < alert_hour:
            return self.browse()
        today = now_local.date()
        day_start = site_tz(self.env).localize(datetime.combine(today, time.min)) \
            .astimezone(pytz.utc).replace(tzinfo=None)

        candidates = self.sudo().search([
            ('silent', '=', False),
            ('last_punch', '!=', False),
            ('last_punch', '<', day_start),
            ('last_punch', '>=', now - timedelta(days=dormant_days)),
        ])
        silenced = self.browse()
        for machine in candidates:
            company = machine.project_id.company_id or self.env.company
            if skip_days_off and not self._construction_is_working_day(company, today):
                continue
            machine.silent = True
            silenced |= machine
            self._construction_notify(
                self.env._("Attendance machine silent: %(machine)s",
                           machine=machine.machine_id),
                Markup("<p>%s</p><p>%s</p>") % (
                    self.env._(
                        "Machine %(machine)s has sent no punch today. Last punch: %(time)s.",
                        machine=machine._construction_label(),
                        time=self._construction_local(machine.last_punch)),
                    self.env._(
                        "Check its power, its network and its BioCloud connection. "
                        "The punches of this machine reach the attendance only once it "
                        "sends again. This message is sent once; the machine leaves "
                        "the Silent filter with its next punch."),
                ),
                self._construction_alert_users(company), record=machine)
        return silenced

    @api.model
    def _construction_check_evening(self, now=None):
        """Evening check, from the scheduled sync once the evening hour has
        passed: a machine on which at least a few people checked in this
        morning, while fewer than half of them have punched since midday on
        any machine, has probably lost its connection, and today's check-outs
        are missing. Reported once a day per machine; the Skip Days Off
        setting applies as for the silent check. Read from the Device
        Punches, so it sees BioCloud and ADMS machines alike."""
        if not self._construction_alerts_on():
            return self.browse()
        params = self.env['ir.config_parameter'].sudo()
        evening_hour = float(params.get_param('construction_attendance.alert_evening_hour')
                             or DEFAULT_EVENING_HOUR)
        skip_days_off = str2bool(params.get_param('construction_attendance.alert_skip_days_off', 'False'))

        now = now or fields.Datetime.now()
        now_local = pytz.utc.localize(now).astimezone(site_tz(self.env))
        if now_local.hour + now_local.minute / 60.0 < evening_hour:
            return self.browse()
        today = now_local.date()
        machines = self.sudo().search([('evening_alert_date', '!=', today)])
        if not machines:
            return self.browse()
        midday = site_tz(self.env).localize(datetime.combine(today, time(EVENING_MIDDAY_HOUR))) \
            .astimezone(pytz.utc).replace(tzinfo=None)

        normalize = self.env['construction.attendance']._normalize_badge
        morning = {}
        since_midday = set()
        for punch in self.env['construction.attendance.punch'].sudo().search_read(
                [('local_date', '=', today), ('clock_error', '=', False)],
                ['serial', 'badge', 'punch_time']):
            badge = normalize(punch['badge'])
            if punch['punch_time'] < midday:
                morning.setdefault(punch['serial'], set()).add(badge)
            else:
                since_midday.add(badge)

        flagged = self.browse()
        for machine in machines:
            checked_in = morning.get(machine.machine_id, set())
            if len(checked_in) < EVENING_MIN_PEOPLE:
                continue
            checked_out = checked_in & since_midday
            if len(checked_out) * 2 >= len(checked_in):
                continue
            company = machine.project_id.company_id or self.env.company
            if skip_days_off and not self._construction_is_working_day(company, today):
                continue
            machine.evening_alert_date = today
            flagged |= machine
            self._construction_notify(
                self.env._("No check-outs from attendance machine: %(machine)s",
                           machine=machine.machine_id),
                Markup("<p>%s</p><p>%s</p>") % (
                    self.env._(
                        "%(people)s people checked in on machine %(machine)s this morning "
                        "and only %(out)s of them have punched since %(hour)s:00, on any "
                        "machine. Last punch of the machine: %(time)s.",
                        people=len(checked_in), machine=machine._construction_label(),
                        out=len(checked_out), hour=EVENING_MIDDAY_HOUR,
                        time=self._construction_local(machine.last_punch)),
                    self.env._(
                        "The machine has probably lost its connection, so today's "
                        "check-outs are missing. Check its power and its network: the "
                        "punches it kept come in when it connects again, and the nightly "
                        "re-sync picks up the late ones. This message is sent once a day."),
                ),
                self._construction_alert_users(company), record=machine)
        return flagged
