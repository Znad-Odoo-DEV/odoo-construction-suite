# -*- coding: utf-8 -*-
from datetime import date, datetime, time, timedelta
from unittest.mock import MagicMock, patch

import pytz

from odoo.tests import TransactionCase, tagged

from odoo.addons.construction_attendance.models.construction_attendance import (
    _net_worked_hours, _site_segments, _split_hours, _work_day)

SERVER_TZ = pytz.timezone('Etc/GMT-4')

REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'
# Days of 2038: a database with real data has its own sheets and punches in 2026.
NIGHT = date(2038, 3, 1)            # Monday: the night starts here
MORNING = date(2038, 3, 2)          # Tuesday: the night ends here
SITES = date(2038, 3, 3)            # Wednesday
HOLIDAY = date(2038, 3, 4)          # Thursday, made a public holiday below
FRIDAY = date(2038, 3, 5)
BEFORE = date(2038, 3, 8)           # Monday
OFFLINE = date(2038, 3, 9)          # Tuesday
CLOCK = date(2038, 3, 10)           # Wednesday
DAYS = (NIGHT, MORNING, SITES, HOLIDAY, FRIDAY, BEFORE, OFFLINE, CLOCK)


def utc(day, hour, minute=0):
    """Site wall time on ``day`` as a stored (naive UTC) datetime."""
    return SERVER_TZ.localize(datetime.combine(day, time(hour, minute))) \
        .astimezone(pytz.utc).replace(tzinfo=None)


def trx(badge, local, bio_id, serial):
    return {
        'VerifyTime': local, 'BadgeNumber': badge, 'DeviceSerialNumber': serial,
        'DeviceAliasName': serial, 'Id': bio_id, 'EmployeeName': badge,
        'VerifyType': 'Finger', 'Status': 'Check In',
    }


