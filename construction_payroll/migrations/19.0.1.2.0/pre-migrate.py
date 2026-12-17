# -*- coding: utf-8 -*-
"""Two custom pieces give way to Odoo's own, and their data is carried over
before the update drops them. Both are written in SQL, because the column and
the table are gone once the module loads; each does nothing when there is
nothing to carry, so a second run is a no-op.

1. The Workforce field gives way to Odoo's Employee Type. Its value is carried
   onto the employee's current version: office staff become Employee, labour
   and project staff become Worker (they were already paid alike: labour
   sheet and overtime). A version on another type (student, trainee,
   contractor, freelancer) is left as it is.

2. Payroll reads Odoo's own Public Holidays, and construction.public.holiday
   goes. Each of its rows is copied to resource_calendar_leaves with no
   resource, so it is a public holiday of the company: the whole local day in
   the time zone of the company's working calendar (UTC when it has none),
   stored in UTC. A row with no company becomes one holiday per company, and a
   day the company already has as a public holiday is not copied twice.
"""
import logging
from datetime import datetime, time

import pytz

_logger = logging.getLogger(__name__)

NEW_TYPE = ("CASE WHEN e.construction_workforce = 'office_staff' "
            "THEN 'employee' ELSE 'worker' END")


def _column_exists(cr, table, column):
    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = %s AND column_name = %s
    """, (table, column))
    return bool(cr.fetchone())


def _workforce_to_employee_type(cr):
    # Both columns are Odoo 19's: on a database already past them there is
    # nothing to carry (20.0.1.4.0 carries hr_version.employee_type on).
    if not (_column_exists(cr, 'hr_employee', 'construction_workforce')
            and _column_exists(cr, 'hr_version', 'employee_type')):
        return
    cr.execute(f"""
        UPDATE hr_version v
           SET employee_type = {NEW_TYPE}
          FROM hr_employee e
         WHERE e.current_version_id = v.id
           AND e.construction_workforce IS NOT NULL
           AND v.employee_type IN ('employee', 'worker')
           AND v.employee_type IS DISTINCT FROM {NEW_TYPE}
    """)
    _logger.info("construction_payroll: Employee Type set from Workforce on "
                 "%s current version(s).", cr.rowcount)


def _company_timezones(cr):
    cr.execute("""
        SELECT c.id, cal.tz
          FROM res_company c
          LEFT JOIN resource_calendar cal ON cal.id = c.resource_calendar_id
    """)
    return {company_id: pytz.timezone(tz or 'UTC') for company_id, tz in cr.fetchall()}


def _public_holidays_to_odoo(cr):
    cr.execute("SELECT to_regclass('construction_public_holiday')")
    if not cr.fetchone()[0]:
        return
    cr.execute("SELECT name, date, company_id FROM construction_public_holiday")
    rows = cr.fetchall()
    if not rows:
        return
    has_time_type = _column_exists(cr, 'resource_calendar_leaves', 'time_type')
    zones = _company_timezones(cr)
    columns = ("name, company_id, date_from, date_to, resource_id, create_uid, "
               "write_uid, create_date, write_date")
    values = ("%s, %s, %s, %s, NULL, 1, 1, now() at time zone 'utc', "
              "now() at time zone 'utc'")
    if has_time_type:
        columns += ", time_type"
        values += ", 'leave'"
    copied = 0
    for name, day, company_id in rows:
        for company in ([company_id] if company_id else list(zones)):
            tz = zones.get(company, pytz.utc)
            start, end = (
                tz.localize(datetime.combine(day, at)).astimezone(pytz.utc)
                .replace(tzinfo=None)
                for at in (time.min, time(23, 59, 59)))
            cr.execute("""
                SELECT 1 FROM resource_calendar_leaves
                 WHERE resource_id IS NULL AND company_id = %s
                   AND date_from = %s AND date_to = %s
            """, (company, start, end))
            if cr.fetchone():
                continue
            cr.execute(
                f"INSERT INTO resource_calendar_leaves ({columns}) VALUES ({values})",
                (name, company, start, end))
            copied += 1
    _logger.info("construction_payroll: %s public holiday(s) copied to Odoo's "
                 "Public Holidays.", copied)


def migrate(cr, version):
    if not version:
        return
    _workforce_to_employee_type(cr)
    _public_holidays_to_odoo(cr)
