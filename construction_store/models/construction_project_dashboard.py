# -*- coding: utf-8 -*-
"""Progress and Planning dashboard: one call that answers the questions a
project director asks every morning (what is the work worth, what did it
cost so far, where are we over budget, what is waiting for someone).

Nothing is stored: the model is abstract and every figure is aggregated on
demand, per project / work type / month in a handful of queries, so it stays
fast for every project of the company at once. The projects are chosen with
the caller's own rights; the aggregates then run as superuser, because a
reader may not read the stock moves or the bills the figures come from, and
the figure is all that leaves.

The SPC / subcontract data, Approvals, the measurements (construction_progress) and the
programme (construction_planning) are not dependencies of this module: they are read
only when their models and fields are there.

Labour is what the projects' timesheets cost: the analytic amount they
carry (Odoo prices a timesheet at the employee's hourly cost, Construction Attendance
adds the overtime factor). It is one figure everywhere: the Actual Cost card,
the monthly chart, the S-curve and the cost index, and the tasks. The salary
entry charges no project (Construction Payroll), so it is not read here.
"""
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.tools import float_round, format_date
from odoo.tools.misc import formatLang

GROUP_READER = 'construction_project.group_project_reader'
GROUP_ENGINEER = 'construction_project.group_project_engineer'
GROUP_MANAGER = 'construction_project.group_project_manager'

PURCHASE_TYPES = ('in_invoice', 'in_refund', 'in_receipt')

PROGRESS_FIELDS = frozenset(('project_id', 'state', 'date_to', 'amount_period'))
PROGRAMME_FIELDS = frozenset((
    'project_id', 'state', 'weight', 'child_ids', 'date_start', 'date_finish',
    'date_start_baseline', 'date_finish_baseline'))


