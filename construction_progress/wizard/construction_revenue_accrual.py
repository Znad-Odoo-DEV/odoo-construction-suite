# -*- coding: utf-8 -*-
"""Month-end revenue accrual of the construction jobs (IFRS 15).

A construction contract earns its revenue as the work is done, measured by the
output it delivers: the approved measurements at the bill's rates. It is billed
when a certificate is raised and posted. At a month end the two seldom agree:

    work done to date       the approved measurements ending on or before the
                            date, at the rates each of them froze
    work billed to date     the work lines (income) of the job's posted
                            interim certificates dated on or before the date,
                            less the posted credit notes that reverse them,
                            plus what the job's approved opening measurement
                            says was billed outside Odoo

    done more than billed   a contract asset:     Dr Contract Asset, Cr Revenue
    billed more than done   a contract liability: Dr Revenue, Cr Contract
                            Liability

The retention and the advance are not revenue - one is a receivable the
certificate already holds, the other a liability its recoveries draw down - so
neither enters the comparison.

One draft entry for every job of the run, each revenue line on its job's
analytic account, and its reversal, a second draft entry on the first day of
the next month: each month starts again from what is billed and is accrued at
its end from the whole job, so nothing is carried forward by hand. Nothing is
posted here; the accountant reviews both and posts them. One live accrual per
company and month end: a second is refused until the first is cancelled.

The opening measurement is the work done before client billing started in
Odoo. It counts as work done like any approved measurement, and the figure
typed on it, Billed Before Odoo, counts as billed from its end date, so the
contract asset or liability is only the real difference.

Billed is read on the entries' accounting date, the date the revenue stands in
the ledger at, which is the invoice date unless a lock date moved it.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount, format_date

ACCRUAL_GROUPS = ('account.group_account_user', 'account.group_account_manager')
INCOME_TYPES = ('income', 'income_other')


class ConstructionRevenueAccrual(models.TransientModel):
    _name = 'construction.revenue.accrual'
    _description = "Month-end Revenue Accrual"
    _check_company_auto = True

    def _default_date(self):
        """The last day of the month before this one."""
        return fields.Date.context_today(self).replace(day=1) - timedelta(days=1)

    def _default_project_ids(self):
        return self._construction_accrual_projects(self.env.company)

    company_id = fields.Many2one(
        'res.company', string="Company", required=True, readonly=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date(
        string="Accrual Date", required=True, default=_default_date,
        help="The month end the revenue is accrued at: the work approved and "
             "billed up to and including this day.",
    )
    reversal_date = fields.Date(
        string="Reversal Date", compute='_compute_reversal_date',
        help="The first day of the next month, the date of the draft entry "
             "that reverses the accrual.",
    )
    journal_id = fields.Many2one(
        'account.journal', string="Journal", compute='_compute_journal_id',
        help="The company's revenue accrual journal, set in the Invoicing "
             "settings; the accrual is refused until it is set.",
    )
    project_ids = fields.Many2many(
        'project.project', string="Projects", check_company=True,
        default=_default_project_ids,
        domain="[('is_construction', '=', True), "
               "('company_id', '=', company_id)]",
        help="The construction jobs to accrue. By default every job of the "
             "company with an approved measurement.",
    )
    summary_html = fields.Html(
        string="Work Done Against Work Billed", sanitize=False,
        compute='_compute_summary_html',
    )

    # --- who and which jobs --------------------------------------------------

    @api.model
    def _construction_check_accrual_rights(self):
        """The accountant: full accounting features, or its administrator."""
        user = self.env.user
        if not any(user.has_group(group) for group in ACCRUAL_GROUPS):
            raise AccessError(self.env._(
                "Only an accountant can make the month-end revenue accrual."))

    @api.model
    def _construction_accrual_projects(self, company):
        """The company's construction jobs with an approved measurement,
        among those the user can read."""
        # the measurements are counted above the accountant's rights: he may
        # not have the progress applications
        groups = self.env['construction.progress.period'].sudo()._read_group(
            [('company_id', '=', company.id), ('state', '=', 'approved'),
             ('project_id.is_construction', '=', True)],
            ['project_id'])
        return self.env['project.project'].search(
            [('id', 'in', [project.id for (project,) in groups])])

    @api.model_create_multi
    def create(self, vals_list):
        self._construction_check_accrual_rights()
        return super().create(vals_list)

    @api.depends('date')
    def _compute_reversal_date(self):
        for wizard in self:
            wizard.reversal_date = (
                wizard.date + relativedelta(months=1, day=1)
                if wizard.date else False)

    @api.depends('company_id')
    def _compute_journal_id(self):
        for wizard in self:
            wizard.journal_id = wizard.company_id._construction_accrual_journal(
                raise_if_missing=False)

    # --- the figures ----------------------------------------------------------

    def _construction_accrual_figures(self):
        """Work done, work billed and the difference to accrue for each job
        of the run, in the company's currency, by project id."""
        self.ensure_one()
        company, currency, day = self.company_id, self.currency_id, self.date
        projects = self.project_ids._origin
        figures = {project.id: {'earned': 0.0, 'billed': 0.0, 'difference': 0.0}
                   for project in projects}
        if not projects or not day:
            return figures
        # the work done: one query for the run, above the accountant's rights
        # on the measurements; only the totals leave
        for project, sheet_currency, amount in self.env[
                'construction.progress.period'].sudo()._read_group(
                [('project_id', 'in', projects.ids),
                 ('company_id', '=', company.id),
                 ('state', '=', 'approved'),
                 ('date_to', '<=', day)],
                ['project_id', 'currency_id'], ['amount_period:sum']):
            if sheet_currency != currency:
                amount = sheet_currency._convert(amount, currency, company, day)
            figures[project.id]['earned'] += amount
        # the work billed: the certificates' income lines in the ledger, one
        # query; a posted credit note of a certificate carries its kind and
        # job, so it takes back what it reverses
        for project, balance in self.env['account.move.line']._read_group(
                [('company_id', '=', company.id),
                 ('move_id.construction_project_id', 'in', projects.ids),
                 ('move_id.construction_invoice_kind', '=', 'ipc'),
                 ('parent_state', '=', 'posted'),
                 ('display_type', '=', 'product'),
                 ('account_id.account_type', 'in', INCOME_TYPES),
                 ('date', '<=', day)],
                ['move_id.construction_project_id'], ['balance:sum']):
            figures[project.id]['billed'] -= balance
        # what was billed outside Odoo before the certificates began: the
        # opening measurement's figure, once its date has come
        for project, sheet_currency, amount in self.env[
                'construction.progress.period'].sudo()._read_group(
                [('project_id', 'in', projects.ids),
                 ('company_id', '=', company.id),
                 ('state', '=', 'approved'),
                 ('is_opening', '=', True),
                 ('date_to', '<=', day)],
                ['project_id', 'currency_id'],
                ['opening_billed_amount:sum']):
            if sheet_currency != currency:
                amount = sheet_currency._convert(amount, currency, company, day)
            figures[project.id]['billed'] += amount
        for values in figures.values():
            values['earned'] = currency.round(values['earned'])
            values['billed'] = currency.round(values['billed'])
            values['difference'] = currency.round(
                values['earned'] - values['billed'])
        return figures

    def _construction_money(self, amount):
        return format_amount(self.env, amount, self.currency_id)

    @api.depends('date', 'project_ids', 'company_id')
    def _compute_summary_html(self):
        for wizard in self:
            figures = wizard._construction_accrual_figures()
            if not figures:
                wizard.summary_html = Markup('<p class="text-muted">%s</p>') % (
                    self.env._("Choose the projects to accrue."))
                continue
            currency = wizard.currency_id
            labels = [self.env._("Project"), self.env._("Work Done to Date"),
                      self.env._("Work Billed to Date"),
                      self.env._("To Accrue"), self.env._("Booked as")]
            head = Markup(
                '<th class="text-start">%s</th><th class="text-end">%s</th>'
                '<th class="text-end">%s</th><th class="text-end">%s</th>'
                '<th class="text-start">%s</th>') % tuple(labels)
            body = Markup('')
            for project in wizard.project_ids._origin:
                values = figures[project.id]
                difference = values['difference']
                if currency.is_zero(difference):
                    booked = self.env._("Nothing to accrue")
                elif difference > 0:
                    booked = self.env._("Contract asset")
                else:
                    booked = self.env._("Contract liability")
                body += Markup(
                    '<tr><td class="text-start">%s</td>'
                    '<td class="text-end">%s</td><td class="text-end">%s</td>'
                    '<td class="text-end">%s</td><td class="text-start">%s</td>'
                    '</tr>') % (
                    project.display_name, wizard._construction_money(values['earned']),
                    wizard._construction_money(values['billed']),
                    wizard._construction_money(difference), booked)
            wizard.summary_html = Markup(
                '<table class="table table-sm o_construction_accrual_summary">'
                '<thead><tr>%s</tr></thead><tbody>%s</tbody></table>') % (
                head, body)

    # --- the entries ----------------------------------------------------------

    def _construction_accrual_line_values(self, project, difference, accounts, day):
        """The two lines of one job: the contract asset or liability, and
        the revenue on the job's analytic account."""
        asset, liability, revenue = accounts
        partner = project._construction_client_partner()
        names = {'project': project.display_name, 'date': day}
        revenue_line = {
            'account_id': revenue.id,
            'partner_id': partner.id,
            'balance': -difference,
            'analytic_distribution': (
                {str(project.account_id.id): 100.0}
                if project.account_id else False),
        }
        if difference > 0:
            revenue_line['name'] = self.env._(
                "Revenue earned not yet billed on %(project)s to %(date)s "
                "(IFRS 15)", **names)
            other = {
                'account_id': asset.id,
                'name': self.env._(
                    "Contract asset: work done not yet billed on %(project)s "
                    "to %(date)s", **names),
            }
        else:
            revenue_line['name'] = self.env._(
                "Revenue billed ahead of the work done on %(project)s to "
                "%(date)s (IFRS 15)", **names)
            other = {
                'account_id': liability.id,
                'name': self.env._(
                    "Contract liability: work billed ahead of the work done "
                    "on %(project)s to %(date)s", **names),
            }
        other.update({'partner_id': partner.id, 'balance': difference})
        return [other, revenue_line]

    def action_create_entries(self):
        """The draft accrual at the date and its draft reversal."""
        self.ensure_one()
        self._construction_check_accrual_rights()
        company = self.company_id
        if company not in self.env.user.company_ids:
            raise AccessError(self.env._(
                "You cannot accrue the revenue of %s.", company.name))
        asset = company.construction_contract_asset_account_id
        liability = company.construction_contract_liability_account_id
        if not asset or not liability:
            raise UserError(self.env._(
                "%s needs both a contract asset and a contract liability "
                "account. Set them in the Invoicing settings, under Month-end "
                "Revenue Accrual, before accruing revenue.", company.name))
        journal = company._construction_accrual_journal()
        if not self.project_ids:
            raise UserError(self.env._("Choose the projects to accrue."))
        day = format_date(self.env, self.date)
        live = self.env['account.move'].search([
            ('company_id', '=', company.id),
            ('construction_accrual_role', '=', 'accrual'),
            ('construction_accrual_date', '=', self.date),
            ('state', '!=', 'cancel'),
        ], limit=1)
        if live:
            raise UserError(self.env._(
                "The revenue of %(company)s is already accrued to %(date)s: "
                "%(entry)s. Cancel or delete that entry, and its reversal, to "
                "accrue again.",
                company=company.name, date=day, entry=live.display_name))
        Project = self.env['project.project']
        revenue = Project._construction_client_income_account(
            Project._construction_client_journal(company))
        figures = self._construction_accrual_figures()
        currency = self.currency_id
        lines = []
        for project in self.project_ids._origin:
            difference = figures[project.id]['difference']
            if not currency.is_zero(difference):
                lines += self._construction_accrual_line_values(
                    project, difference, (asset, liability, revenue), day)
        if not lines:
            raise UserError(self.env._(
                "Nothing to accrue to %s: on every project chosen the work "
                "done equals the work billed.", day))
        move = self.env['account.move'].with_company(company).with_context(
            mail_create_nolog=True).create({
                'move_type': 'entry',
                'company_id': company.id,
                'journal_id': journal.id,
                'date': self.date,
                'ref': self.env._(
                    "Month-end revenue accrual to %s (IFRS 15)", day),
                'construction_accrual_role': 'accrual',
                'construction_accrual_date': self.date,
                'line_ids': [Command.create(values) for values in lines],
            })
        reversal = move._reverse_moves([{
            'date': self.reversal_date,
            'ref': self.env._(
                "Reversal of the month-end revenue accrual to %s", day),
            'construction_accrual_role': 'reversal',
            'construction_accrual_date': self.date,
        }])
        return (move | reversal)._get_records_action(
            name=self.env._("Revenue Accrual to %s", day))
