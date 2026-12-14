# -*- coding: utf-8 -*-
import unicodedata

from odoo import api, fields, models

NAME_MAX = 24


def _ascii_name(name, fallback=''):
    """A name the machine can show: ASCII only, no tab or newline (they split
    the command), at most 24 characters. Arabic and other scripts cannot be
    shown by every model, so they are transliterated when possible, else dropped."""
    text = unicodedata.normalize('NFKD', name or '')
    text = text.encode('ascii', 'ignore').decode('ascii')
    text = ' '.join(text.split())
    return text[:NAME_MAX].strip() or fallback


class ConstructionAttendanceDeviceCommand(models.Model):
    """A command Odoo keeps for a machine that pushes to it (ADMS).

    The machine asks for work every 30 seconds (getrequest) and reports the
    result (devicecmd). Only the ADMS controller and the employee hooks write
    it, as superuser; nobody edits it by hand.
    """
    _name = "construction.attendance.device.command"
    _description = "Construction Attendance Machine Command"
    _order = "id"

    machine_id = fields.Many2one(
        'construction.attendance.machine', string="Machine", required=True,
        ondelete='cascade', index=True, readonly=True)
    employee_id = fields.Many2one(
        'hr.employee', string="Employee", ondelete='set null', readonly=True)
    badge = fields.Char(string="Badge", readonly=True)
    kind = fields.Selection(
        [('add_user', "Add or Update User"), ('delete_user', "Delete User")],
        string="Command", required=True, readonly=True)
    command = fields.Char(
        string="Command Text", readonly=True,
        help="What is sent to the machine, after the command number.")
    state = fields.Selection(
        [('queued', "Queued"), ('sent', "Sent"), ('done', "Done"), ('failed', "Failed")],
        string="Status", default='queued', required=True, index=True, readonly=True)
    tries = fields.Integer(string="Tries", readonly=True)
    sent_at = fields.Datetime(string="Sent At", readonly=True)
    done_at = fields.Datetime(string="Answered At", readonly=True)
    return_code = fields.Integer(
        string="Return Code", readonly=True,
        help="The machine's answer: 0 or more is success, a negative number is an error.")

    # ------------------------------------------------------------
    # Command texts (ZKTeco, fields separated by tabs)
    # ------------------------------------------------------------
    @api.model
    def _command_text(self, kind, badge, name=''):
        badge = (badge or '').replace('\t', '').replace('\n', '').replace('\r', '')
        if kind == 'delete_user':
            return "DATA DELETE USERINFO PIN=%s" % badge
        return "DATA UPDATE USERINFO PIN=%s\tName=%s\tPri=0\tPasswd=\tCard=\tGrp=1" \
               "\tTZ=0000000100000000\tVerify=0" % (badge, _ascii_name(name, badge))

    @api.model
    def _construction_push_machines(self):
        return self.env['construction.attendance.machine'].sudo().search(
            [('push_enabled', '=', True), ('active', '=', True)])

    @api.model
    def _construction_queue(self, machines, items):
        """Queue ``items`` = [(kind, employee, badge)] on each of ``machines``,
        skipping a command identical to the last one waiting for that badge on
        that machine. Only the last one counts: add, delete, add again must
        all reach the machine, in that order.
        Returns the number of commands created."""
        if not machines or not items:
            return 0
        Command = self.sudo()
        last = {}
        for c in Command.search([('machine_id', 'in', machines.ids),
                                 ('state', '=', 'queued')], order='id'):
            last[(c.machine_id.id, c.badge)] = c.command
        vals_list = []
        for machine in machines:
            for kind, employee, badge in items:
                text = self._command_text(kind, badge, employee.name)
                key = (machine.id, badge)
                if last.get(key) == text:
                    continue
                last[key] = text
                vals_list.append({
                    'machine_id': machine.id, 'employee_id': employee.id,
                    'badge': badge, 'kind': kind, 'command': text})
        if vals_list:
            Command.create(vals_list)
        return len(vals_list)