class ConstructionProjectDashboard(models.AbstractModel):
    _name = 'construction.project.dashboard'
    _description = "Progress and Planning Dashboard"

    # --- small helpers ------------------------------------------------------

    @api.model
    def _construction_round(self, amount):
        return self.env.company.currency_id.round(amount or 0.0)

    @api.model
    def _construction_pct(self, part, whole):
        """A share between 0 and 100 (one decimal), or None without a whole."""
        return float_round(part * 100.0 / whole, precision_digits=1) if whole else None

    @api.model
    def _construction_min_budget_coverage(self):
        """The share (0 to 100) of the bill that must have budget rates before
        the cost index and the estimate at completion are given."""
        # A missing, blank or bad value reads as the default.
        return self.env['ir.config_parameter'].sudo().get_float(
            'construction_store.cpi_min_budget_coverage', 80.0)

    @api.model
    def _construction_index(self, part, whole):
        """A performance index (two decimals), or None without both figures."""
        if part is None or not whole:
            return None
        return float_round(part / whole, precision_digits=2)

    @api.model
    def _construction_action(self, name, model, domain):
        return {'res_model': model, 'domain': domain, 'name': name}

    @api.model
    def _construction_range(self, field, date_from, date_to, as_datetime=False):
        """Domain terms limiting `field` to the dates given."""
        domain = []
        if date_from:
            domain.append((field, '>=', "%s 00:00:00" % date_from
                           if as_datetime else date_from))
        if date_to:
            domain.append((field, '<=', "%s 23:59:59" % date_to
                           if as_datetime else date_to))
        return domain

    @api.model
    def _construction_projects(self, project_ids):
        """The projects of the dashboard: those the user can read, and, when
        none is asked for, those with a bill of quantities or a site store."""
        Project = self.env['project.project']
        if project_ids:
            return Project.search([('id', 'in', list(project_ids))])
        readable = Project.search([])
        with_boq = self.env['construction.boq'].sudo()._read_group(
            [('project_id', 'in', readable.ids)], ['project_id'])
        with_store = self.env['stock.location'].sudo()._read_group(
            [('construction_project_id', 'in', readable.ids)], ['construction_project_id'])
        keep = {p.id for (p,) in with_boq} | {p.id for (p,) in with_store}
        return readable.filtered(lambda p: p.id in keep)

    # --- money that moves ---------------------------------------------------

    @api.model
    def _construction_consumption_domain(self, project_ids, issues=True):
        """Done moves from a store to a site (issues) or back (returns): the
        same reading as the cost report's materials."""
        src, dst = ('!=', '=') if issues else ('=', '!=')
        return [
            ('state', '=', 'done'),
            ('picking_id.project_id', 'in', project_ids),
            ('location_dest_id.usage', dst, 'production'),
            ('location_id.usage', src, 'production'),
        ]

    @api.model
    def _construction_consumption(self, project_ids, date_from, date_to, groupby,
                         aggregate='value:sum'):
        """Issues less returns, {group key: amount}; one query for each."""
        Move = self.env['stock.move']
        result = {}
        for issues, sign in ((True, 1.0), (False, -1.0)):
            if aggregate == 'value:sum':
                # Odoo 20 signs a move's value: an issue (outgoing) is negative, a
                # return (incoming) positive. What the materials cost is its opposite.
                sign = -1.0
            domain = (self._construction_consumption_domain(project_ids, issues)
                      + self._construction_range('date', date_from, date_to, True))
            for key, total in Move._read_group(domain, [groupby], [aggregate]):
                key = key.id if hasattr(key, 'id') else key
                result[key] = result.get(key, 0.0) + sign * total
        return result

    @api.model
    def _construction_purchase_domain(self, project_ids, date_from, date_to):
        """Posted vendor bill lines charged to an item for a product that is
        not stocked (a stocked one is counted when it is issued)."""
        return [
            ('move_id.state', '=', 'posted'),
            ('move_id.move_type', 'in', PURCHASE_TYPES),
            ('display_type', '=', 'product'),
            ('construction_boq_line_id.project_id', 'in', project_ids),
            '|', ('product_id', '=', False),
            ('product_id.is_storable', '=', False),
        ] + self._construction_range('date', date_from, date_to)

    @api.model
    def _construction_certificate_domain(self, project_ids, date_from, date_to):
        """Approved SPC payment certificates; None without the subcontract
        modules."""
        env = self.env
        if ('construction.request' not in env
                or 'certificate_payable' not in env['construction.request']._fields):
            return None
        return [
            ('type_code', '=', 'SPC'), ('state', '=', 'approved'),
            ('contract_id', '!=', False), ('project_id', 'in', project_ids),
        ] + self._construction_range('certificate_date', date_from, date_to)

    @api.model
    def _construction_advance_by_month(self, certificate_domain):
        """The advance drawn inside the approved certificates of the domain,
        per month of the certificate: {'YYYY-MM': amount}. An advance is money
        handed over, not work: the cost report and the contract's certified
        figure leave it out, and so does the dashboard. A certificate that
        mixes work and an advance keeps its work (its payable less the
        advance lines)."""
        env = self.env
        if (certificate_domain is None
                or 'construction.request.certificate.line' not in env):
            return {}
        requests = env['construction.request'].search(
            certificate_domain
            + [('certificate_line_ids.is_advance_payment', '=', True)])
        if not requests:
            return {}
        amounts = {request.id: total for request, total in env[
            'construction.request.certificate.line']._read_group(
                [('request_id', 'in', requests.ids),
                 ('is_advance_payment', '=', True)],
                ['request_id'], ['amount:sum'])}
        months = {}
        for request in requests:
            if request.certificate_date:
                key = request.certificate_date.strftime('%Y-%m')
                months[key] = months.get(key, 0.0) + amounts.get(request.id, 0.0)
        return months

    @api.model
    def _construction_can_budget(self):
        """Whether the user may see the budget rates, so the budgeted cost,
        the margin and the indexes built on them: engineers and above. The
        dashboard and the project update both ask this one question."""
        return self.env.user.has_group(GROUP_ENGINEER)

    @api.model
    def construction_update_figures(self, project):
        """The figures a new Project Update of a construction job opens with,
        read as the current user: what he may see on the dashboard is what is
        written. Progress and the schedule index for every reader; the costs
        only where `_construction_can_budget` says so. None when the project is not a
        construction one, is not readable on the dashboard, or has no bill."""
        project.ensure_one()
        if (not project.is_construction
                or not self.env.user.has_group(GROUP_READER)):
            return None
        data = self.get_dashboard_data(project_ids=project.ids)
        kpis = data['kpis']
        if data['filters']['project_ids'] != project.ids or not kpis['boq_value']:
            return None
        figures = {
            'progress': kpis['progress_pct'],
            'spi': kpis['spi'],
            'costs': None,
        }
        if self._construction_can_budget():
            figures['costs'] = {
                key: kpis[key] for key in (
                    'budget_cost', 'actual_cost', 'cpi', 'eac', 'margin_pct')}
        return figures

    # --- the call -----------------------------------------------------------

    @api.model
    def get_dashboard_data(self, project_ids=False, date_from=False,
                           date_to=False):
        """Everything the dashboard shows, for the projects the user can read.

        Readers get the commercial side only: budget figures come back as 0
        and the margin as None, because the budget rates are for engineers.
        """
        if not self.env.user.has_group(GROUP_READER):
            raise AccessError(self.env._(
                "Only project readers can open the dashboard."))
        date_from = (fields.Date.to_string(fields.Date.to_date(date_from))
                     if date_from else False)
        date_to = (fields.Date.to_string(fields.Date.to_date(date_to))
                   if date_to else False)
        can_budget = self._construction_can_budget()
        can_cost_report = self.env['construction.boq.cost.report'].has_access('read')
        can_progress = ('construction.progress.line' in self.env and self.env[
            'construction.progress.line'].has_access('read'))
        can_programme = ('construction.programme.activity' in self.env and self.env[
            'construction.programme.activity'].has_access('read'))

        # The filter offers every project of the dashboard; the figures are
        # those of the projects chosen (all of them when none is).
        available = self._construction_projects(False)
        projects = (available.filtered(lambda p: p.id in set(project_ids))
                    if project_ids else available)
        pids = projects.ids
        company_currency = self.env.company.currency_id
        data = {
            'currency': {
                'symbol': company_currency.symbol,
                'position': company_currency.position,
                'digits': company_currency.decimal_places,
            },
            'filters': {'project_ids': pids, 'date_from': date_from,
                        'date_to': date_to},
            'projects': [{'id': p.id, 'name': p.name} for p in available],
        }
        can_subcontracts = (
            'construction.subcontract' in self.env
            and self.env['construction.subcontract'].has_access('read'))
        # From here on, only the projects the user may read are touched.
        labour_state = self._construction_labour_state()
        with_labour = labour_state == 'ok'
        self = self.sudo()
        _ = self.env._
        Line = self.env['construction.boq.line']
        Report = self.env['construction.boq.cost.report']
        # a Variation Order's item is money only once the order is approved
        line_domain = [('project_id', 'in', pids), ('state', '=', 'approved'),
                       ('display_type', '=', False),
                       '|', ('is_variation', '=', False),
                       ('vo_request_id.state', '=', 'approved')]
        report_domain = [('project_id', 'in', pids),
                         ('boq_state', '=', 'approved')]

        # BOQ value and budget, per work type.
        line_groups = Line._read_group(
            line_domain, ['work_type_id'], ['amount:sum', 'amount_cost:sum'])
        actual_groups = Report._read_group(
            report_domain, ['work_type_id'], ['amount_actual:sum'])
        no_type = _("No work type")
        by_type = {}
        for work_type, value, cost in line_groups:
            by_type[work_type.id] = {
                'name': work_type.name or no_type,
                'boq_value': value, 'budget_cost': cost if can_budget else 0.0,
                'actual_cost': 0.0}
        for work_type, actual in actual_groups:
            row = by_type.setdefault(work_type.id, {
                'name': work_type.name or no_type,
                'boq_value': 0.0, 'budget_cost': 0.0, 'actual_cost': 0.0})
            row['actual_cost'] = actual
        by_work_type = sorted(by_type.values(), key=lambda r: -r['boq_value'])
        boq_value = sum(r['boq_value'] for r in by_work_type)
        budget_cost = sum(r['budget_cost'] for r in by_work_type)
        # Item actuals are the cost control of the whole job: the date range
        # limits the money that moves (issues, purchases, certificates), not
        # what each item has cost since it started. Labour has no item: what
        # the job's timesheets cost is added to the card, for a user who may
        # read what labour costs.
        labour_cost = (sum(self._construction_labour_by_month(pids, False, False).values())
                       if with_labour else None)
        actual_cost = (sum(r['actual_cost'] for r in by_work_type)
                       + (labour_cost or 0.0))
        for row in by_work_type:
            for key in ('boq_value', 'budget_cost', 'actual_cost'):
                row[key] = self._construction_round(row[key])

        # Money in the date range.
        issued = sum(self._construction_consumption(
            pids, date_from, date_to, 'product_id').values())
        [purchases] = self.env['account.move.line']._read_group(
            self._construction_purchase_domain(pids, date_from, date_to),
            [], ['balance:sum'])[0]
        certificate_domain = self._construction_certificate_domain(
            pids, date_from, date_to)
        certified = gross = retention = 0.0
        if certificate_domain is not None:
            [(certified, gross, retention)] = self.env['construction.request']._read_group(
                certificate_domain, [],
                ['certificate_payable:sum', 'certificate_gross:sum',
                 'certificate_retention:sum'])
            drawn = sum(self._construction_advance_by_month(certificate_domain).values())
            certified -= drawn
            gross -= drawn

        # Items to look at.
        over_domain = report_domain + [('used_percent', '>', 100.0)]
        no_rate_domain = line_domain + [('cost_unit', '=', 0.0)]
        no_material_domain = line_domain + [('material_ids', '=', False)]
        waiting_domain = [
            ('construction_engineer_approval', '=', 'requested'),
            ('state', 'not in', ('done', 'cancel')),
            ('project_id', 'in', pids)]
        n_over = Report.search_count(over_domain) if can_budget else 0
        n_no_rate = Line.search_count(no_rate_domain) if can_budget else 0
        n_no_material = Line.search_count(no_material_domain)
        n_waiting = self.env['stock.picking'].search_count(waiting_domain)

        # Earned value, the standard way, on the cost basis: the approved
        # measurements at the budget rates (quantity x cost per unit), against
        # what the baseline programme planned by the same day (the end date,
        # or today) of the budget cost, and against what the work has cost.
        # Without budget rates to read (a reader, or a bill with none) the
        # measurements and the programme are valued at the selling rates, as
        # an index of progress only: no cost index then, and no cost leaves.
        # An approved measurement is work done by the day it was approved,
        # whatever day its period ends: without an end date every approved
        # measurement counts, as on the project form; an end date cuts at it.
        status_date = self._construction_months(date_to)[0]
        earned_until = status_date if date_to else None
        # The budget is read only as far as it covers the bill: with a few
        # items budgeted the cost index and the estimate at completion would
        # compare the cost of the whole job with the budget of a part of it.
        [(covered_value, items_budgeted)] = Line._read_group(
            line_domain + [('cost_unit', '>', 0.0)], [],
            ['amount:sum', '__count'])
        items_total = Line.search_count(line_domain)
        coverage = (self._construction_pct(covered_value, boq_value)
                    if can_budget else None)
        min_coverage = self._construction_min_budget_coverage()
        enough_budget = bool(coverage is not None and coverage >= min_coverage)
        cost_basis = bool(can_budget and budget_cost > 0 and enough_budget)
        earned_by_month = self._construction_earned_by_month(pids, earned_until, cost_basis)
        earned_sell = (sum(earned_by_month['selling'].values())
                       if earned_by_month is not None else None)
        basis = 'cost' if cost_basis else 'selling'
        earned_series = (earned_by_month[basis]
                         if earned_by_month is not None else None)
        earned = (sum(earned_series.values())
                  if earned_series is not None else None)
        activities = self._construction_programme_activities(pids, cost_basis)
        planned = (self._construction_planned_at(activities, status_date, basis)
                   if activities else None)
        # The cost index compares like with like: what the work had cost by
        # the same status date, not what the items cost since the job began.
        cost_by_month = self._construction_cost_by_month(
            pids, status_date, with_labour)
        cost_to_date = sum(cost_by_month.values())

        # The margin is read on the items that have a budget rate: an item
        # without one would count its whole selling value as profit.
        [(priced_value, priced_cost)] = Line._read_group(
            line_domain + [('cost_unit', '!=', 0.0)], [],
            ['amount:sum', 'amount_cost:sum'])

        data['kpis'] = {
            'boq_value': self._construction_round(boq_value),
            'budget_cost': self._construction_round(budget_cost),
            'margin_pct': (self._construction_pct(priced_value - priced_cost, priced_value)
                           if can_budget else None),
            'margin_amount': (self._construction_round(priced_value - priced_cost)
                              if can_budget and priced_value else None),
            'actual_cost': self._construction_round(actual_cost),
            # The labour in the actual cost: None when it is not in it.
            'actual_labour': (self._construction_round(labour_cost)
                              if labour_cost is not None else None),
            'actual_pct_of_budget': (self._construction_pct(actual_cost, budget_cost)
                                     if can_budget else None),
            'materials_issued': self._construction_round(issued),
            'purchases': self._construction_round(purchases),
            'subcontract_certified': self._construction_round(certified),
            'certified_gross': self._construction_round(gross),
            'retention_held': self._construction_round(retention),
            'consumptions_waiting': n_waiting,
            'items_no_rate': n_no_rate,
            'items_no_material': n_no_material,
            'items_over_budget': n_over,
            'earned_value': (self._construction_round(earned)
                             if earned is not None else None),
            'earned_value_selling': (self._construction_round(earned_sell)
                                     if earned_sell is not None else None),
            'planned_value': (self._construction_round(planned)
                              if planned is not None else None),
            'evm_basis': basis,
            'bac': self._construction_round(budget_cost) if cost_basis else None,
            # How much of the bill the budget rates cover, and whether that
            # is too little for the cost index and the estimate (None for a
            # reader, who gets no budget figures).
            'budget_coverage_pct': coverage,
            'budget_items': items_budgeted if can_budget else None,
            'items_total': items_total if can_budget else None,
            'cpi_min_coverage': min_coverage if can_budget else None,
            'cost_withheld': bool(can_budget and budget_cost > 0
                                  and not enough_budget),
            # What the client sees: what the measurements bill, of the bill.
            'progress_pct': (self._construction_pct(earned_sell, boq_value)
                             if earned_sell is not None else None),
            # Without the right to read what labour costs the index would
            # leave labour out and read too good: it is not given.
            'cpi': (self._construction_index(earned, cost_to_date)
                    if cost_basis and labour_state != 'denied' else None),
            'labour_state': labour_state,
            'spi': self._construction_index(earned, planned),
        }
        cpi = data['kpis']['cpi']
        # The budget cost, spent at the pace the work has cost so far.
        data['kpis']['eac'] = (self._construction_round(budget_cost / cpi)
                               if cpi else None)
        # What the measurements bill, less what the work has cost.
        data['kpis']['margin_to_date'] = (
            self._construction_round(earned_sell - cost_to_date)
            if earned_sell is not None and labour_state != 'denied' else None)
        data['by_work_type'] = by_work_type
        data['monthly'] = self._construction_monthly(
            pids, date_from, date_to, with_labour)
        data['s_curve'] = self._construction_s_curve(
            date_to, earned_series, activities, cost_by_month, basis)
        data['top_materials'] = self._construction_top_materials(
            pids, date_from, date_to, can_budget)
        data['over_budget_items'] = (
            self._construction_over_budget(over_domain) if can_budget else [])
        data['subcontracts'] = (
            self._construction_subcontracts(pids) if can_subcontracts else [])

        # Drill-down actions: the records behind a figure.
        move_domain = (self._construction_consumption_domain(pids)
                       + self._construction_range('date', date_from, date_to, True))
        drill = {
            'boq_value': self._construction_action(
                _("BOQ Value"), 'construction.boq.line', line_domain),
            'materials_issued': self._construction_action(
                _("Materials Issued"), 'stock.move', move_domain),
            'purchases': self._construction_action(
                _("Direct Purchases"), 'account.move.line',
                self._construction_purchase_domain(pids, date_from, date_to)),
            'consumptions_waiting': self._construction_action(
                _("Consumptions waiting for an engineer"), 'stock.picking',
                waiting_domain),
            'items_no_material': self._construction_action(
                _("Items without a material"), 'construction.boq.line',
                no_material_domain),
        }
        if can_budget:
            drill['budget_cost'] = self._construction_action(
                _("Budgeted Cost"), 'construction.boq.line', line_domain)
            drill['items_no_rate'] = self._construction_action(
                _("Items without a budget rate"), 'construction.boq.line',
                no_rate_domain)
        if can_cost_report:
            drill['actual_cost'] = self._construction_action(
                _("Actual Cost"), 'construction.boq.cost.report', report_domain)
            if can_budget:
                drill['items_over_budget'] = self._construction_action(
                    _("Items over budget"), 'construction.boq.cost.report', over_domain)
        if certificate_domain is not None:
            drill['subcontract_certified'] = self._construction_action(
                _("Subcontract Certified"), 'construction.request', certificate_domain)
        if earned_by_month is not None and can_progress:
            drill['earned_value'] = self._construction_action(
                _("Earned Value"), 'construction.progress.line',
                self._construction_earned_domain(pids)
                + ([('date_to', '<=', earned_until.isoformat())]
                   if earned_until else []))
        if activities and can_programme:
            drill['planned_value'] = self._construction_action(
                _("Planned Value"), 'construction.programme.activity',
                self._construction_programme_domain(pids))

        alerts = []

        def alert(key, label, count, level, model, domain):
            if count:
                alerts.append({
                    'key': key, 'label': label, 'count': count,
                    'level': level,
                    'action': self._construction_action(label, model, domain)})

        if can_cost_report:
            alert('items_over_budget', _("Items over their budget"),
                  n_over, 'danger', 'construction.boq.cost.report', over_domain)
        # Only who gets the EAC gets this: it is None without the labour and
        # budget rights, and the alert follows it.
        eac = data['kpis']['eac']
        if eac is not None and boq_value and eac > data['kpis']['boq_value']:
            loss = self._construction_round(eac - data['kpis']['boq_value'])
            alert('expected_loss',
                  _("Expected loss: %(amount)s", amount=formatLang(
                      self.env, loss, currency_obj=company_currency)),
                  1, 'danger', 'project.project', [('id', 'in', pids)])
            alerts[-1]['help'] = _(
                "Book a provision for foreseeable losses (IAS 37) and review "
                "the cost to complete")
        alert('consumptions_waiting',
              _("Consumptions waiting for an engineer"),
              n_waiting, 'warning', 'stock.picking', waiting_domain)
        alert('items_no_rate', _("Items without a budget rate"),
              n_no_rate, 'warning', 'construction.boq.line', no_rate_domain)
        alert('items_no_material', _("Items without a material"),
              n_no_material, 'info', 'construction.boq.line', no_material_domain)
        order = {'danger': 0, 'warning': 1, 'info': 2}
        data['alerts'] = sorted(alerts, key=lambda a: order[a['level']])
        data['drill'] = drill
        return data

    # --- blocks -------------------------------------------------------------

    @api.model
    def _construction_months(self, date_to):
        """The status date (date_to, or today) and the first days of the 12
        months that end with it, oldest first."""
        end = fields.Date.to_date(date_to) if date_to else fields.Date.today()
        first = end.replace(day=1) - relativedelta(months=11)
        return end, [first + relativedelta(months=i) for i in range(12)]

    @api.model
    def _construction_money_by_month(self, pids, date_from, date_to, labour=False):
        """The money that moved between the dates, per month ('YYYY-MM'):
        materials issued less returned, direct purchases, subcontract
        certified and, when `labour`, what the timesheets cost, each
        {month: amount}."""
        def by_month(groups, into, sign=1.0):
            for key, total in groups:
                if key:
                    month = key.strftime('%Y-%m')
                    into[month] = into.get(month, 0.0) + sign * total
            return into

        materials = {}
        # Odoo 20 signs a move's value: an issue (outgoing) is negative, a
        # return (incoming) positive. What the materials cost is its opposite.
        for issues, sign in ((True, -1.0), (False, -1.0)):
            domain = (self._construction_consumption_domain(pids, issues)
                      + self._construction_range('date', date_from, date_to, True))
            by_month(self.env['stock.move']._read_group(
                domain, ['date:month'], ['value:sum']), materials, sign)
        purchases = by_month(self.env['account.move.line']._read_group(
            self._construction_purchase_domain(pids, date_from, date_to),
            ['date:month'], ['balance:sum']), {})
        subcontract = {}
        certificate_domain = self._construction_certificate_domain(
            pids, date_from, date_to)
        if certificate_domain is not None:
            by_month(self.env['construction.request']._read_group(
                certificate_domain, ['certificate_date:month'],
                ['certificate_payable:sum']), subcontract)
            for key, drawn in self._construction_advance_by_month(
                    certificate_domain).items():
                subcontract[key] = subcontract.get(key, 0.0) - drawn
        money = {'materials': materials, 'purchases': purchases,
                 'subcontract': subcontract}
        if labour:
            money['labour'] = self._construction_labour_by_month(pids, date_from, date_to)
        return money

    @api.model
    def _construction_monthly(self, pids, date_from, date_to, labour=False):
        """The last 12 months ending at date_to (or today), oldest first,
        every month present: materials issued, purchases, subcontract and
        labour (None when it is not there or not for this user)."""
        end, months = self._construction_months(date_to)
        lo = max(filter(None, [months[0].isoformat(), date_from]))
        hi = min(filter(None, [end.isoformat(), date_to]))
        money = self._construction_money_by_month(pids, lo, hi, labour)
        result = []
        for month in months:
            key = month.strftime('%Y-%m')
            result.append({
                'month': key,
                'label': format_date(self.env, month, date_format='MMM yyyy'),
                'materials': self._construction_round(money['materials'].get(key)),
                'purchases': self._construction_round(money['purchases'].get(key)),
                'subcontract': self._construction_round(money['subcontract'].get(key)),
                'labour': (self._construction_round(money['labour'].get(key))
                           if labour else None),
            })
        return result

    # --- earned value (construction_progress and construction_planning, soft) -------------------

    @api.model
    def _construction_earned_domain(self, pids):
        return [('project_id', 'in', pids), ('state', '=', 'approved')]

    @api.model
    def _construction_programme_domain(self, pids):
        return [('project_id', 'in', pids), ('state', '=', 'baseline')]

    @api.model
    def _construction_earned_by_month(self, pids, end, with_cost=False):
        """What the approved measurements of the projects are worth, per month
        of their end date, up to `end` (all of them when `end` is None):
        {'selling': {'YYYY-MM': value},
        'cost': {...}}, the first at the bill's selling rates (what they bill),
        the second, when `with_cost`, at the budget rates of the items
        (quantity x cost per unit). None without construction_progress, or when the
        projects have no approved measurement at all."""
        env = self.env
        if ('construction.progress.line' not in env or not pids
                or not PROGRESS_FIELDS <= set(env['construction.progress.line']._fields)):
            return None
        Line = env['construction.progress.line']
        domain = self._construction_earned_domain(pids)
        if not Line.search_count(domain, limit=1):
            return None
        groups = Line._read_group(
            domain + ([('date_to', '<=', end.isoformat())] if end else []),
            ['date_to:month', 'boq_line_id'],
            ['amount_period:sum', 'quantity:sum'])
        selling, cost = {}, {}
        for month, item, amount, quantity in groups:
            if month:
                key = month.strftime('%Y-%m')
                selling[key] = selling.get(key, 0.0) + amount
                if with_cost:
                    cost[key] = (cost.get(key, 0.0)
                                 + quantity * (item.cost_unit or 0.0))
        return {'selling': selling, 'cost': cost}

    @api.model
    def _construction_programme_activities(self, pids, with_cost=False):
        """(start, finish, selling value, budget cost) of the working
        activities of the projects' baseline programmes: each is worth its
        weight of its project's BOQ value, and of its approved budget cost
        (the weight is its share of the programme, the same share of the cost
        as of the value: an activity's own package cost is not read), earned
        evenly between its baseline dates (its working dates when it has
        none). [] without construction_planning or a baseline."""
        env = self.env
        if ('construction.programme.activity' not in env or not pids
                or not PROGRAMME_FIELDS <= set(
                    env['construction.programme.activity']._fields)):
            return []
        activities = env['construction.programme.activity'].search(
            self._construction_programme_domain(pids))
        if not activities:
            return []
        boq_value, boq_cost = {}, {}
        for project, value, cost in env['construction.boq.line']._read_group(
                [('project_id', 'in', pids), ('state', '=', 'approved'),
                 ('display_type', '=', False),
                 '|', ('is_variation', '=', False),
                 ('vo_request_id.state', '=', 'approved')],
                ['project_id'], ['amount:sum', 'amount_cost:sum']):
            boq_value[project.id] = value
            boq_cost[project.id] = cost if with_cost else 0.0
        result = []
        # A summary is worth what it holds: only the working activities count.
        for activity in activities.filtered(lambda a: not a.child_ids):
            start = activity.date_start_baseline or activity.date_start
            finish = activity.date_finish_baseline or activity.date_finish
            share = activity.weight / 100.0
            value = share * boq_value.get(activity.project_id.id, 0.0)
            cost = share * boq_cost.get(activity.project_id.id, 0.0)
            if start and finish and value:
                result.append((start, max(start, finish), value, cost))
        return result

    @api.model
    def _construction_planned_at(self, activities, day, basis='selling'):
        """The value the activities planned to have earned by `day`, at the
        selling rates or (`basis` 'cost') at the budget cost."""
        total = 0.0
        for start, finish, selling, cost in activities:
            value = cost if basis == 'cost' else selling
            if day >= finish:
                total += value
            elif day >= start:
                total += value * ((day - start).days + 1) / (
                    (finish - start).days + 1)
        return total

    @api.model
    def _construction_cost_by_month(self, pids, end, labour=False):
        """What the work cost up to `end` (materials issued less returned,
        direct purchases, subcontract certified and, when `labour`, what the
        timesheets cost), per month: {'YYYY-MM': amount}."""
        money = self._construction_money_by_month(
            pids, False, end.isoformat(), labour)
        cost = {}
        for figures in money.values():
            for key, total in figures.items():
                cost[key] = cost.get(key, 0.0) + total
        return cost

    @api.model
    def _construction_s_curve(self, date_to, earned_by_month, activities, cost,
                     basis='selling'):
        """Planned value, earned value and actual cost, each cumulative from
        the start of the job, at the end of every month of the monthly chart
        (the last one at the status date). Planned is None without a baseline
        programme, earned None without measurements; the actual cost is the
        money that moved, the monthly chart's bars added up from the start."""
        end, months = self._construction_months(date_to)
        result = []
        for month in months:
            key = month.strftime('%Y-%m')
            day = min(month + relativedelta(months=1, days=-1), end)
            earned = (sum(v for k, v in earned_by_month.items() if k <= key)
                      if earned_by_month is not None else None)
            result.append({
                'month': key,
                'label': format_date(self.env, month, date_format='MMM yyyy'),
                'planned': (self._construction_round(
                    self._construction_planned_at(activities, day, basis))
                            if activities else None),
                'earned': self._construction_round(earned) if earned is not None else None,
                'actual': self._construction_round(
                    sum(v for k, v in cost.items() if k <= key)),
            })
        return result

    @api.model
    def _construction_top_materials(self, pids, date_from, date_to, can_budget):
        """The 10 materials with the largest budget on the approved bills
        (quantity worth its standard cost), with what was issued of each."""
        Material = self.env['construction.boq.material']
        groups = Material._read_group(
            [('project_id', 'in', pids), ('state', '=', 'approved')],
            ['product_id'], ['quantity:sum'])
        cost = {p.id: p.standard_price for p, _qty in groups}
        top = sorted(
            groups, key=lambda g: -(g[1] * (cost[g[0].id] or 1.0)))[:10]
        ids = [product.id for product, _qty in top]
        issued = (self._construction_consumption(
            pids, date_from, date_to, 'product_id', 'product_qty:sum')
            if ids else {})
        return [{
            'product_id': product.id,
            'name': product.display_name,
            'uom': product.uom_id.name,
            'budget': qty if can_budget else 0.0,
            'issued': issued.get(product.id, 0.0),
        } for product, qty in top]

    @api.model
    def _construction_over_budget(self, over_domain):
        """Up to 10 items that have cost more than they were priced to, the
        worst first."""
        rows = self.env['construction.boq.cost.report'].search(
            over_domain, order='used_percent desc, boq_line_id', limit=10)
        return [{
            'id': row.boq_line_id.id,
            'code': row.code or '',
            'name': row.boq_line_id.name,
            'project': row.project_id.name,
            'budget': self._construction_round(row.amount_estimated),
            'actual': self._construction_round(row.amount_actual),
            'used_pct': round(row.used_percent, 1),
        } for row in rows]

    @api.model
    def _construction_labour_state(self):
        """'absent' without timesheets or hourly costs, 'denied' when the user
        may not have them, else 'ok'. The hourly cost is HR data: it is for
        users who can read timesheets and either hold the field's groups or
        are project managers. The same right gives what the timesheets cost,
        as totals only. Run as the user, before the
        figures are aggregated as superuser; no figure of one employee is ever
        returned."""
        env = self.env
        Line = env['account.analytic.line']
        if ('employee_id' not in Line._fields
                or 'hr.employee' not in env
                or 'hourly_cost' not in env['hr.employee']._fields):
            return 'absent'
        groups = env['hr.employee']._fields['hourly_cost'].groups
        if not Line.has_access('read') or (
                groups and not env.user.has_groups(groups)
                and not env.user.has_group(GROUP_MANAGER)):
            return 'denied'
        return 'ok'

    @api.model
    def _construction_labour_figures(self, domain, groupby):
        """The timesheet hours of `domain` and what they cost, one grouped
        query for the hours and the cost and one for the overtime hours: a
        list of (group keys, employee, hours, overtime hours, cost). The cost
        is the analytic amount the lines carry (minus it): Odoo prices a
        timesheet at the employee's hourly cost and Construction Attendance adds the
        overtime factor, so this is the figure Project Profitability shows.
        Overtime is what the punches flag (a name ending " - Overtime"). Only
        for the aggregate: the caller never returns a figure of one employee."""
        Line = self.env['account.analytic.line']
        domain = list(domain) + [('employee_id', '!=', False)]
        overtime = [('name', '=like', '% - Overtime')]
        spec = list(groupby) + ['employee_id']
        total = {tuple(row[:-2]): row[-2:] for row in Line._read_group(
            domain, spec, ['unit_amount:sum', 'amount:sum'])}
        extra = {tuple(row[:-1]): row[-1] for row in Line._read_group(
            domain + overtime, spec, ['unit_amount:sum'])}
        return [(key[:-1], key[-1], hours, extra.get(key, 0.0), -amount)
                for key, (hours, amount) in total.items()]

    @api.model
    def _construction_labour_by_month(self, pids, date_from, date_to):
        """What the projects' timesheets between the dates cost, per month
        ({'YYYY-MM': amount}): minus the analytic amount they carry. Every
        month is read the same way; the salary entry charges no project (Construction
        Payroll), so there is nothing else to add. Grouped by month: no figure
        of one employee is read."""
        months = {}
        for month, amount in self.env['account.analytic.line']._read_group(
                [('project_id', 'in', pids), ('employee_id', '!=', False)]
                + self._construction_range('date', date_from, date_to),
                ['date:month'], ['amount:sum']):
            if month:
                key = month.strftime('%Y-%m')
                months[key] = months.get(key, 0.0) - amount
        return months

    @api.model
    def _construction_subcontracts(self, pids):
        """One row per running or finished subcontract of the projects, with
        what was committed, certified, billed and paid, and a last row with
        the totals. A position to date: the date filter does not apply.
        Empty without the subcontract modules (the figures come from them)."""
        env = self.env
        needed = ('amount_committed', 'amount_certified_net', 'amount_billed',
                  'amount_paid', 'amount_to_pay', 'retention_balance',
                  'advance_balance')
        if ('construction.subcontract' not in env
                or any(name not in env['construction.subcontract']._fields
                       for name in needed)):
            return []
        contracts = env['construction.subcontract'].search([
            ('project_id', 'in', pids),
            ('state', 'not in', ('draft', 'cancelled'))], order='name, id')
        if not contracts:
            return []
        keys = ('amount_committed', 'amount_certified_net', 'amount_billed',
                'amount_paid', 'amount_to_pay', 'retention_balance',
                'advance_balance')
        rows = []
        totals = dict.fromkeys(keys, 0.0)
        for contract in contracts:
            row = {'id': contract.id, 'name': contract.name,
                   'partner': contract.partner_id.name or ''}
            for key in keys:
                row[key] = self._construction_round(contract[key])
                totals[key] += contract[key]
            rows.append(row)
        rows.append(dict({key: self._construction_round(value)
                          for key, value in totals.items()},
                         id=False, name=env._("Total"), partner='',
                         is_total=True))
        return rows