@tagged('post_install', '-at_install', 'construction_attendance_256')
class TestNightSitesStatus(TransactionCase):
    """a night shift is one line; a day on several sites is split by the
    time on each; each day has a status; a machine problem keeps a day with
    no punch from counting as absent until HR decides; a quick sync puts new
    punches on their lines."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        ICP = cls.env['ir.config_parameter'].sudo()
        ICP.set_param('construction_attendance.late_grace_minutes', 15)
        ICP.set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        ICP.set_param('construction_attendance.api_token', 'test-token')
        ICP.set_param('construction_attendance.punch_log_since', '2030-01-01 00:00:00')
        ICP.set_param('construction_attendance.alert_disabled', True)

        cls.Sheet = cls.env['construction.attendance']
        cls.Line = cls.env['construction.attendance.line'].sudo()
        cls.Punch = cls.env['construction.attendance.punch'].sudo()
        cls.company = cls.env.company
        rows = []
        for day in range(7):
            rows += [(0, 0, {'name': 'Evening %s' % day, 'dayofweek': str(day),
                             'hour_from': 18.0, 'hour_to': 24.0, 'day_period': 'afternoon'}),
                     (0, 0, {'name': 'Morning %s' % day, 'dayofweek': str(day),
                             'hour_from': 0.0, 'hour_to': 4.0, 'day_period': 'morning'})]
        cls.night_cal = cls.env['resource.calendar'].create({
            'name': "NSS Night 18-04", 'tz': 'Etc/GMT-4', 'construction_night_shift': True,
            'attendance_ids': [(5, 0, 0)] + rows,
        })
        Project = cls.env['project.project']
        cls.site_a = Project.create({'name': "NSS Site A", 'company_id': cls.company.id})
        cls.site_b = Project.create({'name': "NSS Site B", 'company_id': cls.company.id})
        cls.site_n = Project.create({'name': "NSS Night Site", 'company_id': cls.company.id,
                                     'construction_resource_calendar_id': cls.night_cal.id})
        Machine = cls.env['construction.attendance.machine']
        cls.machines = {
            'NSS-A': Machine.create({'machine_id': 'NSS-A', 'project_id': cls.site_a.id}),
            'NSS-B': Machine.create({'machine_id': 'NSS-B', 'project_id': cls.site_b.id}),
            'NSS-N': Machine.create({'machine_id': 'NSS-N', 'project_id': cls.site_n.id}),
        }
        Employee = cls.env['hr.employee']
        names = ('night', 'day', 'site', 'st1', 'st2', 'st3', 'st4', 'st5', 'off1', 'off2',
                 'clk1', 'clk2')
        cls.emp = {}
        for n, name in enumerate(names, start=1):
            vals = {'name': "NSS %s" % name, 'barcode': 'NSS%04d' % n,
                    'company_id': cls.company.id}
            if name == 'night':
                vals['resource_calendar_id'] = cls.night_cal.id
            cls.emp[name] = Employee.create(vals)
        cls.sheets = {}
        for day in DAYS:
            lines = [(0, 0, {'employee_id': e.id, 'attendance_id': e.barcode,
                             'hr_employee_id': e.id}) for e in cls.emp.values()]
            sheet = cls.Sheet.search([('date', '=', day)], limit=1)
            if sheet:
                sheet.write({'line_ids': lines})
            else:
                sheet = cls.Sheet.create({
                    'name': "NSS %s" % day, 'date': day, 'line_ids': lines,
                    'type': 'Off Day' if day.weekday() == 4 else 'Regular Day'})
            cls.sheets[day] = sheet

    # ------------------------------------------------------------------
    def _line(self, name, day):
        return self.Line.search([('employee_id', '=', self.emp[name].id),
                                 ('external_id', '=', self.sheets[day].id)])

    def _adms(self, name, serial, day, hour, minute=0, **vals):
        employee = self.emp[name]
        return self.Punch.create(dict({
            'source': 'adms', 'serial': serial, 'badge': employee.barcode,
            'punch_time': utc(day, hour, minute), 'local_date': day,
            'employee_id': employee.id, 'machine_id': self.machines[serial].id,
        }, **vals))

    def _set(self, name, day, first, last):
        line = self._line(name, day)
        line.with_context(skip_punch_notification=True).write(
            {'first_punch': first, 'last_punch': last})
        return line

    def _response(self, punches):
        response = MagicMock(status_code=200)
        response.json.return_value = {'message': list(punches)}
        return response

    # ------------------------------------------------------------------
    # The helpers
    # ------------------------------------------------------------------
    def test_split_hours(self):
        self.assertEqual(_split_hours([(1, 0.5), (2, 0.5)], 8.0, 2.0),
                         [(1, 5.0, 0.0), (2, 3.0, 2.0)],
                         "regular hours first, overtime on the last hours")
        parts = _split_hours([(1, 0.25), (2, 0.5), (1, 0.25)], 6.0, 2.0)
        self.assertEqual(parts, [(1, 2.0, 2.0), (2, 4.0, 0.0)])
        self.assertAlmostEqual(sum(p[1] for p in parts), 6.0)
        self.assertAlmostEqual(sum(p[2] for p in parts), 2.0)
        self.assertEqual(_split_hours([], 8.0, 0.0), [])
        self.assertEqual(_site_segments('not json'), [])
        self.assertEqual(_site_segments(False), [])

    def test_work_day(self):
        night = (frozenset({5}), frozenset({'NIGHT-SN'}))
        morning = SERVER_TZ.localize(datetime.combine(MORNING, time(4)))
        evening = SERVER_TZ.localize(datetime.combine(MORNING, time(19)))
        self.assertEqual(_work_day(morning, 5, 'DAY-SN', night), NIGHT)
        self.assertEqual(_work_day(morning, 6, 'NIGHT-SN', night), NIGHT)
        self.assertEqual(_work_day(morning, 6, 'DAY-SN', night), MORNING)
        self.assertEqual(_work_day(evening, 5, 'NIGHT-SN', night), MORNING)
        self.assertEqual(_work_day(morning, 5, 'DAY-SN', None), MORNING)

    def test_overnight_break(self):
        self.assertEqual(_net_worked_hours(utc(NIGHT, 18), utc(MORNING, 4), SERVER_TZ), 9.0,
                         "a night of 10 hours has its break")
        self.assertEqual(_net_worked_hours(utc(NIGHT, 22), utc(MORNING, 3), SERVER_TZ), 5.0,
                         "a short night has none")
        self.assertEqual(_net_worked_hours(utc(SITES, 7), utc(SITES, 16), SERVER_TZ), 8.0,
                         "a day keeps the afternoon rule")

    # ------------------------------------------------------------------
    # Night shift
    # ------------------------------------------------------------------
    def test_night_shift_is_one_line(self):
        self._adms('night', 'NSS-A', NIGHT, 18)
        self._adms('night', 'NSS-A', MORNING, 4)
        self._adms('day', 'NSS-A', MORNING, 7)
        self._adms('day', 'NSS-A', MORNING, 16)
        night, day = self.emp['night'].id, self.emp['day'].id
        self.Sheet._construction_apply_device_punches({(night, NIGHT), (night, MORNING), (day, MORNING)})
        line = self._line('night', NIGHT)
        self.assertEqual(line.first_punch, utc(NIGHT, 18))
        self.assertEqual(line.last_punch, utc(MORNING, 4))
        self.assertEqual((line.total_time, line.total_ot), (8.0, 1.0))
        self.assertEqual(line.day_status, 'present')
        self.assertEqual((line.late_minutes, line.early_leave_minutes), (0, 0))
        self.assertFalse(self._line('night', MORNING).first_punch,
                         "the morning's punch is the night's, not a day of its own")
        self.assertIn('02/03 04:00', line.punch_trail)
        day_line = self._line('day', MORNING)
        self.assertEqual((day_line.first_punch, day_line.last_punch),
                         (utc(MORNING, 7), utc(MORNING, 16)), "a day worker is not moved")
        self.assertFalse(day_line.site_split, "one site: no split")

    def test_night_site_machine(self):
        """Somebody on a day schedule punching on a machine of a night site."""
        self._adms('day', 'NSS-N', NIGHT, 19)
        self._adms('day', 'NSS-N', MORNING, 3)
        self.Sheet._construction_apply_device_punches({(self.emp['day'].id, MORNING)})
        line = self._line('day', NIGHT)
        self.assertEqual((line.first_punch, line.last_punch), (utc(NIGHT, 19), utc(MORNING, 3)))

    def test_night_late_and_early(self):
        line = self._set('night', NIGHT, utc(NIGHT, 18, 40), utc(MORNING, 3, 30))
        self.assertEqual(line.late_minutes, 40)
        self.assertEqual(line.early_leave_minutes, 30)

    def test_night_written_on_its_own_day(self):
        """The Construction night schedules: each night written on the day it starts,
        Saturday to Thursday, the Friday off without rows; Thursday's night
        still ends on the Friday morning."""
        rows = []
        for day in ('5', '6', '0', '1', '2', '3'):
            rows += [(0, 0, {'name': 'Break', 'dayofweek': day, 'hour_from': 0.0,
                             'hour_to': 1.0, 'day_period': 'lunch'}),
                     (0, 0, {'name': 'Night End', 'dayofweek': day, 'hour_from': 1.0,
                             'hour_to': 5.0, 'day_period': 'morning'}),
                     (0, 0, {'name': 'Night Start', 'dayofweek': day, 'hour_from': 20.0,
                             'hour_to': 24.0, 'day_period': 'afternoon'})]
        calendar = self.env['resource.calendar'].create({
            'name': "NSS Night 20-05", 'tz': 'Etc/GMT-4', 'construction_night_shift': True,
            'attendance_ids': [(5, 0, 0)] + rows})
        Line = self.env['construction.attendance.line']
        self.assertEqual(Line._construction_schedule_hours(calendar, NIGHT), (20.0, 29.0))
        self.assertEqual(Line._construction_schedule_hours(calendar, HOLIDAY), (20.0, 29.0),
                         "Thursday's night ends on the Friday morning")
        self.assertIsNone(Line._construction_schedule_hours(calendar, FRIDAY))
        self.emp['st1'].resource_calendar_id = calendar
        line = self._set('st1', HOLIDAY, utc(HOLIDAY, 20, 30), utc(FRIDAY, 4))
        self.assertEqual((line.late_minutes, line.early_leave_minutes), (30, 60))
        self.assertEqual(line.total_time + line.total_ot, 6.5)

    def test_sync_crons_run_as_odoobot(self):
        """What the syncs change or post shows OdooBot, not a person."""
        root = self.env.ref('base.user_root')
        for xmlid in ('ir_cron_fetch_bioclock_data', 'ir_cron_construction_fast_sync',
                      'ir_cron_construction_daily_follow_up', 'ir_cron_construction_nightly_sweep'):
            self.assertEqual(self.env.ref('construction_attendance.%s' % xmlid).user_id, root, xmlid)

    def test_sync_changes_show_odoobot(self):
        """A sync run in somebody's request (a staging branch starts its
        scheduled actions through one) writes as OdooBot: the project its
        punch brings to a line is tracked by OdooBot, not by that person."""
        admin = self.env.ref('base.user_admin')
        line = self._line('site', SITES)
        self.env.cr.precommit.run()
        punches = [trx('NSS0003', '2038-03-03 07:00:00', 8101, 'NSS-B')]
        Sheet = self.Sheet.with_user(admin)
        with patch(REQUESTS_POST, return_value=self._response(punches)):
            self.assertTrue(Sheet._construction_fast_sync())
        Sheet.env.flush_all()       # what that request flushes at its end
        self.env.cr.precommit.run()
        self.assertEqual(line.project_id, self.site_b)
        tracked = line.message_ids.filtered('tracking_value_ids')
        self.assertTrue(tracked)
        self.assertEqual(tracked.author_id, self.env.ref('base.partner_root'))
        self.assertEqual(self.env.ref('construction_attendance.ir_cron_fetch_bioclock_data').code,
                         'model._construction_scheduled_sync()')

    def test_full_sync_reads_the_next_morning(self):
        punches = [trx('NSS0001', '2038-03-01 18:00:00', 7001, 'NSS-A'),
                   trx('NSS0001', '2038-03-02 04:00:00', 7002, 'NSS-A'),
                   trx('NSS0002', '2038-03-02 07:00:00', 7003, 'NSS-A'),
                   trx('NSS0002', '2038-03-02 16:00:00', 7004, 'NSS-A')]
        with patch(REQUESTS_POST, return_value=self._response(punches)) as post:
            self.assertTrue(self.Sheet.fetch_bioclock_data(start_date=NIGHT, end_date=MORNING))
        self.assertEqual(post.call_args.kwargs['json']['EndDate'], '2038-03-03 11:59:59')
        self.env.invalidate_all()
        line = self._line('night', NIGHT)
        self.assertEqual((line.first_punch, line.last_punch), (utc(NIGHT, 18), utc(MORNING, 4)))
        self.assertFalse(self._line('night', MORNING).first_punch)
        day_line = self._line('day', MORNING)
        self.assertEqual((day_line.first_punch, day_line.last_punch),
                         (utc(MORNING, 7), utc(MORNING, 16)))

    # ------------------------------------------------------------------
    # Several sites
    # ------------------------------------------------------------------
    def test_several_sites_split_the_day(self):
        self._adms('site', 'NSS-A', SITES, 6)
        self._adms('site', 'NSS-A', SITES, 10)
        self._adms('site', 'NSS-B', SITES, 11)
        self._adms('site', 'NSS-B', SITES, 16)
        self.Sheet._construction_apply_device_punches({(self.emp['site'].id, SITES)})
        line = self._line('site', SITES)
        self.assertTrue(line.multi_site)
        self.assertEqual(_site_segments(line.site_split),
                         [(self.site_a.id, 0.5), (self.site_b.id, 0.5)])
        self.assertEqual(line.project_id, self.site_a, "the line keeps the first site")
        self.assertEqual(line.site_split_display, "NSS Site A 50% · NSS Site B 50%")

        self.env['hr.attendance'].sudo().create({
            'employee_id': self.emp['site'].id,
            'check_in': utc(SITES, 6), 'check_out': utc(SITES, 16)})
        self.env.flush_all()
        self.Sheet.construction_generate_timesheets(SITES, SITES)
        Analytic = self.env['account.analytic.line'].sudo()
        domain = [('employee_id', '=', self.emp['site'].id), ('date', '=', SITES),
                  ('name', '=like', '[BIO]%')]
        split = Analytic.search(domain)
        self.assertEqual(split.project_id, self.site_a | self.site_b)
        total = sum(split.mapped('unit_amount'))
        self.assertGreater(total, 0)

        # A project set by hand keeps the whole day.
        line.write({'project_id': self.site_b.id})
        self.assertTrue(line.project_override)
        self.Sheet.construction_generate_timesheets(SITES, SITES)
        whole = Analytic.search(domain)
        self.assertEqual(whole.project_id, self.site_b)
        self.assertAlmostEqual(sum(whole.mapped('unit_amount')), total)

    def test_short_visit_is_no_site(self):
        sites = {'SA': 1, 'SB': 2, 'SC': 3}

        def at(hour, minute=0):
            return datetime.combine(SITES, time(hour, minute))

        tap = [(at(6), 'SA'), (at(6, 1), 'SB'), (at(6, 3), 'SA'), (at(16), 'SA')]
        self.assertFalse(self.Sheet._construction_site_split(tap, sites),
                         "a tap on another site's machine is no second site")
        day = [(at(6), 'SA'), (at(10), 'SB'), (at(10, 5), 'SC'), (at(10, 10), 'SB'),
               (at(16), 'SB')]
        self.assertEqual(_site_segments(self.Sheet._construction_site_split(day, sites)),
                         [(1, 0.4167), (2, 0.5833)],
                         "the short stays go to the site before them")

    # ------------------------------------------------------------------
    # Day status
    # ------------------------------------------------------------------
    def test_day_status(self):
        self.assertEqual(self._set('st1', SITES, utc(SITES, 7), utc(SITES, 16)).day_status,
                         'present')
        self.assertEqual(self._set('st2', SITES, utc(SITES, 7), utc(SITES, 13, 30)).day_status,
                         'short')
        self.assertEqual(self._set('st3', SITES, utc(SITES, 7), utc(SITES, 10)).day_status,
                         'half')
        self.assertEqual(self._set('st4', SITES, utc(SITES, 7), utc(SITES, 7, 5)).day_status,
                         'no_out')
        self.assertEqual(self._line('st5', SITES).day_status, 'absent')
        self.assertEqual(self._line('st5', FRIDAY).day_status, 'rest')

        self.env['resource.calendar.leaves'].create({
            'name': "NSS Holiday", 'company_id': self.company.id, 'calendar_id': False,
            'resource_id': False,
            'date_from': datetime.combine(HOLIDAY, time(0)) - timedelta(hours=4),
            'date_to': datetime.combine(HOLIDAY, time(19, 59, 59)),
        })
        line = self._line('st5', HOLIDAY)
        self.env.add_to_compute(line._fields['day_status'], line)
        self.assertEqual(line.day_status, 'holiday')

    # ------------------------------------------------------------------
    # Machine problem
    # ------------------------------------------------------------------
    def test_machine_problem_is_not_absent_until_hr_decides(self):
        line = self._line('st5', SITES)
        self.assertTrue(line.absent)
        PaySheet = self.env['construction.attendance.sheet']
        employee = self.emp['st5']

        line.machine_issue = 'offline'
        self.assertFalse(line.absent)
        self.assertEqual(line.day_status, 'machine')
        bio = PaySheet._biometric_map(employee, SITES, SITES)[employee.id]
        self.assertEqual(bio[SITES]['machine_issue'], 'offline')
        day_map = PaySheet._build_day_map({}, {}, bio, set(), 4)
        self.assertEqual(day_map[SITES]['ratio'], 1.0, "payroll pays the day meanwhile")

        line.machine_issue = False
        self.assertTrue(line.absent, "cleared by HR: the day is absent again")
        self.assertEqual(line.day_status, 'absent')
        bio = PaySheet._biometric_map(employee, SITES, SITES)[employee.id]
        self.assertNotIn(SITES, PaySheet._build_day_map({}, {}, bio, set(), 4))

    def test_machine_offline_marks_its_crew(self):
        before_a = self._set('off1', BEFORE, utc(BEFORE, 7), utc(BEFORE, 16))
        before_a.punch_machine_id = 'NSS-A'
        before_b = self._set('off2', BEFORE, utc(BEFORE, 7), utc(BEFORE, 16))
        before_b.punch_machine_id = 'NSS-B'
        self.assertEqual((before_a.project_id, before_b.project_id), (self.site_a, self.site_b))
        self.assertFalse(self.Sheet._construction_mark_machine_offline(OFFLINE),
                         "no punch on any machine: BioCloud or the sync, not a machine")

        self._adms('clk2', 'NSS-B', OFFLINE, 7)
        marked = self.Sheet._construction_mark_machine_offline(OFFLINE)
        off1, off2 = self._line('off1', OFFLINE), self._line('off2', OFFLINE)
        self.assertIn(off1, marked)
        self.assertNotIn(off2, marked, "site B punched: its absent crew is absent")
        self.assertEqual(off1.machine_issue, 'offline')
        self.assertFalse(off1.absent)
        self.assertTrue(off2.absent)

    def test_machine_offline_skips_a_holiday(self):
        line = self._set('off1', BEFORE, utc(BEFORE, 7), utc(BEFORE, 16))
        line.punch_machine_id = 'NSS-A'
        self._adms('clk2', 'NSS-B', OFFLINE, 7)
        self.env['resource.calendar.leaves'].create({
            'name': "NSS Holiday", 'company_id': self.company.id, 'calendar_id': False,
            'resource_id': False,
            'date_from': datetime.combine(OFFLINE, time(0)) - timedelta(hours=4),
            'date_to': datetime.combine(OFFLINE, time(19, 59, 59)),
        })
        self.assertFalse(self.Sheet._construction_mark_machine_offline(OFFLINE),
                         "a site closed for a public holiday is no machine problem")
        self.assertFalse(self._line('off1', OFFLINE).machine_issue)

    def test_wrong_clock_marks_and_a_punch_clears(self):
        clk1, clk2 = self.emp['clk1'], self.emp['clk2']
        common = {'source': 'biocloud', 'serial': 'NSS-A'}
        self.Punch.create(dict(common, badge=clk2.barcode, punch_time=utc(CLOCK, 7),
                               local_date=CLOCK, employee_id=clk2.id, biocloud_id=9900))
        wrong = self.Punch.create([
            dict(common, badge=clk1.barcode, punch_time=datetime(1970, 1, 1, 3, minute),
                 local_date=False, employee_id=clk1.id, biocloud_id=9901 + minute,
                 clock_error=True)
            for minute in range(2)])
        self.Punch.create(dict(common, badge=clk2.barcode, punch_time=utc(CLOCK, 9),
                               local_date=CLOCK, employee_id=clk2.id, biocloud_id=9903))
        marked = self.Sheet._construction_mark_clock_issue(wrong, CLOCK)
        line = self._line('clk1', CLOCK)
        self.assertEqual(marked, line)
        self.assertEqual(line.machine_issue, 'clock')
        self.assertFalse(line.absent)
        self.assertFalse(self._line('clk2', CLOCK).machine_issue)

        # Punches with no correct punch of their machine around them: their
        # days are unknown, so nothing is marked.
        old = self.Punch.create(dict(
            common, serial='NSS-B', badge=clk2.barcode, punch_time=datetime(2024, 5, 1, 3),
            local_date=False, employee_id=clk2.id, biocloud_id=9950, clock_error=True))
        self.assertFalse(self.Sheet._construction_mark_clock_issue(old, CLOCK))
        self.assertFalse(self._line('clk2', CLOCK).machine_issue)

        self._adms('clk1', 'NSS-A', CLOCK, 15)
        self.Sheet._construction_apply_device_punches({(clk1.id, CLOCK)})
        self.assertFalse(line.machine_issue, "a punch of the day settles it")
        self.assertEqual(line.first_punch, utc(CLOCK, 15))

    # ------------------------------------------------------------------
    # Quick sync
    # ------------------------------------------------------------------
    def test_fast_sync_puts_new_punches_on_lines(self):
        punches = [trx('NSS0003', '2038-03-03 07:00:00', 8001, 'NSS-A')]
        with patch(REQUESTS_POST, return_value=self._response(punches)):
            self.assertTrue(self.Sheet._construction_fast_sync())
        stored = self.Punch.search([('serial', '=', 'NSS-A'), ('biocloud_id', '=', 8001)])
        self.assertEqual(stored.employee_id, self.emp['site'])
        self.assertEqual(self._line('site', SITES).first_punch, utc(SITES, 7))
        with patch(REQUESTS_POST, return_value=self._response(punches)):
            self.assertTrue(self.Sheet._construction_fast_sync())
        self.assertEqual(len(self.Punch.search([('biocloud_id', '=', 8001)])), 1,
                         "read again, stored once")

    def test_fast_sync_waits_for_the_punch_log(self):
        self.env['ir.config_parameter'].sudo().set_param('construction_attendance.punch_log_since', False)
        with patch(REQUESTS_POST) as post:
            self.assertFalse(self.Sheet._construction_fast_sync())
        post.assert_not_called()
