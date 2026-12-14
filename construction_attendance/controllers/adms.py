# -*- coding: utf-8 -*-
"""ZKTeco ADMS ("PUSH") receiving: a machine whose Cloud Server setting points
at this Odoo sends its punches here instead of through BioCloud.

The device speaks plain text over HTTP(S) and holds no Odoo session, so the
routes are public. What guards them is the allow-list: only the serial number
of an active machine with "Sends to Odoo (ADMS)" turned on is served; every
other request is refused and nothing of it is stored. The body is parsed into
a few fields and never echoed.
"""
import logging
from collections import defaultdict
from datetime import datetime, timedelta

import pytz

from odoo import fields, http
from odoo.http import request

from odoo.addons.construction_attendance.models.construction_attendance import BIOCLOCK_SYNC_LOCK, site_tz

_logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_AGE_DAYS = 31
# A machine talks every 30 seconds or so; Odoo notes the contact at most once a minute.
SEEN_EVERY = timedelta(seconds=60)
FUTURE_LIMIT = timedelta(hours=1)
# A command the machine did not answer is handed out again after 30 minutes, 3 times at most.
RESEND_AFTER = timedelta(minutes=30)
MAX_TRIES = 3
MAX_COMMANDS = 20
PARAM_MAX_AGE = 'construction_attendance.push_max_age_days'


def _utcnow():
    """Naive UTC now; one place so a test can fix the clock."""
    return datetime.utcnow()


def _text(body, status=200):
    return request.make_response(
        body, headers=[('Content-Type', 'text/plain; charset=utf-8')], status=status)


