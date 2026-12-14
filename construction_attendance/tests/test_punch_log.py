# -*- coding: utf-8 -*-
from datetime import date, datetime, time, timedelta
from unittest.mock import MagicMock, patch

import pytz

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged

SERVER_TZ = pytz.timezone('Etc/GMT-4')

REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'
# A day of 2037: a database with real data has its own sheets and punches in 2026.
DAY = date(2037, 10, 5)
SERIAL = 'PLOG-DEV-1'
STATE_KEYS = ('alert_disabled', 'alert_evening_hour', 'alert_skip_days_off',
              'clock_log_since', 'clock_valid_year', 'sweep_days',
              'sync_failures', 'sync_failing_since', 'sync_last_error', 'sync_alerted')


def utc(day, hour, minute=0, second=0):
    """Site wall time on ``day`` as a stored (naive UTC) datetime."""
    return SERVER_TZ.localize(datetime.combine(day, time(hour, minute, second))) \
        .astimezone(pytz.utc).replace(tzinfo=None)


def trx(badge, local, bio_id=None, serial=SERIAL, name=None):
    """One BioCloud transaction, its time the machine's local time."""
    return {
        'VerifyTime': local, 'BadgeNumber': badge, 'DeviceSerialNumber': serial,
        'DeviceAliasName': 'PLOG_1', 'Id': bio_id, 'EmployeeName': name or badge,
        'VerifyType': 'Finger', 'Status': 'Check In',
    }


