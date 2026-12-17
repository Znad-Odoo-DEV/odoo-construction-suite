# -*- coding: utf-8 -*-
"""Odoo 19's Employee Type was a choice on the contract version
(hr_version.employee_type); Odoo 20 keeps a type record in its place
(employee_type_id) and drops the old column only at the end of the update. So
while the column is still there, each version with no type yet gets the type
its old choice meant here:

- Employee -> Odoo's own Employee type: office / engineer staff;
- Worker   -> the Worker type this module adds: labour.

A version that already has a type keeps it, and the other old choices
(student, trainee, contractor, freelancer) are left to the type Odoo gave
them: anything but Odoo's Employee type is labour, as it was. The versions
that were Employee on 19 but carry another type now are counted in the log:
they are labour from now on, and HR may want to set them back to Employee.

Written in SQL because the old column is not a field any more, and without a
message in the chatter. A fresh install, a database whose old column is gone
and a second run do nothing.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.tools.sql import column_exists

_logger = logging.getLogger(__name__)

OLD_TO_NEW = (
    ('employee', 'hr.contract_type_employee'),
    ('worker', 'construction_payroll.employee_type_worker'),
)


def migrate(cr, version):
    if not version or not column_exists(cr, 'hr_version', 'employee_type') \
            or not column_exists(cr, 'hr_version', 'employee_type_id'):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for old, xmlid in OLD_TO_NEW:
        new_type = env.ref(xmlid, raise_if_not_found=False)
        if not new_type:
            _logger.warning("construction_payroll: no %s type; the versions that "
                            "were %r keep no Employee Type.", xmlid, old)
            continue
        cr.execute("""
            UPDATE hr_version
               SET employee_type_id = %s
             WHERE employee_type_id IS NULL
               AND employee_type = %s
        """, (new_type.id, old))
        _logger.info("construction_payroll: Employee Type %s set on %s version(s) "
                     "that were %r on Odoo 19.", xmlid, cr.rowcount, old)

    office_type = env.ref('hr.contract_type_employee', raise_if_not_found=False)
    cr.execute("""
        SELECT count(*)
          FROM hr_version
         WHERE employee_type = 'employee'
           AND employee_type_id IS DISTINCT FROM %s
    """, (office_type.id if office_type else None,))
    moved = cr.fetchone()[0]
    if moved:
        _logger.warning("construction_payroll: %s version(s) were Employee (office "
                        "staff) on Odoo 19 and carry another Employee Type now, so "
                        "they are labour from now on.", moved)
    env['hr.version'].invalidate_model(['employee_type_id'])