class ConstructionAttendanceADMS(http.Controller):

    # ------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------
    def _machine(self):
        """The machine of the SN in the query, if it may push; else an empty set."""
        serial = (request.httprequest.args.get('SN') or '').strip()[:64]
        Machine = request.env['construction.attendance.machine'].sudo()
        if not serial:
            return Machine
        return Machine.search([
            ('machine_id', '=', serial), ('push_enabled', '=', True)], limit=1)

    def _note_contact(self, machine):
        now = _utcnow()
        ip = (request.httprequest.remote_addr or '')[:64]
        if (not machine.push_last_seen or now - machine.push_last_seen >= SEEN_EVERY
                or machine.push_last_ip != ip):
            machine.write({'push_last_seen': fields.Datetime.to_string(now),
                           'push_last_ip': ip})

    def _guard(self):
        """(machine, None) for a machine that may push, else (None, response)."""
        machine = self._machine()
        if not machine:
            _logger.info("ADMS: request from an unknown or disabled device refused.")
            return None, _text('Unknown device', status=403)
        length = request.httprequest.content_length or 0
        if length > MAX_BODY_BYTES:
            return None, _text('Payload too large', status=413)
        self._note_contact(machine)
        return machine, None

    @staticmethod
    def _timezone_hours():
        offset = datetime.now(site_tz(request.env)).utcoffset().total_seconds() / 3600
        return int(offset) if offset == int(offset) else offset

    # ------------------------------------------------------------
    # Routes
    # ------------------------------------------------------------
    @http.route('/iclock/cdata', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, save_session=False)
    def cdata(self, **kwargs):
        machine, refusal = self._guard()
        if refusal:
            return refusal
        if request.httprequest.method == 'GET':
            return self._handshake(machine)
        table = (request.httprequest.args.get('table') or '').upper()
        if table != 'ATTLOG':
            # OPERLOG, ATTPHOTO, USERINFO, BIODATA...: acknowledged, not kept.
            return _text('OK')
        return self._attlog(machine)

    @http.route('/iclock/getrequest', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, save_session=False)
    def getrequest(self, **kwargs):
        machine, refusal = self._guard()
        if refusal:
            return refusal
        info = request.httprequest.args.get('INFO')
        if info:
            machine._construction_note_info(info)
        return self._commands(machine)

    @http.route('/iclock/devicecmd', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, save_session=False)
    def devicecmd(self, **kwargs):
        machine, refusal = self._guard()
        if refusal:
            return refusal
        return self._command_results(machine)

    @http.route('/iclock/fdata', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, save_session=False)
    def fdata(self, **kwargs):
        machine, refusal = self._guard()
        return refusal or _text('OK')

    # ------------------------------------------------------------
    # Commands for the machine (user list)
    # ------------------------------------------------------------
    def _commands(self, machine):
        """Hand the machine its waiting commands: queued ones, and sent ones the
        machine never answered after RESEND_AFTER (up to MAX_TRIES times)."""
        Command = request.env['construction.attendance.device.command'].sudo()
        now = _utcnow()
        cutoff = fields.Datetime.to_string(now - RESEND_AFTER)
        stale = Command.search([
            ('machine_id', '=', machine.id), ('state', '=', 'sent'),
            ('sent_at', '<=', cutoff), ('tries', '>=', MAX_TRIES)])
        if stale:
            stale.write({'state': 'failed'})
        commands = Command.search([
            ('machine_id', '=', machine.id),
            '|', ('state', '=', 'queued'),
            '&', '&', ('state', '=', 'sent'), ('sent_at', '<=', cutoff),
            ('tries', '<', MAX_TRIES)], order='id', limit=MAX_COMMANDS)
        if not commands:
            return _text('OK')
        lines = ['C:%s:%s' % (cmd.id, cmd.command) for cmd in commands]
        stamp = fields.Datetime.to_string(now)
        for cmd in commands:
            cmd.write({'state': 'sent', 'sent_at': stamp, 'tries': cmd.tries + 1})
        return _text('\n'.join(lines))

    def _command_results(self, machine):
        """The machine's answers: one "ID=<id>&Return=<code>&CMD=<cmd>" per line.
        Only commands of this machine are touched."""
        body = request.httprequest.get_data(cache=True)
        if len(body) > MAX_BODY_BYTES:
            return _text('Payload too large', status=413)
        answers = {}
        for raw in body.decode('utf-8', errors='replace').splitlines():
            fields_ = dict(
                part.split('=', 1) for part in raw.strip().split('&') if '=' in part)
            try:
                answers[int(fields_.get('ID', ''))] = int(fields_.get('Return', ''))
            except ValueError:
                continue
        if answers:
            Command = request.env['construction.attendance.device.command'].sudo()
            stamp = fields.Datetime.to_string(_utcnow())
            for cmd in Command.search([
                    ('machine_id', '=', machine.id), ('id', 'in', list(answers))]):
                code = answers[cmd.id]
                cmd.write({'return_code': code, 'done_at': stamp,
                           'state': 'done' if code >= 0 else 'failed'})
        return _text('OK')

    # ------------------------------------------------------------
    # Handshake and punches
    # ------------------------------------------------------------
    def _handshake(self, machine):
        lines = [
            'GET OPTION FROM: %s' % machine.machine_id,
            'ATTLOGStamp=%s' % (machine.push_attlog_stamp or 'None'),
            'OPERLOGStamp=9999',
            'ATTPHOTOStamp=None',
            'ErrorDelay=30',
            'Delay=30',
            'TransTimes=00:00;14:05',
            'TransInterval=1',
            'TransFlag=TransData AttLog',
            'TimeZone=%s' % self._timezone_hours(),
            'Realtime=1',
            'Encrypt=None',
        ]
        return _text('\n'.join(lines))

    @staticmethod
    def _parse_line(raw):
        """(badge, local naive datetime, status, verify) or None when malformed."""
        parts = raw.strip().split('\t')
        if len(parts) < 2:
            parts = raw.strip().split()
            if len(parts) >= 3:
                # "PIN date time status verify" separated by blanks
                parts = [parts[0], '%s %s' % (parts[1], parts[2])] + parts[3:]
        if len(parts) < 2:
            return None
        badge = parts[0].strip()[:64]
        if not badge:
            return None
        try:
            local = datetime.strptime(parts[1].strip(), '%Y-%m-%d %H:%M:%S')
        except ValueError:
            return None
        status = parts[2].strip()[:16] if len(parts) > 2 else ''
        verify = parts[3].strip()[:16] if len(parts) > 3 else ''
        return badge, local, status, verify

    def _attlog(self, machine):
        env = request.env
        body = request.httprequest.get_data(cache=True)
        if len(body) > MAX_BODY_BYTES:
            return _text('Payload too large', status=413)
        raw_lines = [ln for ln in body.decode('utf-8', errors='replace').splitlines()
                     if ln.strip()]
        received = len(raw_lines)

        now = _utcnow()
        params = env['ir.config_parameter'].sudo()
        try:
            max_age = int(params.get_param(PARAM_MAX_AGE) or DEFAULT_MAX_AGE_DAYS)
        except ValueError:
            max_age = DEFAULT_MAX_AGE_DAYS
        oldest = now - timedelta(days=max(max_age, 1))
        latest = now + FUTURE_LIMIT

        parsed = {}
        skipped = 0
        for raw in raw_lines:
            item = self._parse_line(raw)
            if not item:
                skipped += 1
                continue
            badge, local, status, verify = item
            when = site_tz(env).localize(local).astimezone(pytz.utc).replace(tzinfo=None)
            if when > latest or when < oldest:
                skipped += 1
                continue
            parsed.setdefault((badge, when), (local.date(), status, verify))
        if skipped:
            _logger.info("ADMS %s: %s of %s punch line(s) skipped.",
                         machine.machine_id, skipped, received)

        stamp = (request.httprequest.args.get('Stamp') or '').strip()[:32]

        # Pushes and the BioCloud sync never write the same lines at once.
        env.cr.execute("SELECT pg_advisory_xact_lock(%s)", (BIOCLOCK_SYNC_LOCK,))

        Punch = env['construction.attendance.punch'].sudo()
        touched = set()
        if parsed:
            serial = machine.machine_id
            times = {when for _badge, when in parsed}
            already = {
                (p.badge, p.punch_time) for p in Punch.search([
                    ('serial', '=', serial), ('punch_time', 'in', list(times))])}
            fresh = {key: val for key, val in parsed.items() if key not in already}

            Employee = env['hr.employee'].sudo().with_context(active_test=False)
            normalize = env['construction.attendance']._normalize_badge
            employee_by_badge = {}
            for emp in Employee.search([('barcode', '!=', False)]):
                employee_by_badge.setdefault(normalize(emp.barcode), emp)

            ip = (request.httprequest.remote_addr or '')[:64]
            vals_list = []
            for (badge, when), (day, status, verify) in fresh.items():
                employee = employee_by_badge.get(normalize(badge))
                vals_list.append({
                    'machine_id': machine.id, 'serial': serial, 'badge': badge,
                    'punch_time': fields.Datetime.to_string(when), 'local_date': day,
                    'status': status, 'verify': verify,
                    'employee_id': employee.id if employee else False,
                    'remote_ip': ip,
                })
                if employee:
                    touched.add((employee.id, day))
            if vals_list:
                try:
                    with env.cr.savepoint():
                        Punch.create(vals_list)
                except Exception:
                    # Never lose the whole batch to a punch stored meanwhile:
                    # the machine resends what it was not told OK for.
                    _logger.exception("ADMS %s: punches not stored.", serial)
                    return _text('ERROR', status=500)

            if touched:
                env['construction.attendance'].sudo()._construction_apply_device_punches(touched)
            newest = max(times)
            env['construction.attendance.machine'].sudo()._construction_record_punches({serial: newest})

        if stamp and stamp != machine.push_attlog_stamp:
            machine.write({'push_attlog_stamp': stamp})
        return _text('OK: %s' % received)
