# -*- coding: utf-8 -*-
"""Every timesheet hour costs what it costs.

The cost of an hour is Odoo's own: hr_timesheet prices a timesheet line into
its analytic amount, minus the hours at the employee's hourly cost, and
Project Profitability and the analytic reports read that amount. What Odoo
does not know is overtime, so _hourly_cost adds the line's overtime factor:
the punched lines of construction_attendance_timesheet.py and the lines typed by hand
are priced the same way, in one place.

Hours are priced by the employee's salary of the same period: the rate of a
line is worked out from the employee's payslip that covers the line's date
(the contract version's salary where there is none), not from the employee's
rate of today. Order of sources: payslip by its dates, payslip by its month
and year, contract version of that date, the employee's hourly cost
(_construction_period_hourly_costs).
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.construction_payroll.models.utils import MONTH_ABBR

from .construction_attendance_timesheet import OVERTIME_SUFFIX, TIMESHEET_TAG

# A change to one of these makes hr_timesheet price a line again
# (_timesheet_postprocess_values).
PRICED_ON = ('unit_amount', 'employee_id', 'account_id')


class AccountAnalyticLine(models.Model):
    _inherit = 'account.analytic.line'

    # ------------------------------------------------------------------
    # What an hour costs
    # ------------------------------------------------------------------
    def _construction_is_overtime(self):
        """An overtime hour: a name ending " - Overtime", which is how the
        punches' run names its overtime line and how the dashboard tells it."""
        self.ensure_one()
        return (self.name or '').endswith(OVERTIME_SUFFIX)

    def _construction_overtime_factors(self):
        """{line id: factor} for the overtime lines among these. A line that
        is not overtime costs its hours at 1.0 and is left out.

        The factor is the payroll's, a setting of the company that pays the
        hour (the employee's): Overtime Factor - Off Days on its Weekly Off
        Day and on its public holidays, Overtime Factor - Regular Days on any
        other day, the days read as the attendance sheet reads them
        (construction_payroll). A factor left empty counts as 1.0. One holidays query
        per company."""
        factors = {}
        overtime = self.sudo().filtered(
            lambda line: line.date and line._construction_is_overtime())
        for company, lines in overtime.grouped(
                lambda line: line.employee_id.company_id or line.company_id).items():
            if not company:
                continue
            off_weekday = int(company.construction_weekly_off_day or '4')
            dates = lines.mapped('date')
            holidays = company._construction_public_holidays(min(dates), max(dates))
            for line in lines:
                off = line.date in holidays or line.date.weekday() == off_weekday
                factors[line.id] = (company.construction_ot_factor_off if off
                                    else company.construction_ot_factor_regular) or 1.0
        return factors

    @api.model
    def _construction_payslip_gross(self, employee_ids):
        """{employee id: [(from, to, month number, year, gross, id), ...]} of
        the employees' payslips with a gross salary, cancelled ones left out.
        One search for the employees not yet read in this transaction, so the
        daily run's batches do not search per line."""
        cache = self.env.cr.cache.setdefault('construction_period_payslips', {})
        missing = [eid for eid in set(employee_ids) if eid not in cache]
        if missing:
            Payslip = self.env['construction.payslip'].sudo()
            domain = [('employee_id', 'in', missing), ('gross_salary', '>', 0)]
            states = dict(Payslip._fields['state'].selection)
            if 'cancel' in states:
                domain.append(('state', '!=', 'cancel'))
            for eid in missing:
                cache[eid] = []
            months = {abbr: number for number, abbr in MONTH_ABBR.items()}
            for slip in Payslip.search_fetch(domain, [
                    'employee_id', 'from_date', 'to_date', 'month', 'year',
                    'gross_salary']):
                year = (slip.year or '').strip()
                cache[slip.employee_id.id].append((
                    slip.from_date, slip.to_date, months.get(slip.month),
                    int(year) if year.isdigit() else None,
                    slip.gross_salary, slip.id))
        return {eid: cache[eid] for eid in set(employee_ids)}

    @api.model
    def _construction_payslip_gross_at(self, slips, day):
        """The gross of the payslip covering day: the latest payslip whose
        from/to dates hold it; else the latest with no dates whose month and
        year are the day's. 0.0 when none."""
        dated = [s for s in slips if s[0] and s[1] and s[0] <= day <= s[1]]
        if not dated:
            dated = [s for s in slips
                     if not (s[0] and s[1]) and s[2] == day.month and s[3] == day.year]
        return max(dated, key=lambda s: s[5])[4] if dated else 0.0

    def _construction_period_hourly_costs(self):
        """{line id: hourly rate at the salary of the line's own date}.

        round(gross / 30 / hours per day, 2), with the gross of the period the
        line falls in, taken from the first source that has one:

        1. the employee's payslip whose From/To dates hold the line's date
           (cancelled ones ignored, the latest when several);
        2. a payslip with no dates whose month and year are the line's;
        3. the employee's contract version valid on the line's date
           (employee._get_version): wage + housing + transportation + other
           allowances.

        Hours per day come from that version's working schedule, 8 when it has
        none. A line with no employee or date, or no salary in any source,
        gets 0.0: the caller falls back to the employee's hourly cost.

        Payslips are read once per employee and versions once per
        (employee, date) and kept for the transaction, so a long run does not
        price each line from scratch."""
        rates = {}
        lines = self.sudo().filtered(lambda line: line.employee_id and line.date)
        slips = self._construction_payslip_gross(lines.employee_id.ids)
        cache = self.env.cr.cache.setdefault('construction_period_hourly_rate', {})
        by_date = {}
        for line in self.sudo():
            rates[line.id] = 0.0
            if line not in lines:
                continue
            employee = line.employee_id
            key = (employee.id, line.date)
            if key not in by_date:
                version = employee._get_version(line.date)
                gross = self._construction_payslip_gross_at(slips[employee.id], line.date)
                if not gross and version:
                    gross = sum(
                        (version[fname] or 0.0) for fname in (
                            'wage', 'l10n_ae_housing_allowance',
                            'l10n_ae_transportation_allowance',
                            'l10n_ae_other_allowances')
                        if fname in version._fields)
                calendar = (version.resource_calendar_id
                            if version and 'resource_calendar_id' in version._fields
                            else employee.resource_calendar_id)
                hours = calendar.hours_per_day or 8.0
                rate_key = (gross, hours)
                if rate_key not in cache:
                    cache[rate_key] = round(gross / 30.0 / hours, 2) if gross else 0.0
                by_date[key] = cache[rate_key]
            rates[line.id] = by_date[key]
        return rates

    def _hourly_cost(self):
        """The employee's hourly cost at the salary of the line's date, times
        the overtime factor of the line. hr_timesheet prices a line with this
        whenever its hours, employee or account are written, typed or punched
        alike. A version with no salary on that date falls back to Odoo's own
        (the employee's hourly cost), so nothing priced before becomes free.

        A caller that has the rates and factors of many lines at hand passes
        the line's in the context (construction_period_rate, construction_overtime_factor)
        instead of having each line look them up."""
        cost = self.env.context.get('construction_period_rate')
        if cost is None:
            cost = self._construction_period_hourly_costs().get(self.id, 0.0)
        cost = cost or super()._hourly_cost()
        if not cost:
            return cost
        factor = self.env.context.get('construction_overtime_factor')
        if factor is None:
            factor = self._construction_overtime_factors().get(self.id, 1.0)
        return cost * factor

    def _construction_labour_amounts(self, factors=None):
        """{line: analytic amount} of these lines, worked out as
        hr_timesheet's _timesheet_postprocess_values works it out: minus the
        hours at the hourly cost, in the analytic account's currency.
        `factors` are _construction_overtime_factors() when the caller has them."""
        if factors is None:
            factors = self._construction_overtime_factors()
        rates = self._construction_period_hourly_costs()
        result = {}
        for line in self:
            priced = line.with_context(
                construction_overtime_factor=factors.get(line.id, 1.0),
                construction_period_rate=rates.get(line.id, 0.0))
            result[line] = line.employee_id.currency_id._convert(
                -line.unit_amount * priced._hourly_cost(),
                line.account_id.currency_id or line.currency_id,
                self.env.company, line.date)
        return result

    # ------------------------------------------------------------------
    # The hours of a day somebody punched come from the machine
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            self._construction_refuse_typed_hours([
                (vals.get('employee_id'), vals.get('date'), vals.get('project_id'),
                 vals.get('name'), vals.get('holiday_id'), vals.get('global_leave_id'))
                for vals in vals_list])
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su and any(
                fname in vals for fname in
                ('employee_id', 'date', 'project_id', 'unit_amount', 'name')):
            self._construction_refuse_typed_hours([
                (vals.get('employee_id', line.employee_id.id),
                 vals.get('date', line.date),
                 vals.get('project_id', line.project_id.id),
                 vals.get('name', line.name),
                 vals.get('holiday_id', line.holiday_id.id if 'holiday_id' in line._fields else False),
                 vals.get('global_leave_id', line.global_leave_id.id if 'global_leave_id' in line._fields else False))
                for line in self])
        return super().write(vals)

    @api.model
    def _construction_refuse_typed_hours(self, rows):
        """Refuse a project timesheet line typed for an employee who punched
        that day. Each row is (employee, date, project, name, time off request,
        global time off). The generator's own lines ([BIO]) and the time-off
        lines Odoo writes are not typed hours; the generator runs as sudo, so
        it never gets here."""
        todo = []
        for employee_id, day, project_id, name, holiday_id, leave_id in rows:
            if (not employee_id or not project_id or holiday_id or leave_id
                    or (name or '').startswith(TIMESHEET_TAG)):
                continue
            day = fields.Date.to_date(day) or fields.Date.context_today(self)
            todo.append((employee_id, day))
        if not todo:
            return
        Day = self.env['construction.attendance']
        start = Day._day_window_utc(min(day for _e, day in todo))[0]
        end = Day._day_window_utc(max(day for _e, day in todo))[1]
        punched = {
            (att.employee_id.id, Day._attendance_local_day(att))
            for att in self.env['hr.attendance'].sudo().search([
                ('employee_id', 'in', list({e for e, _d in todo})),
                ('check_in', '>=', start), ('check_in', '<', end)])}
        for employee_id, day in todo:
            if (employee_id, day) in punched:
                employee = self.env['hr.employee'].sudo().browse(employee_id)
                raise UserError(self.env._(
                    "%(employee)s punched on %(date)s: the hours of that day come "
                    "from the attendance machine. Correct the punch, or the project "
                    "of the machine, instead of typing them.",
                    employee=employee.name, date=day))

    def _timesheet_postprocess_values(self, values):
        """Price a line again when it becomes overtime or stops being it.

        hr_timesheet prices a line again only when its hours, employee or
        account change; naming a line "... - Overtime" changes its price too."""
        result = super()._timesheet_postprocess_values(values)
        if 'name' in values and not any(fname in values for fname in PRICED_ON):
            for line, amount in self.sudo()._construction_labour_amounts().items():
                if line.currency_id.compare_amounts(amount, line.amount):
                    result[line.id]['amount'] = amount
        return result

    @api.model
    def construction_reprice_punched_hours(self, date_from, date_to, dry_run=True,
                                  punched_only=True):
        """Give the timesheet lines of a period the amount they cost at the
        salary of their own date.

        Earlier versions of the punches' run wrote its [BIO] lines with no
        money, and an overtime hour typed by hand cost like any other. This
        prices the lines dated date_from to date_to (both included) exactly as
        a new line is priced (_hourly_cost): at the salary of their own date,
        from the payslip covering it, else its month's payslip, else the
        contract version of that date, else the employee's hourly cost; nothing else on them changes. A
        line already right is left alone, so it can be run again.

        dry_run (the default) writes nothing: the figures say what writing
        would do. punched_only=False takes every timesheet line of the
        period, the typed ones too. For an administrator, from a shell:

            Line = env['account.analytic.line']
            Line.construction_reprice_punched_hours('2026-01-01', '2026-01-31')
            Line.construction_reprice_punched_hours('2026-01-01', '2026-01-31', dry_run=False)
            env.cr.commit()

        no_hourly_cost counts the lines with neither a rate at their date's
        salary nor the employee's hourly cost.

        Returns {'lines', 'overtime_lines', 'no_hourly_cost', 'to_change',
        'written', 'cost_before', 'cost_after', 'dry_run'}: the costs are the
        lines' total, as a positive figure, before and after.
        """
        if not self.env.is_admin():
            raise AccessError(self.env._(
                "Only an administrator can price the timesheets again."))
        domain = [
            ('project_id', '!=', False),
            ('date', '>=', fields.Date.to_date(date_from)),
            ('date', '<=', fields.Date.to_date(date_to)),
        ]
        if punched_only:
            domain.append(('name', '=like', TIMESHEET_TAG + '%'))
        lines = self.sudo().search(domain, order='date, id')
        factors = lines._construction_overtime_factors()
        report = {
            'lines': len(lines),
            'overtime_lines': len(factors),
            'no_hourly_cost': 0, 'to_change': 0, 'written': 0,
            'cost_before': 0.0, 'cost_after': 0.0, 'dry_run': bool(dry_run),
        }
        changes = {}
        rates = lines._construction_period_hourly_costs()
        for line, amount in lines._construction_labour_amounts(factors).items():
            if not (rates.get(line.id) or line.employee_id.hourly_cost):
                report['no_hourly_cost'] += 1
            report['cost_before'] -= line.amount
            report['cost_after'] -= amount
            if line.currency_id.compare_amounts(amount, line.amount):
                report['to_change'] += 1
                changes.setdefault(amount, lines.browse())
                changes[amount] |= line
        if not dry_run:
            # amount alone: hr_timesheet does not price a line again for it.
            for amount, group in changes.items():
                group.write({'amount': amount})
            report['written'] = report['to_change']
        report['cost_before'] = round(report['cost_before'], 2)
        report['cost_after'] = round(report['cost_after'], 2)
        return report
