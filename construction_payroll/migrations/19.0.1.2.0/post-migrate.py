# -*- coding: utf-8 -*-
"""Office Staff now follows the Employee Type: it is recomputed for every
employee, and the number of employees whose sheet and overtime change is
logged (none is expected: the pre-migrate kept office staff Employee and the
others Worker)."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {'active_test': False})
    employees = env['hr.employee'].search([])
    field = employees._fields['construction_is_office_staff']
    before = {e.id: e.construction_is_office_staff for e in employees}
    env.add_to_compute(field, employees)
    employees.flush_recordset(['construction_is_office_staff'])
    changed = employees.filtered(
        lambda e: e.construction_is_office_staff != before[e.id])
    if changed:
        _logger.warning("construction_payroll: Office Staff changed for %s "
                        "employee(s), ids %s", len(changed), changed.ids)
