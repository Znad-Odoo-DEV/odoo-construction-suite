# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models


def _name(val, fallback):
    """Grouped rows and read return m2o as (id, name); normalize to a label."""
    if isinstance(val, (list, tuple)):
        return val[1] or fallback
    return val or fallback


def _rid(val):
    """Return the id out of a grouped-row / read m2o value, or False."""
    if isinstance(val, (list, tuple)):
        return val[0]
    return val or False


def _group_rows(model, domain, groupby, sums=()):
    """Grouped rows as dicts keyed like the pre-20 read_group: sums by bare
    field name, plus ``__count``; many2one values come as (id, name)."""
    rows = model.formatted_read_group(
        domain, groupby, [f'{f}:sum' for f in sums] + ['__count'])
    for row in rows:
        for f in sums:
            row[f] = row.pop(f'{f}:sum')
    return rows


class ConstructionAttendanceDashboard(models.TransientModel):
    _name = 'construction.attendance.dashboard'
    _description = "Attendance Dashboard"

    # The dashboard is a client action; this transient model exists only to host
    # the analytics endpoint. No stored fields are needed.

    # ------------------------------------------------------------------
    # Analytics endpoint for the OWL dashboard.
    # A handful of read_group / search_read calls keep this cheap on large
    # attendance sets (500+ employees over a month). Record rules already scope
    # every query to the user's companies, so the figures follow the same
    # security the rest of the app enforces.
    # ------------------------------------------------------------------
    @api.model
    def get_dashboard_data(self, date_from=None, date_to=None):
        """Return every KPI, chart dataset and report table for one period.

        ``date_from`` / ``date_to`` are ``YYYY-MM-DD`` strings. They default to
        the first day of the current month .. today.
        """
        today = fields.Date.context_today(self)
        date_from = fields.Date.to_date(date_from) if date_from else today.replace(day=1)
        date_to = fields.Date.to_date(date_to) if date_to else today
        if date_from > date_to:
            date_from, date_to = date_to, date_from

        Line = self.env['construction.attendance.line']
        base = [('date', '>=', date_from), ('date', '<=', date_to)]
        present_dom = base + [('first_punch', '!=', False)]
        # Absent, and still on the roster: somebody archived since keeps the
        # day's flag on the line and is left out of the count (see
        # construction.attendance._compute_line_stats).
        absent_dom = base + [('absent', '=', True), ('employee_id.active', '=', True)]
        leave_dom = base + [('on_leave', '=', True)]
        staff_dom = base + [('staff', '=', True)]
        # A single punch leaves last_punch == first_punch (never False), so the
        # stored missing_checkout flag is what marks a check-in with no check-out.
        missing_co_dom = base + [('missing_checkout', '=', True)]
        # No badge, not on leave, not office staff - which is what the hint
        # under this table has promised all along. It used to borrow
        # head_office_staff, and while that flag meant "no badge" the borrowing
        # was nearly right (it never excluded staff, so the hint overstated
        # it). Now that the flag means "office staff" it would list the
        # opposite of what the heading says. Said in full instead of borrowed.
        no_reason_dom = base + [('attendance_id', '=', False),
                                ('on_leave', '=', False),
                                ('staff', '=', False)]

        # --- Distinct-employee headcounts (one grouped query each) -----------
        emp_all = _group_rows(Line, base, ['employee_id'])
        staff_emp = _group_rows(Line, staff_dom, ['employee_id'])
        total_employees = len([r for r in emp_all if _rid(r['employee_id'])])
        total_staff = len([r for r in staff_emp if _rid(r['employee_id'])])

        # --- Active projects in the period -----------------------------------
        proj_all = _group_rows(Line, base, ['project_id'])
        active_projects = len([r for r in proj_all if _rid(r['project_id'])])

        # --- Simple counts ---------------------------------------------------
        present = Line.search_count(present_dom)
        missing_checkout = Line.search_count(missing_co_dom)

        # --- Absences: one read covers the chart, the ranking and the table --
        absent_rows = Line.search_read(
            absent_dom, ['employee_id', 'project_id', 'company_id'], limit=20000)
        total_absences = len(absent_rows)
        by_emp, by_proj = {}, {}
        for r in absent_rows:
            eid = _rid(r['employee_id'])
            if eid:
                slot = by_emp.setdefault(eid, {
                    'name': _name(r['employee_id'], 'Unknown'),
                    'count': 0, 'project': '', 'company': '',
                })
                slot['count'] += 1
                if not slot['project'] and _rid(r['project_id']):
                    slot['project'] = _name(r['project_id'], '')
                if not slot['company'] and _rid(r['company_id']):
                    slot['company'] = _name(r['company_id'], '')
            pname = _name(r['project_id'], 'Unassigned')
            by_proj[pname] = by_proj.get(pname, 0) + 1

        emp_ranked = sorted(by_emp.values(), key=lambda e: e['count'], reverse=True)
        proj_ranked = sorted(by_proj.items(), key=lambda p: p[1], reverse=True)

        # --- On leave: count each employee once across the whole period, not
        #     once per day. (Swap the project dimension for a leave-type field
        #     once one is available.) --------------------------------------------
        leave_rows = Line.search_read(leave_dom, ['employee_id', 'project_id'], limit=20000)
        on_leave_emps = set()
        leave_proj_emps = {}
        for r in leave_rows:
            eid = _rid(r['employee_id'])
            if not eid:
                continue
            on_leave_emps.add(eid)
            pname = _name(r['project_id'], 'Unassigned')
            leave_proj_emps.setdefault(pname, set()).add(eid)
        on_leave = len(on_leave_emps)
        leave_proj = sorted(
            ((pname, len(emps)) for pname, emps in leave_proj_emps.items()),
            key=lambda p: p[1], reverse=True)

        # --- Overtime by project / employee, split regular vs off-day --------
        # On off days (Friday) every worked hour is overtime, so grouping by the
        # day type separates "regular OT" (hours past the 8h day) from "off-day
        # OT" (the whole Friday).
        ot_dom = base + [('total_ot', '>', 0)]
        proj_ot_rows = _group_rows(
            Line, ot_dom, ['project_id', 'attendance_type'], ['total_ot'])
        proj_ot = {}
        total_ot_reg = total_ot_off = 0.0
        for r in proj_ot_rows:
            pname = _name(r['project_id'], 'Unassigned')
            hours = r['total_ot'] or 0.0
            slot = proj_ot.setdefault(pname, {'reg': 0.0, 'off': 0.0})
            if r['attendance_type'] == 'Off Day':
                slot['off'] += hours
                total_ot_off += hours
            else:
                slot['reg'] += hours
                total_ot_reg += hours
        ot_project_table = sorted(
            ({'project': p, 'reg': v['reg'], 'off': v['off'], 'total': v['reg'] + v['off']}
             for p, v in proj_ot.items()),
            key=lambda x: x['total'], reverse=True)

        emp_ot_rows = _group_rows(
            Line, ot_dom, ['employee_id', 'project_id', 'attendance_type'],
            ['total_ot'])
        emp_ot = {}
        for r in emp_ot_rows:
            eid = _rid(r['employee_id'])
            if not eid:
                continue
            key = (eid, _rid(r['project_id']))
            slot = emp_ot.setdefault(key, {
                'employee': _name(r['employee_id'], 'Unknown'),
                'project': _name(r['project_id'], 'Unassigned'),
                'reg': 0.0, 'off': 0.0,
            })
            hours = r['total_ot'] or 0.0
            if r['attendance_type'] == 'Off Day':
                slot['off'] += hours
            else:
                slot['reg'] += hours
        ot_employee_table = sorted(
            ({**v, 'total': v['reg'] + v['off']} for v in emp_ot.values()),
            key=lambda x: x['total'], reverse=True)[:50]
        total_overtime = total_ot_reg + total_ot_off

        # --- Attendance trend: present vs absent per day ---------------------
        # The 'date:day' value is (ISO start date, locale label); the ISO date
        # is the robust key (the label is locale-formatted and unsafe).
        def _day_map(rows):
            out = {}
            for r in rows:
                span = r.get('date:day')
                if span and span[0]:
                    out[span[0]] = r['__count']
            return out

        present_map = _day_map(_group_rows(Line, present_dom, ['date:day']))
        absent_map = _day_map(_group_rows(Line, absent_dom, ['date:day']))
        trend_labels, trend_present, trend_absent = [], [], []
        cursor = date_from
        while cursor <= date_to:
            iso = cursor.strftime('%Y-%m-%d')
            trend_labels.append(cursor.strftime('%d %b'))
            trend_present.append(present_map.get(iso, 0))
            trend_absent.append(absent_map.get(iso, 0))
            cursor += timedelta(days=1)

        # --- Missing check-out table ----------------------------------------
        mco_lines = Line.search(missing_co_dom, order='date desc', limit=500)
        missing_checkout_table = []
        for line in mco_lines:
            # Show the punch in the user's timezone, not raw UTC.
            check_in = '-'
            if line.first_punch:
                local = fields.Datetime.context_timestamp(line, line.first_punch)
                check_in = local.strftime('%Y-%m-%d %H:%M')
            missing_checkout_table.append({
                'employee': line.employee_id.display_name or 'Unknown',
                'company': line.company_id.display_name or '-',
                'project': line.project_id.display_name or '-',
                'date': fields.Date.to_string(line.date) if line.date else '-',
                'check_in': check_in,
                'duration': line.total_time or 0.0,
            })

        # --- No-justification table (deduped by employee) --------------------
        nr_rows = Line.search_read(
            no_reason_dom,
            ['employee_id', 'company_id', 'project_id', 'error_note'], limit=20000)
        no_reason_by_emp = {}
        for r in nr_rows:
            eid = _rid(r['employee_id'])
            if not eid:
                continue
            slot = no_reason_by_emp.setdefault(eid, {
                'employee': _name(r['employee_id'], 'Unknown'),
                'company': _name(r['company_id'], '-'),
                'project': _name(r['project_id'], '-'),
                'note': r['error_note'] or '',
            })
            if slot['note'] == '' and r['error_note']:
                slot['note'] = r['error_note']
        no_reason_table = sorted(
            no_reason_by_emp.values(), key=lambda e: e['employee'])
        no_reason_count = len(no_reason_table)

        denom = present + total_absences
        attendance_rate = (present / denom * 100.0) if denom else 0.0
        absence_rate = (total_absences / denom * 100.0) if denom else 0.0

        return {
            'date_from': fields.Date.to_string(date_from),
            'date_to': fields.Date.to_string(date_to),
            'kpis': {
                'total_employees': total_employees,
                'total_attendance': present,
                'total_absences': total_absences,
                'total_on_leave': on_leave,
                'total_staff': total_staff,
                'active_projects': active_projects,
                'attendance_rate': attendance_rate,
                'absence_rate': absence_rate,
                'missing_checkout': missing_checkout,
                'no_reason': no_reason_count,
                'total_overtime': total_overtime,
                'total_ot_reg': total_ot_reg,
                'total_ot_off': total_ot_off,
            },
            'absence_overview': {
                'labels': ['Present', 'Absent', 'On Leave', 'Staff / Engineer'],
                'data': [present, total_absences, on_leave, total_staff],
            },
            'top_absences': {
                'labels': [e['name'] for e in emp_ranked[:10]],
                'data': [e['count'] for e in emp_ranked[:10]],
            },
            'absence_by_project': {
                'labels': [p[0] for p in proj_ranked],
                'data': [p[1] for p in proj_ranked],
            },
            'leave_distribution': {
                'labels': [p[0] for p in leave_proj],
                'data': [p[1] for p in leave_proj],
            },
            'overtime_by_project': {
                'labels': [r['project'] for r in ot_project_table],
                'data': [r['total'] for r in ot_project_table],
            },
            'attendance_trend': {
                'labels': trend_labels,
                'present': trend_present,
                'absent': trend_absent,
            },
            'most_absences_table': [{
                'employee': e['name'],
                'project': e['project'] or '-',
                'company': e['company'] or '-',
                'days': e['count'],
            } for e in emp_ranked[:20]],
            'missing_checkout_table': missing_checkout_table,
            'no_reason_table': no_reason_table,
            'ot_project_table': ot_project_table,
            'ot_employee_table': ot_employee_table,
        }
