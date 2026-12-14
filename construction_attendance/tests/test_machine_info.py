# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

import pytz

from odoo import fields
from odoo.tests import HttpCase, tagged

SERVER_TZ = pytz.timezone('Etc/GMT-4')

SERIAL = 'INFO-TEST-1'
OFF_SERIAL = 'INFO-TEST-OFF'
# A complete INFO of a ZKTeco machine: firmware, users, fingerprints, records,
# IP, fingerprint algorithm, face algorithm, faces required, faces, flags.
INFO = 'Ver 8.0.4.5-20210713,112,160,5230,192.168.1.50,10,7,70,35,1111111111'


@tagged('post_install', '-at_install', 'construction_attendance_machine_info')
class TestMachineInfo(HttpCase):
    """Machine information: what the machine reports, what the punch log shows,
    and the status of the machine."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.Machine = cls.env['construction.attendance.machine']
        cls.Punch = cls.env['construction.attendance.punch'].sudo()
        cls.employee = cls.env['hr.employee'].create(
            {'name': "Info Worker", 'barcode': 'INF370001'})
        cls.machine = cls.Machine.create({'machine_id': SERIAL, 'push_enabled': True})
        cls.off_machine = cls.Machine.create({'machine_id': OFF_SERIAL, 'push_enabled': False})

    # ------------------------------------------------------------------
    def _poll(self, serial=SERIAL, info=None):
        url = '/iclock/getrequest?SN=%s' % serial
        if info is not None:
            url += '&INFO=%s' % info
        return self.url_open(url)

    def _fresh(self, machine):
        self.env.flush_all()
        self.env.invalidate_all()
        return machine

    def _today(self):
        return pytz.utc.localize(fields.Datetime.now()).astimezone(SERVER_TZ).date()

    def _punch(self, serial, when, badge='INF370001', verify='Finger', employee=True,
               clock_error=False, alias=False, day=None):
        when = when or fields.Datetime.now()
        local = day or pytz.utc.localize(when).astimezone(SERVER_TZ).date()
        return self.Punch.create({
            'serial': serial, 'badge': badge, 'punch_time': when, 'local_date': local,
            'verify': verify, 'employee_id': self.employee.id if employee else False,
            'clock_error': clock_error, 'device_alias': alias,
        })

    def _new_machine(self, serial, **vals):
        return self.Machine.create(dict(vals, machine_id=serial))

    # ------------------------------------------------------------------
    # What the machine reports (INFO)
    # ------------------------------------------------------------------
    def test_info_is_read_from_the_poll(self):
        self.assertEqual(self._poll(info=INFO).status_code, 200)
        machine = self._fresh(self.machine)
        self.assertEqual(machine.push_firmware, 'Ver 8.0.4.5-20210713')
        self.assertEqual(machine.push_user_count, 112)
        self.assertEqual(machine.push_fp_count, 160)
        self.assertEqual(machine.push_face_count, 35)
        self.assertEqual(machine.push_device_ip, '192.168.1.50')

    def test_second_identical_poll_writes_nothing(self):
        self._poll(info=INFO)
        first = self._fresh(self.machine).write_date
        self._poll(info=INFO)
        self.assertEqual(self._fresh(self.machine).write_date, first)

    def test_changed_value_is_written(self):
        self._poll(info=INFO)
        self._poll(info=INFO.replace(',112,', ',113,'))
        self.assertEqual(self._fresh(self.machine).push_user_count, 113)

    def test_malformed_info_is_ignored(self):
        self._poll(info=INFO)
        for bad in ('', ',,,', 'x,abc,-5,,,,,,zz', 'a' * 3000):
            response = self._poll(info=bad)
            self.assertEqual(response.status_code, 200)
        machine = self._fresh(self.machine)
        self.assertEqual(machine.push_user_count, 112)
        self.assertEqual(machine.push_fp_count, 160)
        self.assertEqual(machine.push_face_count, 35)
        # A short INFO only fills what it carries.
        self.assertEqual(self.Machine._construction_parse_info('FW1,7'),
                         {'push_firmware': 'FW1', 'push_user_count': 7})
        self.assertEqual(self.Machine._construction_parse_info(None), {})

    def test_machine_not_allowed_gets_no_info(self):
        response = self._poll(serial=OFF_SERIAL, info=INFO)
        self.assertEqual(response.status_code, 403)
        machine = self._fresh(self.off_machine)
        self.assertFalse(machine.push_firmware)
        self.assertFalse(machine.push_user_count)
        self.assertFalse(machine.push_device_ip)

    # ------------------------------------------------------------------
    # Manual fields
    # ------------------------------------------------------------------
    def test_manual_fields_save(self):
        user = self.env.ref('base.user_admin')
        machine = self._new_machine(
            'INFO-TEST-MANUAL', model_name="SpeedFace-V5L", install_date=date(2037, 1, 2),
            responsible_id=user.id, warranty_end=date(2038, 1, 2))
        machine = self._fresh(machine)
        self.assertEqual(machine.model_name, "SpeedFace-V5L")
        self.assertEqual(machine.install_date, date(2037, 1, 2))
        self.assertEqual(machine.responsible_id, user)
        self.assertEqual(machine.warranty_end, date(2038, 1, 2))
        self.assertFalse(machine.copy({'machine_id': 'INFO-TEST-COPY'}).model_name,
                         "the machine information is not copied")

    # ------------------------------------------------------------------
    # Figures from the punch log
    # ------------------------------------------------------------------
    def test_activity_figures(self):
        now = fields.Datetime.now()
        serial = 'INFO-TEST-FIG'
        machine = self._new_machine(serial, last_punch=now)
        other = self._new_machine('INFO-TEST-FIG2', last_punch=now)
        self._punch(serial, now, badge='INF370001', verify='Finger', alias='SITE_A_2')
        self._punch(serial, now - timedelta(seconds=30), badge='INF370001', verify='Finger')
        self._punch(serial, now - timedelta(seconds=40), badge='INF370002', verify='Face',
                    employee=False)
        # Four days ago: inside the week, not today.
        old = now - timedelta(days=4)
        self._punch(serial, old, badge='INF370003', verify='Card', employee=False)
        # Ten days ago: outside the week, inside the 30 days.
        self._punch(serial, now - timedelta(days=10), badge='INF370004', verify='Password')
        # A wrong clock punch counts only as a wrong clock.
        self._punch(serial, datetime(1970, 1, 1), badge='INF370005', clock_error=True,
                    day=date(1970, 1, 1))
        # Another machine's punch is not counted here.
        self._punch('INFO-TEST-FIG2', now, badge='INF370009', verify='Palm')
        machines = self._fresh(machine | other)
        machine, other = machines
        self.assertEqual(machine.bio_alias, 'SITE_A_2')
        self.assertEqual(machine.today_punches, 3)
        self.assertEqual(machine.today_people, 2)
        self.assertEqual(machine.week_people, 3)
        self.assertEqual(machine.unknown_badges_7d, 2)
        self.assertEqual(machine.clock_errors_30d, 1)
        self.assertEqual(set(machine.verify_methods.split(', ')),
                         {'Finger', 'Face', 'Card', 'Password'})
        self.assertEqual(other.today_punches, 1)
        self.assertEqual(other.verify_methods, 'Palm')
        self.assertFalse(other.bio_alias)

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------
    def test_health_states(self):
        now = fields.Datetime.now()
        ok = self._new_machine('INFO-TEST-H1', last_punch=now - timedelta(hours=1))
        self.assertEqual(self._fresh(ok).health, 'ok')

        unused = self._new_machine('INFO-TEST-H2')
        self.assertEqual(self._fresh(unused).health, 'unused')
        old = self._new_machine('INFO-TEST-H3', last_punch=now - timedelta(days=400))
        self.assertEqual(self._fresh(old).health, 'unused')

        no_out = self._new_machine('INFO-TEST-H4', last_punch=now,
                                   evening_alert_date=self._today())
        self.assertEqual(self._fresh(no_out).health, 'no_out')
        yesterday = self._new_machine('INFO-TEST-H5', last_punch=now,
                                      evening_alert_date=self._today() - timedelta(days=1))
        self.assertEqual(self._fresh(yesterday).health, 'ok')

        silent = self._new_machine('INFO-TEST-H6', last_punch=now - timedelta(days=1))
        silent.silent = True
        self.assertEqual(self._fresh(silent).health, 'silent')

        clock = self._new_machine('INFO-TEST-H7', last_punch=now)
        clock.silent = True
        self._punch('INFO-TEST-H7', datetime(1970, 1, 1), badge='INF370005',
                    clock_error=True, day=date(1970, 1, 1))
        # The wrong clock comes first, whatever else is on.
        self.assertEqual(self._fresh(clock).health, 'clock')

    def test_open_punches_action(self):
        action = self.machine.action_open_punches()
        self.assertEqual(action['res_model'], 'construction.attendance.punch')
        self.assertEqual(action['domain'], [('serial', '=', SERIAL)])