@tagged('post_install', '-at_install', 'construction_attendance_punch_log')
class TestPunchLog(TransactionCase):
    """every BioCloud punch is kept in Device Punches; the punches of a
    machine whose clock was wrong are found, kept apart and reported; a badge
    of nobody is reported once and each morning; a machine whose morning
    people have no check-out by the evening is reported; and the days before
    today are read again each night."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.ICP = cls.env['ir.config_parameter'].sudo()
        cls.message_floor = cls.env['mail.message'].sudo().search(
            [], order='id desc', limit=1).id or 0
        for key in STATE_KEYS:
            cls.ICP.set_param('construction_attendance.' + key, False)
        cls.ICP.set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        cls.ICP.set_param('construction_attendance.api_token', 'test-token')
        # The log has its starting point already: new badges are told.
        cls.ICP.set_param('construction_attendance.punch_log_since', '2030-01-01 00:00:00')

        cls.Sheet = cls.env['construction.attendance']
        cls.Machine = cls.env['construction.attendance.machine']
        cls.Punch = cls.env['construction.attendance.punch'].sudo()
        cls.company = cls.env.company
        own = {'company_id': cls.company.id, 'company_ids': [(6, 0, cls.company.ids)]}
        cls.hr_admin = new_test_user(
            cls.env, 'plog_hr_admin', 'base.group_user,construction_attendance.group_construction_hr_admin', **own)
        cls.keeper = new_test_user(
            cls.env, 'plog_keeper', 'base.group_user,construction_attendance.group_construction_time_keeper', **own)
        cls.project = cls.env['project.project'].create(
            {'name': "Punch Log Site", 'company_id': cls.company.id})
        cls.machine = cls.Machine.create({'machine_id': SERIAL, 'project_id': cls.project.id})
        cls.employees = cls.env['hr.employee'].create([
            {'name': "Punch Log %s" % n, 'barcode': 'PLOG00%s' % n, 'company_id': cls.company.id}
            for n in range(1, 4)])
        cls.sheet = cls.Sheet.search([('date', '=', DAY)], limit=1) or cls.Sheet.create(
            {'name': "Punch log day", 'date': DAY, 'type': 'Regular Day'})

    def _notes(self, subject, record=None):
        domain = [('message_type', '=', 'user_notification'),
                  ('id', '>', self.message_floor), ('subject', '=', subject)]
        if record:
            domain += [('model', '=', record._name), ('res_id', '=', record.id)]
        return self.env['mail.message'].sudo().search(domain)

    def _response(self, punches=(), status=200):
        response = MagicMock(status_code=status)
        response.json.return_value = {'message': list(punches)}
        return response

    def _sync(self, punches):
        with patch(REQUESTS_POST, return_value=self._response(punches)):
            self.assertTrue(self.sheet.fetch_bioclock_data())
        self.env.invalidate_all()

    def _punches(self, **kw):
        domain = [('serial', '=', SERIAL)] + [(k, '=', v) for k, v in kw.items()]
        return self.Punch.search(domain)

    def _line(self, employee):
        return self.env['construction.attendance.line'].sudo().search([
            ('employee_id', '=', employee.id), ('external_id', '=', self.sheet.id)])

    # ------------------------------------------------------------------
    def test_every_punch_stored_once(self):
        emp = self.employees[0]
        punches = [trx('PLOG001', '2037-10-05 07:00:00', 101),
                   trx('PLOG001', '2037-10-05 16:00:00', 102),
                   trx('PLOGX99', '2037-10-05 07:10:00', 103, name="Stranger")]
        self._sync(punches)
        stored = self._punches()
        self.assertEqual(len(stored), 3)
        self.assertEqual(set(stored.mapped('source')), {'biocloud'})
        first = stored.filtered(lambda p: p.biocloud_id == 101)
        self.assertEqual(first.employee_id, emp)
        self.assertEqual(first.machine_id, self.machine)
        self.assertEqual(first.local_date, DAY)
        self.assertEqual(first.punch_time, utc(DAY, 7))
        self.assertEqual(first.device_alias, 'PLOG_1')
        self.assertFalse(first.clock_error)
        stranger = stored.filtered(lambda p: p.badge == 'PLOGX99')
        self.assertFalse(stranger.employee_id, "a badge of nobody is kept too")
        self.assertEqual(stranger.bio_name, "Stranger")

        self._sync(punches)
        self.assertEqual(len(self._punches()), 3, "a punch read again is not stored twice")

        line = self._line(emp)
        self.assertEqual(line.first_punch, utc(DAY, 7))
        self.assertEqual(line.last_punch, utc(DAY, 16), "the line still follows BioCloud")
        self.assertEqual(line.punch_trail, "07:00 PLOG_1 · 16:00 PLOG_1")

        # The badge is put on an employee afterwards: its punches get him.
        late = self.env['hr.employee'].create(
            {'name': "Punch Log Late", 'barcode': 'PLOGX99', 'company_id': self.company.id})
        self._sync(punches)
        self.assertEqual(stranger.employee_id, late)

    def test_unknown_badge_told_once_then_in_the_morning(self):
        self._sync([trx('PLOGX98', '2037-10-05 07:10:00', 301, name="Mystery")])
        subject = "Unknown badge on an attendance machine: PLOGX98"
        notes = self._notes(subject, self.machine)
        self.assertEqual(len(notes), 1)
        self.assertIn(self.hr_admin.partner_id, notes.partner_ids)
        self.assertIn(self.keeper.partner_id, notes.partner_ids)
        self.assertIn("Mystery", notes.body)

        self._sync([trx('PLOGX98', '2037-10-05 07:10:00', 301),
                    trx('PLOGX98', '2037-10-05 12:00:00', 302)])
        self.assertEqual(len(self._notes(subject)), 1, "told once per badge")

        # A known employee's punch is no news.
        self._sync([trx('PLOG002', '2037-10-05 07:20:00', 303)])
        self.assertFalse(self._notes("Unknown badge on an attendance machine: PLOG002"))

        # The first run of the log tells nobody and marks its starting point.
        self.ICP.set_param('construction_attendance.punch_log_since', False)
        self._sync([trx('PLOGX97', '2037-10-05 08:00:00', 304)])
        self.assertFalse(self._notes("Unknown badge on an attendance machine: PLOGX97"))
        self.assertTrue(self.ICP.get_param('construction_attendance.punch_log_since'))

        # An old punch is not told at once (a replay of an old month).
        old = self.Punch.create({
            'serial': SERIAL, 'badge': 'PLOGX96', 'source': 'biocloud',
            'punch_time': datetime(2020, 3, 1, 4), 'local_date': date(2020, 3, 1)})
        self.Sheet._construction_alert_new_badges(old)
        self.assertFalse(self._notes("Unknown badge on an attendance machine: PLOGX96"))

        # The morning follow-up lists the day's unknown badges.
        self.Sheet._construction_unknown_badge_digest(DAY)
        digest = self._notes("Unknown badges on 05/10/2037: 2")
        self.assertEqual(len(digest), 1)
        self.assertIn(self.keeper.partner_id, digest.partner_ids)
        self.assertIn("PLOGX98", digest.body)
        self.assertIn("PLOGX97", digest.body)
        self.assertNotIn("PLOG002", digest.body)

        self.ICP.set_param('construction_attendance.alert_disabled', 'True')
        self.Sheet._construction_daily_follow_up()
        self._sync([trx('PLOGX95', '2037-10-05 09:00:00', 305)])
        self.assertFalse(self._notes("Unknown badge on an attendance machine: PLOGX95"),
                         "alerts turned off")

    def test_wrong_clock_punches(self):
        emp1, emp2, emp3 = self.employees
        # The machine's correct punches around the reset, by BioCloud's order.
        self._sync([trx('PLOG001', '2037-10-05 07:00:00', 200),
                    trx('PLOG002', '2037-10-05 10:55:00', 210)])

        bad = [trx('PLOG003', '1970-01-01 00:00:37', 201),
               trx('PLOG003', '1970-01-01 00:43:54', 202),
               trx('PLOGX94', '1970-01-01 00:20:00', 203)]
        calls = []

        def answer(url, headers=None, json=None, timeout=None):
            calls.append(json)
            return self._response(bad if json['StartDate'].startswith('1970') else [])

        # The first sync of an hour.
        now = fields.Datetime.now().replace(minute=5, second=0, microsecond=0)
        with patch(REQUESTS_POST, side_effect=answer):
            first = self.Sheet._construction_check_clock_errors(now=now)
        self.assertEqual(len(first), 3, "the first check keeps what it finds")
        self.assertFalse(self._notes("Attendance machine clock wrong: %s" % SERIAL),
                         "and tells nobody: it is the starting point")
        self.assertTrue(all(first.mapped('clock_error')))
        self.assertFalse(any(first.mapped('local_date')), "a wrong-clock punch is on no day")
        self.assertEqual(len(calls), 2, "one request before the valid year, one ahead")
        this_year = pytz.utc.localize(now).astimezone(SERVER_TZ).year
        self.assertEqual(calls[0]['EndDate'], '%s-12-31 23:59:59' % (this_year - 2),
                         "empty setting: punches before last year are wrong")

        with patch(REQUESTS_POST, side_effect=answer):
            self.assertFalse(self.Sheet._construction_check_clock_errors(now=now + timedelta(minutes=20)))
        self.assertEqual(len(calls), 2, "checked on the first sync of each hour only")

        bad.append(trx('PLOG002', '2020-01-01 00:48:00', 204))
        self.ICP.set_param('construction_attendance.clock_valid_year', str(this_year))
        with patch(REQUESTS_POST, side_effect=answer):
            new = self.Sheet._construction_check_clock_errors(now=now + timedelta(hours=1))
        self.assertEqual(calls[-2]['EndDate'], '%s-12-31 23:59:59' % (this_year - 1),
                         "the setting moves the limit")
        self.assertEqual(len(new), 1, "only the new wrong-clock punch")
        self.assertEqual(new.employee_id, emp2)
        self.assertEqual(new.made_after, utc(DAY, 7))
        self.assertEqual(new.made_before, utc(DAY, 10, 55))
        notes = self._notes("Attendance machine clock wrong: %s" % SERIAL, self.machine)
        self.assertEqual(len(notes), 1)
        self.assertIn(self.keeper.partner_id, notes.partner_ids)
        self.assertIn("2020-01-01 00:48", notes.body)

        # The wrong-clock punches never reach a line.
        self._sync([trx('PLOG001', '2037-10-05 07:00:00', 200)])
        # A new day has a line for every employee; emp3's holds no punch.
        line3 = self._line(emp3)
        self.assertFalse(line3.first_punch or line3.device_first_punch or line3.punch_trail,
                         "emp3 punched only with the wrong clock")
        self.assertFalse(self.env['construction.attendance.line'].sudo().search(
            [('employee_id', '=', emp3.id)]).filtered(lambda l: l.date and l.date.year < 2000))
        self.assertEqual(self._line(emp1).punch_trail, "07:00 PLOG_1",
                         "the trail leaves the wrong-clock punches out")

    def test_no_check_outs_in_the_evening(self):
        Machine = self.Machine
        other = Machine.create({'machine_id': 'PLOG-DEV-2', 'project_id': self.project.id})
        exit_gate = Machine.create({'machine_id': 'PLOG-DEV-3', 'project_id': self.project.id})
        few = Machine.create({'machine_id': 'PLOG-DEV-4', 'project_id': self.project.id})

        def punch(serial, badge, hour, minute=0):
            return {'serial': serial, 'badge': badge, 'source': 'biocloud',
                    'punch_time': utc(DAY, hour, minute), 'local_date': DAY}

        vals = []
        # Six in on the machine, one of them out since midday.
        vals += [punch(SERIAL, 'EV-A%s' % n, 7, n) for n in range(6)]
        vals += [punch(SERIAL, 'EV-A0', 16)]
        # Six in on the other, four out on a third machine: not missing.
        vals += [punch('PLOG-DEV-2', 'EV-B%s' % n, 7, n) for n in range(6)]
        vals += [punch('PLOG-DEV-3', 'EV-B%s' % n, 16, n) for n in range(4)]
        # Three in, none out: too few to judge.
        vals += [punch('PLOG-DEV-4', 'EV-C%s' % n, 7, n) for n in range(3)]
        self.Punch.create(vals)

        self.assertFalse(Machine._construction_check_evening(now=utc(DAY, 18)),
                         "before the evening hour nothing is checked")
        self.assertEqual(Machine._construction_check_evening(now=utc(DAY, 19)), self.machine)
        self.assertEqual(self.machine.evening_alert_date, DAY)
        subject = "No check-outs from attendance machine: %s" % SERIAL
        notes = self._notes(subject, self.machine)
        self.assertEqual(len(notes), 1)
        self.assertIn(self.hr_admin.partner_id, notes.partner_ids)
        for machine in (other, exit_gate, few):
            self.assertFalse(machine.evening_alert_date)

        self.assertFalse(Machine._construction_check_evening(now=utc(DAY, 19, 10)), "once a day")
        self.assertEqual(len(self._notes(subject)), 1)

    def test_nightly_sweep_reads_the_days_before_today(self):
        today = pytz.utc.localize(fields.Datetime.now()).astimezone(SERVER_TZ).date()
        model = type(self.Sheet)
        with patch.object(model, 'fetch_bioclock_data', return_value=True) as fetch:
            self.Sheet._construction_nightly_sweep()
            fetch.assert_called_once_with(start_date=today - timedelta(days=14),
                                          end_date=today - timedelta(days=1))
            fetch.reset_mock()
            self.ICP.set_param('construction_attendance.sweep_days', '3')
            self.Sheet._construction_nightly_sweep()
            fetch.assert_called_once_with(start_date=today - timedelta(days=3),
                                          end_date=today - timedelta(days=1))
            fetch.reset_mock()
            self.ICP.set_param('construction_attendance.sweep_days', '0')
            self.Sheet._construction_nightly_sweep()
            fetch.assert_not_called()

        # The 10-minute sync held the lock: the sweep runs again shortly.
        self.ICP.set_param('construction_attendance.sweep_days', False)
        cron = self.env.ref('construction_attendance.ir_cron_construction_nightly_sweep')
        Trigger = self.env['ir.cron.trigger'].sudo()
        before = Trigger.search_count([('cron_id', '=', cron.id)])
        with patch.object(model, 'fetch_bioclock_data', return_value=False):
            self.Sheet._construction_nightly_sweep()
        self.assertEqual(Trigger.search_count([('cron_id', '=', cron.id)]), before + 1)

    def test_scheduled_sync_runs_the_checks_and_survives_them(self):
        today = fields.Date.context_today(self.Sheet)
        if not self.Sheet.search([('date', '=', today)]):
            self.Sheet.create({'name': "Punch log today", 'date': today, 'type': 'Regular Day'})
        sheet_model, machine_model = type(self.Sheet), type(self.Machine)
        with patch.object(sheet_model, '_construction_check_clock_errors',
                          side_effect=ValueError("boom")) as clock, \
                patch.object(machine_model, '_construction_check_evening') as evening, \
                patch(REQUESTS_POST, return_value=self._response()), \
                self.assertLogs('odoo.addons.construction_attendance.models.construction_attendance', 'ERROR'):
            self.assertTrue(self.Sheet.fetch_bioclock_data(),
                            "a failing check never fails the sync")
            clock.assert_called_once()
            evening.assert_called_once()
            self.assertFalse(self.ICP.get_param('construction_attendance.sync_failures'))

        with patch.object(sheet_model, '_construction_check_clock_errors') as clock, \
                patch.object(machine_model, '_construction_check_evening') as evening, \
                patch(REQUESTS_POST, return_value=self._response(status=500)):
            self.Sheet.fetch_bioclock_data()
            clock.assert_not_called()
            evening.assert_not_called()

        with patch.object(sheet_model, '_construction_check_clock_errors') as clock, \
                patch(REQUESTS_POST, return_value=self._response()):
            self.sheet.fetch_bioclock_data()
            clock.assert_not_called()
