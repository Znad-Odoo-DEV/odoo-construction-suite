# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged

CLOCK = 'odoo.addons.construction_attendance.controllers.adms._utcnow'
NOW = datetime(2037, 10, 5, 12, 0)
SERIAL = 'ADMS-CMD-1'
OTHER = 'ADMS-CMD-2'


@tagged('post_install', '-at_install', 'construction_attendance_push_commands')
class TestADMSCommands(HttpCase):
    """The user list of a machine that sends to Odoo (ADMS) follows the employees."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The site timezone is a setting; these tests work in UTC+4.
        cls.env['ir.config_parameter'].sudo().set_param(
            'construction_attendance.site_tz', 'Etc/GMT-4')
        Machine = cls.env['construction.attendance.machine']
        cls.machine = Machine.create({'machine_id': SERIAL, 'push_enabled': True})
        cls.other = Machine.create({'machine_id': OTHER, 'push_enabled': True})
        cls.off_machine = Machine.create({'machine_id': 'ADMS-CMD-OFF', 'push_enabled': False})

    def setUp(self):
        super().setUp()
        self.now = NOW
        patcher = patch(CLOCK, side_effect=lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    # ------------------------------------------------------------------
    def _commands(self, machine=None, **domain):
        self.env.flush_all()
        self.env.invalidate_all()
        dom = [('machine_id', '=', (machine or self.machine).id)]
        dom += [(k, '=', v) for k, v in domain.items()]
        return self.env['construction.attendance.device.command'].sudo().search(dom)

    def _get(self, serial=SERIAL):
        return self.url_open('/iclock/getrequest?SN=%s' % serial)

    def _answer(self, body, serial=SERIAL):
        return self.url_open('/iclock/devicecmd?SN=%s' % serial, data=body.encode(), method='POST')

    def _employee(self, name="Cmd Worker", barcode='CMD370001'):
        return self.env['hr.employee'].create({'name': name, 'barcode': barcode})

    # ------------------------------------------------------------------
    def test_create_queues_add_user_on_every_push_machine(self):
        emp = self._employee()
        for machine in (self.machine, self.other):
            cmd = self._commands(machine)
            self.assertEqual(cmd.mapped('kind'), ['add_user'])
            self.assertEqual(cmd.employee_id, emp)
            self.assertEqual(cmd.state, 'queued')
            self.assertEqual(
                cmd.command,
                "DATA UPDATE USERINFO PIN=CMD370001\tName=Cmd Worker\tPri=0\tPasswd=\tCard=\tGrp=1"
                "\tTZ=0000000100000000\tVerify=0")
        self.assertFalse(self._commands(self.off_machine))

    def test_employee_without_barcode_queues_nothing(self):
        self.env['hr.employee'].create({'name': "No Badge"})
        self.assertFalse(self._commands())

    def test_name_is_ascii_and_short(self):
        self._employee(name="Zaid\tAl\nMansour \u0645\u0646\u0635\u0648\u0631 " + "x" * 40)
        text = self._commands().command
        name = text.split('\t')[1]
        self.assertTrue(name.startswith('Name=Zaid Al Mansour'))
        self.assertLessEqual(len(name) - len('Name='), 24)
        self.assertTrue(text.isascii())

    def test_archive_queues_delete_and_unarchive_adds_again(self):
        emp = self._employee()
        emp.active = False
        self.assertEqual(self._commands().mapped('kind'), ['add_user', 'delete_user'])
        self.assertEqual(self._commands(kind='delete_user').command,
                         "DATA DELETE USERINFO PIN=CMD370001")
        emp.active = True
        self.assertEqual(self._commands().mapped('kind'), ['add_user', 'delete_user', 'add_user'])

    def test_badge_change_deletes_old_and_adds_new(self):
        emp = self._employee()
        self._get()                                      # takes the first add
        emp.barcode = 'CMD370002'
        queued = self._commands(state='queued')
        self.assertEqual(queued.mapped('kind'), ['delete_user', 'add_user'])
        self.assertIn('PIN=CMD370001', queued[0].command)
        self.assertIn('PIN=CMD370002', queued[1].command)
        emp.barcode = False
        self.assertEqual(self._commands(state='queued').mapped('kind')[-1], 'delete_user')

    def test_name_change_updates_and_identical_command_is_not_doubled(self):
        emp = self._employee()
        emp.name = "Renamed Worker"
        emp.name = "Renamed Worker"
        self.assertEqual(len(self._commands(kind='add_user')), 2)
        # an unrelated write queues nothing
        emp.work_phone = '123'
        self.assertEqual(len(self._commands()), 2)

    def test_nothing_queued_when_no_machine_pushes(self):
        self.machine.push_enabled = False
        self.other.push_enabled = False
        emp = self._employee()
        emp.active = False
        self.assertFalse(self._commands(self.machine))
        self.assertFalse(self._commands(self.other))

    def test_queueing_failure_never_blocks_the_employee(self):
        with patch('odoo.addons.construction_attendance.models.construction_attendance_device_command.'
                   'ConstructionAttendanceDeviceCommand._construction_queue', side_effect=ValueError('boom')):
            emp = self._employee()
        self.assertTrue(emp.id)

    def test_getrequest_returns_commands_and_marks_them_sent(self):
        self._employee()
        self._employee(name="Second", barcode='CMD370009')
        response = self._get()
        self.assertEqual(response.status_code, 200)
        cmds = self._commands()
        lines = response.text.split('\n')
        self.assertEqual(lines, ['C:%s:%s' % (c.id, c.command) for c in cmds])
        self.assertEqual(cmds.mapped('state'), ['sent', 'sent'])
        self.assertEqual(cmds.mapped('tries'), [1, 1])
        self.assertTrue(all(cmds.mapped('sent_at')))
        # sent a moment ago: not handed out again
        self.assertEqual(self._get().text, 'OK')

    def test_getrequest_without_work_says_ok_and_limit_is_20(self):
        self.assertEqual(self._get().text, 'OK')
        for i in range(22):
            self._employee(name="W%s" % i, barcode='CMDB%03d' % i)
        self.assertEqual(len(self._get().text.split('\n')), 20)
        self.assertEqual(len(self._get().text.split('\n')), 2)

    def test_machine_without_push_gets_no_command(self):
        self._employee()
        self.machine.push_enabled = False
        response = self._get()
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.text, 'Unknown device')
        self.assertEqual(self._get('ADMS-CMD-OFF').status_code, 403)
        self.assertEqual(self._answer('ID=1&Return=0&CMD=DATA').status_code, 403)

    def test_devicecmd_marks_done_and_failed(self):
        self._employee()
        self._employee(name="Second", barcode='CMD370009')
        self._get()
        first, second = self._commands()
        response = self._answer(
            'ID=%s&Return=0&CMD=DATA\nID=%s&Return=-1002&CMD=DATA\n' % (first.id, second.id))
        self.assertEqual((response.status_code, response.text), (200, 'OK'))
        first, second = self._commands()
        self.assertEqual((first.state, first.return_code), ('done', 0))
        self.assertEqual((second.state, second.return_code), ('failed', -1002))
        self.assertTrue(first.done_at and second.done_at)

    def test_devicecmd_ignores_other_machines_and_garbage(self):
        self._employee()
        mine = self._commands(self.machine)
        theirs = self._commands(self.other)
        self._get()
        self._get(OTHER)
        self._answer('ID=%s&Return=0&CMD=DATA\nnonsense\nID=x&Return=y\n' % theirs.id)
        self.assertEqual(self._commands(self.other).state, 'sent')
        self.assertEqual(self._commands(self.machine).state, 'sent')
        self.assertEqual(mine.machine_id, self.machine)

    def test_retry_after_30_minutes_then_failed_after_3_tries(self):
        self._employee()
        self._get()
        self.now = NOW + timedelta(minutes=29)
        self.assertEqual(self._get().text, 'OK')
        for tries in (2, 3):
            self.now += timedelta(minutes=31)
            response = self._get()
            cmd = self._commands()
            self.assertTrue(response.text.startswith('C:%s:' % cmd.id))
            self.assertEqual((cmd.state, cmd.tries), ('sent', tries))
        self.now += timedelta(minutes=31)
        self.assertEqual(self._get().text, 'OK')
        self.assertEqual(self._commands().state, 'failed')

    def test_send_employees_button(self):
        emp = self._employee()
        self.env['hr.employee'].create({'name': "No Badge"})
        self._get()
        self._answer('ID=%s&Return=0&CMD=DATA' % self._commands().id)
        self.machine.action_send_employees()
        queued = self._commands(state='queued')
        # Every active employee with a badge: the database holds real ones too.
        everyone = self.env['hr.employee'].sudo().search([('barcode', '!=', False)])
        self.assertIn(emp, queued.employee_id)
        self.assertEqual(queued.employee_id, everyone)
        self.assertEqual(set(queued.mapped('kind')), {'add_user'})
        # pressing again does not double what already waits
        self.machine.action_send_employees()
        self.assertEqual(len(self._commands(state='queued')), len(queued))
        self.assertFalse(self._commands(self.off_machine))
        plain = self.env['res.users'].create({
            'name': "Plain", 'login': 'plain_cmd_user',
            'group_ids': [(6, 0, [self.env.ref('base.group_user').id])]
        } if 'group_ids' in self.env['res.users']._fields else {
            'name': "Plain", 'login': 'plain_cmd_user',
            'groups_id': [(6, 0, [self.env.ref('base.group_user').id])]})
        with self.assertRaises(AccessError):
            self.machine.with_user(plain).action_send_employees()
