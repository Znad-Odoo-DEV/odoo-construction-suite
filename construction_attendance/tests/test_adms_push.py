# -*- coding: utf-8 -*-
from datetime import date, datetime, time
from unittest.mock import MagicMock, patch

import pytz

from odoo.tests import HttpCase, tagged

SERVER_TZ = pytz.timezone('Etc/GMT-4')

REQUESTS_POST = 'odoo.addons.construction_attendance.models.construction_attendance.requests.post'
CLOCK = 'odoo.addons.construction_attendance.controllers.adms._utcnow'
# A day of 2037, like the other tests: a database with real data has its own sheets
# and punches in 2026. The controller's clock is fixed inside that day, so the
# tests do not depend on today's date.
DAY = date(2037, 10, 5)
NOW = datetime(2037, 10, 5, 12, 0)      # 16:00 on site
SERIAL = 'ADMS-TEST-1'
BIO_SERIAL = 'BIO-TEST-1'


def utc(day, hour, minute=0):
    """Site wall time on ``day`` as a stored (naive UTC) datetime."""
    return SERVER_TZ.localize(datetime.combine(day, time(hour, minute))) \
        .astimezone(pytz.utc).replace(tzinfo=None)


def row(badge, stamp, status='0', verify='1'):
    return '\t'.join([badge, stamp, status, verify, '0', '0', '0']) + '\n'


