# -*- coding: utf-8 -*-
"""The line's Employee Type held Odoo 19's choice itself (employee, worker,
student, trainee, contractor, freelance). On Odoo 20 it is office or labour
only: Office Staff when the employee's current version has Odoo's Employee
type, Labour otherwise, nothing on a line with no employee. Payroll, which
loads first, has already given the versions coming from Odoo 19 their type
(construction_payroll, migrations/20.0.1.4.0), so every line is set again from
it here.

Written in SQL, the same rule as _compute_employee_type: through the ORM the
change would also recompute the late and early minutes of every line it
touches, with today's working schedules, and rewrite past months. Only the
lines whose value changes are written; nothing is posted in the chatter. A
fresh install does nothing, a second run writes nothing.
"""
import logging

from odoo import SUPERUSER_ID, api
from odoo.tools.sql import column_exists, table_exists

_logger = logging.getLogger(__name__)

TABLE = 'construction_attendance_line'


def migrate(cr, version):
    if not version or not table_exists(cr, TABLE) \
            or not column_exists(cr, TABLE, 'employee_type') \
            or not column_exists(cr, 'hr_version', 'employee_type_id'):
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    office_type = env.ref('hr.contract_type_employee', raise_if_not_found=False)
    cr.execute(f"""
        UPDATE {TABLE} AS l
           SET employee_type = t.new_type
          FROM (
                SELECT e.id AS employee_id,
                       CASE WHEN v.employee_type_id = %(office)s
                            THEN 'employee' ELSE 'worker' END AS new_type
                  FROM hr_employee e
                  LEFT JOIN hr_version v ON v.id = e.current_version_id
               ) AS t
         WHERE l.employee_id = t.employee_id
           AND l.employee_type IS DISTINCT FROM t.new_type
    """, {'office': office_type.id if office_type else None})
    changed = cr.rowcount
    cr.execute(f"""
        UPDATE {TABLE}
           SET employee_type = NULL
         WHERE employee_id IS NULL
           AND employee_type IS NOT NULL
    """)
    changed += cr.rowcount
    _logger.info("construction_attendance: Employee Type set again on %s attendance "
                 "line(s) from the employee's type (Office Staff or Labour).", changed)
    env['construction.attendance.line'].invalidate_model(['employee_type'])
