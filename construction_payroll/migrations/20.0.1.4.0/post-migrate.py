# -*- coding: utf-8 -*-
"""Odoo 19's Employee Type was a choice on the contract version
(hr_version.employee_type); Odoo 20 keeps a type record in its place
(employee_type_id) and drops the old column only at the end of the update. So
while the column is still there, the classification of Odoo 19 is kept:

- Employee -> office / engineer staff on 19, so they stay office staff: a
  version that has neither of the office types (Odoo's Employee or Business
  Leader) gets Odoo's Employee type. Turning them into labour would move them
  to the labour sheet and overtime, and show their salary to the labour
  payroll groups;
- Worker   -> a version with no type yet gets the Worker type this module adds.

Every other old choice (student, trainee, contractor, freelancer), and every
type already set on a Worker, is left as Odoo gave it: anything but the office
types is labour, as it was. Both counts go to the log.

Written in SQL because the old column is not a field any more, and without a
message in the chatter. A fresh install, a database whose old column is gone
and a second run do nothing.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version or not column_exists(cr, 'hr_version', 'employee_type') \
            or not column_exists(cr, 'hr_version', 'employee_type_id'):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})

    office_type = env.ref('hr.contract_type_employee', raise_if_not_found=False)
    if office_type:
        office_ids = env['hr.employee']._construction_office_types().ids
        cr.execute("""
            UPDATE hr_version
               SET employee_type_id = %s
             WHERE employee_type = 'employee'
               AND (employee_type_id IS NULL OR NOT employee_type_id = ANY(%s))
        """, (office_type.id, office_ids))
        _logger.info("construction_payroll: %s version(s) that were Employee (office "
                     "staff) on Odoo 19 get Odoo's Employee type.", cr.rowcount)
    else:
        _logger.warning("construction_payroll: Odoo's Employee type is missing; the "
                        "versions that were Employee on Odoo 19 keep their type.")

    worker_type = env.ref('construction_payroll.employee_type_worker', raise_if_not_found=False)
    if worker_type:
        cr.execute("""
            UPDATE hr_version
               SET employee_type_id = %s
             WHERE employee_type = 'worker'
               AND employee_type_id IS NULL
        """, (worker_type.id,))
        _logger.info("construction_payroll: %s version(s) that were Worker on Odoo 19 "
                     "get the Worker type.", cr.rowcount)
    env['hr.version'].invalidate_model(['employee_type_id'])