@tagged('post_install', '-at_install', 'construction_attendance_push')
class TestADMSPush(HttpCase):
    """A machine that sends its punches straight to Odoo (ADMS)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        cls.ICP = cls.env['ir.config_parameter'].sudo()
        cls.ICP.set_param('construction_attendance.push_max_age_days', '31')
        cls.ICP.set_param('construction_attendance.api_url', 'https://bio.example.invalid/api')
        cls.ICP.set_param('construction_attendance.api_token', 'test-token')
        # The employee first: made after a machine that sends to Odoo, he would
        # queue a user command for it (test_adms_commands covers that).
        cls.employee = cls.env['hr.employee'].create(
            {'name': "ADMS Worker", 'barcode': 'ADM370001'})
        cls.machine = cls.env['construction.attendance.machine'].create(
            {'machine_id': SERIAL, 'push_enabled': True})
        cls.off_machine = cls.env['construction.attendance.machine'].create(
            {'machine_id': 'ADMS-TEST-OFF', 'push_enabled': False})
        cls.sheet = cls.env['construction.attendance'].search([('date', '=', DAY)]) \
            or cls.env['construction.attendance'].create(
                {'name': str(DAY), 'date': DAY, 'type': 'Regular Day'})

    def setUp(self):
        super().setUp()
        patcher = patch(CLOCK, return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    # ------------------------------------------------------------------
    def _post(self, body, serial=SERIAL, table='ATTLOG', stamp='100'):
        return self.url_open(
            '/iclock/cdata?SN=%s&table=%s&Stamp=%s' % (serial, table, stamp),
            data=body.encode(), method='POST')

    def _punches(self, serial=SERIAL):
        self.env.flush_all()
        self.env.invalidate_all()
        return self.env['construction.attendance.punch'].sudo().search([('serial', '=', serial)])

    def _line(self):
        self.env.flush_all()
        self.env.invalidate_all()
        return self.env['construction.attendance.line'].sudo().search([
            ('employee_id', '=', self.employee.id), ('external_id.date', '=', DAY)])

    def _sync(self, punches=()):
        response = MagicMock(status_code=200)
        response.json.return_value = {'message': list(punches)}
        with patch(REQUESTS_POST, return_value=response):
            self.env['construction.attendance'].sudo().search(
                [('date', '=', DAY)]).fetch_bioclock_data()
        self.env.invalidate_all()

    # ------------------------------------------------------------------
    def test_handshake(self):
        response = self.url_open('/iclock/cdata?SN=%s&options=all&pushver=2.4.1' % SERIAL)
        self.assertEqual(response.status_code, 200)
        lines = response.text.split('\n')
        self.assertEqual(lines[0], 'GET OPTION FROM: %s' % SERIAL)
        self.assertIn('ATTLOGStamp=None', lines)
        self.assertIn('OPERLOGStamp=9999', lines)
        self.assertIn('TransFlag=TransData AttLog', lines)
        self.assertIn('TimeZone=4', lines)
        self.assertIn('Realtime=1', lines)
        self.assertIn('Encrypt=None', lines)

    def test_attlog_creates_punches_and_line(self):
        body = row('ADM370001', '2037-10-05 07:55:10') + row('ADM370001', '2037-10-05 15:30:00', '1')
        response = self._post(body)
        self.assertEqual((response.status_code, response.text), (200, 'OK: 2'))
        self.assertEqual(len(self._punches()), 2)
        line = self._line()
        self.assertEqual(len(line), 1)
        self.assertEqual(line.first_punch, utc(DAY, 7, 55) .replace(second=10))
        self.assertEqual(line.last_punch, utc(DAY, 15, 30))
        self.assertEqual(line.punch_source, 'device')
        self.assertEqual(line.punch_machine_id, SERIAL)
        self.assertEqual(line.device_first_punch, line.first_punch)
        self.env.invalidate_all()
        machine = self.machine.sudo()
        self.assertEqual(machine.last_punch, utc(DAY, 15, 30))
        self.assertTrue(machine.push_last_seen)
        self.assertEqual(machine.push_attlog_stamp, '100')
        handshake = self.url_open('/iclock/cdata?SN=%s&options=all' % SERIAL)
        self.assertIn('ATTLOGStamp=100', handshake.text.split('\n'))

    def test_resending_changes_nothing(self):
        body = row('ADM370001', '2037-10-05 08:00:00') + row('ADM370001', '2037-10-05 16:00:00')
        self._post(body)
        line = self._line()
        written = line.write_date
        self.assertEqual(self._post(body).text, 'OK: 2')
        self.assertEqual(len(self._punches()), 2)
        self.assertEqual(self._line().write_date, written)

    def test_unknown_or_disabled_device_is_refused(self):
        body = row('ADM370001', '2037-10-05 08:00:00')
        for serial in ('NOT-A-MACHINE', 'ADMS-TEST-OFF', ''):
            response = self._post(body, serial=serial)
            self.assertEqual(response.status_code, 403, serial)
            self.assertEqual(response.text, 'Unknown device')
        self.assertFalse(self._punches('ADMS-TEST-OFF'))
        # The day's sheet may already hold an empty line for every employee
        # (absences): what matters is that no refused punch reached it.
        self.assertFalse(self._line().filtered('device_first_punch'))
        self.assertEqual(self.url_open('/iclock/getrequest?SN=NOT-A-MACHINE').status_code, 403)
        self.machine.sudo().active = False
        self.assertEqual(self._post(body).status_code, 403, "an archived machine is refused")
        self.assertFalse(self._punches())

    def test_future_old_and_malformed_lines_are_skipped(self):
        body = (row('ADM370001', '2037-10-05 20:00:00')        # 16:00 UTC, after now + 1 h
                + row('ADM370001', '2037-08-01 08:00:00')      # older than 31 days
                + 'garbage without tabs\n'
                + row('ADM370001', 'not-a-time')
                + row('ADM370001', '2037-10-05 08:30:00'))
        response = self._post(body)
        self.assertEqual((response.status_code, response.text), (200, 'OK: 5'))
        punches = self._punches()
        self.assertEqual(len(punches), 1)
        self.assertEqual(punches.punch_time, utc(DAY, 8, 30))

    def test_unknown_badge_is_stored_without_line(self):
        self.assertEqual(self._post(row('NOBODY999', '2037-10-05 09:00:00')).text, 'OK: 1')
        punch = self._punches()
        self.assertEqual(len(punch), 1)
        self.assertFalse(punch.employee_id)
        self.assertFalse(self.env['construction.attendance.line'].sudo().search(
            [('attendance_id', '=', 'NOBODY999')]))
        self.assertEqual(self.machine.sudo().last_punch, utc(DAY, 9), "the machine still shows alive")

    def test_other_tables_are_acknowledged_not_stored(self):
        response = self._post(row('ADM370001', '2037-10-05 08:00:00'), table='OPERLOG')
        self.assertEqual((response.status_code, response.text), (200, 'OK'))
        self.assertFalse(self._punches())

    def test_housekeeping_routes(self):
        base = '?SN=%s' % SERIAL
        self.assertEqual(self.url_open('/iclock/getrequest' + base).text, 'OK')
        self.assertEqual(self.url_open('/iclock/devicecmd' + base, data=b'ID=1&Return=0',
                                       method='POST').text, 'OK')
        self.assertEqual(self.url_open('/iclock/fdata' + base, data=b'x', method='POST').text, 'OK')

    def test_merge_adms_morning_with_biocloud_evening(self):
        evening = {'VerifyTime': '2037-10-05 17:30:00', 'BadgeNumber': 'ADM370001',
                   'DeviceSerialNumber': BIO_SERIAL}
        # ADMS first, then the BioCloud sync.
        self._post(row('ADM370001', '2037-10-05 07:50:00'))
        self._sync([evening])
        line = self._line()
        self.assertEqual(line.first_punch, utc(DAY, 7, 50))
        self.assertEqual(line.last_punch, utc(DAY, 17, 30))
        self.assertEqual(line.punch_machine_id, SERIAL)
        # Another run of the sync, with only the BioCloud punch, keeps the ADMS one.
        self._sync([evening])
        line = self._line()
        self.assertEqual(line.first_punch, utc(DAY, 7, 50))
        self.assertEqual(line.last_punch, utc(DAY, 17, 30))

    def test_merge_biocloud_first_then_adms(self):
        self._sync([{'VerifyTime': '2037-10-05 17:30:00', 'BadgeNumber': 'ADM370001',
                     'DeviceSerialNumber': BIO_SERIAL}])
        self.assertEqual(self._line().last_punch, utc(DAY, 17, 30))
        self._post(row('ADM370001', '2037-10-05 07:50:00'))
        line = self._line()
        self.assertEqual(len(line), 1)
        self.assertEqual(line.first_punch, utc(DAY, 7, 50))
        self.assertEqual(line.last_punch, utc(DAY, 17, 30))
        self.assertEqual(line.punch_source, 'device')
        self.assertEqual(line.punch_machine_id, SERIAL)

    def test_manual_override_keeps_first_and_last(self):
        self._post(row('ADM370001', '2037-10-05 08:00:00'))
        line = self._line()
        line.write({'first_punch': utc(DAY, 9), 'last_punch': utc(DAY, 18)})
        self.assertTrue(line.manual_override)
        self._post(row('ADM370001', '2037-10-05 15:00:00'), stamp='101')
        line = self._line()
        self.assertEqual(line.first_punch, utc(DAY, 9))
        self.assertEqual(line.last_punch, utc(DAY, 18))
        self.assertEqual(line.device_last_punch, utc(DAY, 15), "the machine's own record moves on")
