# -*- coding: utf-8 -*-
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    def _construction_device_queue(self, changes):
        """Queue the user list changes for the machines that push to Odoo.
        ``changes`` = [(employee, old_state, new_state)], a state being
        (active, badge, name). A failure here is logged, never raised: saving
        the employee comes first."""
        try:
            Command = self.env['construction.attendance.device.command']
            items = []
            for employee, old, new in changes:
                old_on = bool(old[0] and old[1])
                new_on = bool(new[0] and new[1])
                if old_on and (not new_on or old[1] != new[1]):
                    items.append(('delete_user', employee, old[1]))
                if new_on and (not old_on or old[1] != new[1] or old[2] != new[2]):
                    items.append(('add_user', employee, new[1]))
            if not items:
                return
            machines = Command._construction_push_machines()
            if machines:
                with self.env.cr.savepoint():
                    Command._construction_queue(machines, items)
        except Exception:
            _logger.exception("Machine user list: commands not queued.")

    @api.model_create_multi
    def create(self, vals_list):
        employees = super().create(vals_list)
        blank = (False, False, False)
        self._construction_device_queue([
            (emp, blank, (emp.active, emp.barcode, emp.name))
            for emp in employees if emp.active and emp.barcode])
        return employees

    def write(self, vals):
        if not {'active', 'barcode', 'name'} & set(vals):
            return super().write(vals)
        before = {emp.id: (emp.active, emp.barcode, emp.name) for emp in self}
        result = super().write(vals)
        self._construction_device_queue([
            (emp, before[emp.id], (emp.active, emp.barcode, emp.name))
            for emp in self if emp.id in before])
        return result
