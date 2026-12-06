# -*- coding: utf-8 -*-
"""The client interim payment certificate, raised from an approved measurement.

An approved measurement says what the job earned between two dates at bill
rates. The client pays that less what the contract lets him hold back: the
retention, kept until the job is handed over, and his advance, drawn back a
share at a time. So the invoice is three lines, and nobody types any of them:

    the work            the period's value, on the sales journal's income
                        account, against the project's analytic account
    less retention      the project's retention % of it, on the company's
                        retention receivable account
    less the advance    the project's advance recovery % of it, on the
                        company's customer advances account, never more than
                        the advance left to recover

VAT. The work line takes the taxes Odoo itself would give a sales line with no
product - the income account's sales taxes, or else the company's default sales
tax - mapped by the client's fiscal position. The two deductions carry the same
taxes, so VAT is charged on what the certificate bills, the work less what came
off it: the advance was taxed when it was invoiced, and the retention is taxed
when it is released, so neither is taxed twice. It is the rule the company's
own subcontract bills already follow, read from the other side.

The advance left to recover is the advance invoiced to the client and posted,
less what the job's live certificates already took back. A draft certificate
counts as live there: two drafts raised side by side cannot both take the same
remainder, and cancelling a draft gives its share back. Nothing is recovered of
an advance that was never invoiced, so its VAT is never taken off twice.

The invoice is left in draft for the accountant. One live invoice per
measurement: a second is refused until the first is cancelled or reversed by a
credit note, and a measurement with a live invoice cannot be reopened.
"""
from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount, format_date


def _percent(value):
    """10.0 as 10, 7.5 as 7.5: a contract percentage as it is written."""
    return '%g' % value


class ConstructionProgressPeriod(models.Model):
    _inherit = 'construction.progress.period'

    invoice_ids = fields.One2many(
        'account.move', 'construction_progress_period_id', string="Client Invoices",
        groups='account.group_account_invoice,account.group_account_readonly',
    )
    invoice_count = fields.Integer(
        string="Number of Client Invoices", compute='_compute_invoice_count',
        groups='account.group_account_invoice,account.group_account_readonly',
    )
    is_invoiced = fields.Boolean(
        string="Invoiced", compute='_compute_invoice_count',
        groups='account.group_account_invoice,account.group_account_readonly',
        help="A client invoice that is neither cancelled nor reversed by a "
             "posted credit note bills this measurement.",
    )

    @api.depends('invoice_ids.state', 'invoice_ids.amount_total',
                 'invoice_ids.reversal_move_ids.state')
    def _compute_invoice_count(self):
        for period in self:
            period.invoice_count = len(period.invoice_ids)
            period.is_invoiced = bool(period._live_invoices())

    def _live_invoices(self):
        """The invoices that still bill this measurement: all but the
        cancelled ones and those a posted credit note reversed."""
        return self.sudo().invoice_ids.filtered(
            lambda move: move.move_type == 'out_invoice'
        )._construction_live().sudo(False)

    def action_reset_to_draft(self):
        invoiced = self.filtered(lambda period: period._live_invoices())
        if invoiced:
            raise UserError(self.env._(
                "%s has a client invoice. Cancel the invoice, or reverse it "
                "with a credit note, before reopening the measurement it "
                "bills.",
                ", ".join(invoiced.mapped('display_name'))))
        return super().action_reset_to_draft()

    # --- the invoice --------------------------------------------------------

    def _construction_client(self):
        """Who is billed: the employer on the project, else its customer."""
        self.ensure_one()
        return self.project_id._construction_client_partner()

    def _construction_ipc_journal(self):
        self.ensure_one()
        return self.project_id._construction_client_journal(self.company_id)

    def _construction_ipc_taxes(self, account, partner):
        """The taxes Odoo gives a sales line with no product."""
        self.ensure_one()
        return self.project_id._construction_client_taxes(
            self.company_id, account, partner)

    def _construction_advance_left(self, currency):
        """The advance this certificate may still take back, in its currency:
        the advance invoiced and posted, less what live certificates of the
        job (drafts included) already recovered."""
        self.ensure_one()
        company = self.company_id
        project = self.project_id
        figures = project._construction_client_billing_figures()[project.id]
        left = figures['advance_invoiced'] - figures['advance_recovered']
        if currency != company.currency_id:
            left = company.currency_id._convert(
                left, currency, company,
                self.date_to or fields.Date.context_today(self))
        return max(currency.round(left), 0.0)

    # The one place each share is worked out: the invoice and the printed
    # certificate both take them from here, so the print says what the invoice
    # of the same sheet will bill.
    def _construction_ipc_retention(self, amount):
        """The project's retention share of a certificate of `amount`."""
        self.ensure_one()
        return self.currency_id.round(
            amount * self.project_id.construction_retention_percent / 100.0)

    def _construction_ipc_recovery_share(self, amount):
        """The project's advance recovery share of a certificate of `amount`,
        before it is capped at the advance left to recover."""
        self.ensure_one()
        return self.currency_id.round(
            amount * self.project_id.construction_advance_recovery_percent / 100.0)

    def _construction_ipc_lines(self, journal, partner):
        """The three lines: the work, and what the contract holds back."""
        self.ensure_one()
        company, project, currency = (
            self.company_id, self.project_id, self.currency_id)
        income = project._construction_client_income_account(journal)
        taxes = self._construction_ipc_taxes(income, partner)
        amount = currency.round(self.amount_period)
        retention = self._construction_ipc_retention(amount)
        recovery = self._construction_ipc_recovery_share(amount)
        values = [{
            'name': self.env._(
                "Work executed from %(start)s to %(end)s, measurement "
                "No. %(number)s (%(sheet)s), %(project)s",
                start=format_date(self.env, self.date_from),
                end=format_date(self.env, self.date_to),
                number=self.sequence_no, sheet=self.name,
                project=project.display_name),
            'quantity': 1.0,
            'price_unit': amount,
            'account_id': income.id,
            'tax_ids': [Command.set(taxes.ids)],
            'analytic_distribution': (
                {str(project.account_id.id): 100.0}
                if project.account_id else False),
        }]
        if not currency.is_zero(retention):
            account = company.construction_retention_account_id
            if not account:
                raise UserError(self.env._(
                    "%(project)s holds %(percent)s%% retention and %(company)s "
                    "has no retention receivable account. Set it in the "
                    "Invoicing settings before raising the invoice.",
                    project=project.display_name,
                    percent=_percent(project.construction_retention_percent),
                    company=company.name))
            values.append({
                'name': self.env._(
                    "Less retention %(percent)s%% of %(amount)s - %(sheet)s",
                    percent=_percent(project.construction_retention_percent),
                    amount=format_amount(self.env, amount, currency),
                    sheet=self.name),
                'quantity': 1.0,
                'price_unit': -retention,
                'account_id': account.id,
                'tax_ids': [Command.set(taxes.ids)],
                'analytic_distribution': False,
            })
        if not currency.is_zero(recovery):
            account = company.construction_advance_account_id
            if not account:
                raise UserError(self.env._(
                    "%(project)s recovers %(percent)s%% of the advance and "
                    "%(company)s has no customer advances account. Set it in "
                    "the Invoicing settings before raising the invoice.",
                    project=project.display_name,
                    percent=_percent(project.construction_advance_recovery_percent),
                    company=company.name))
            left = self._construction_advance_left(currency)
            if currency.compare_amounts(recovery, left) <= 0:
                name = self.env._(
                    "Less advance recovery %(percent)s%% of %(amount)s - "
                    "%(sheet)s",
                    percent=_percent(project.construction_advance_recovery_percent),
                    amount=format_amount(self.env, amount, currency),
                    sheet=self.name)
            else:
                name = self.env._(
                    "Less advance recovery %(percent)s%% of %(amount)s "
                    "(%(full)s), capped at the advance left to recover: "
                    "%(left)s, the advance invoiced less what earlier "
                    "certificates recovered - %(sheet)s",
                    percent=_percent(project.construction_advance_recovery_percent),
                    amount=format_amount(self.env, amount, currency),
                    full=format_amount(self.env, recovery, currency),
                    left=format_amount(self.env, left, currency),
                    sheet=self.name)
                recovery = left
            # nothing left to recover, or no advance invoiced: no line at all
            if not currency.is_zero(recovery):
                values.append({
                    'name': name,
                    'quantity': 1.0,
                    'price_unit': -recovery,
                    'account_id': account.id,
                    'tax_ids': [Command.set(taxes.ids)],
                    'analytic_distribution': False,
                })
        return values

    def action_create_client_invoice(self):
        """A draft client invoice for each approved measurement in hand."""
        self.env['project.project']._construction_check_client_billing_rights(
            self.env._("Only an invoicing user can raise a client invoice "
                       "from a measurement."))
        moves = self.env['account.move']
        for period in self:
            if period.is_opening:
                raise UserError(self.env._(
                    "%s is the opening measurement: its work was billed "
                    "outside Odoo and is never invoiced here.",
                    period.display_name))
            if period.state != 'approved':
                raise UserError(self.env._(
                    "%s is not approved. Only an approved measurement is "
                    "invoiced to the client.", period.display_name))
            live = period._live_invoices()
            if live:
                raise UserError(self.env._(
                    "%(sheet)s is already invoiced: %(invoices)s. Cancel that "
                    "invoice, or reverse it with a credit note, to invoice "
                    "the measurement again.",
                    sheet=period.display_name,
                    invoices=", ".join(live.mapped('display_name'))))
            if period.currency_id.is_zero(period.amount_period):
                raise UserError(self.env._(
                    "%s is worth nothing at bill rates; there is nothing to "
                    "invoice.", period.display_name))
            partner = period._construction_client()
            if not partner:
                raise UserError(self.env._(
                    "%s names no employer and no customer to invoice.",
                    period.project_id.display_name))
            journal = period._construction_ipc_journal()
            # one at a time: each certificate's advance recovery is capped by
            # what the ones raised before it, drafts included, already took
            move = self.env['account.move'].with_company(
                period.company_id).with_context(
                mail_create_nolog=True).create({
                    'move_type': 'out_invoice',
                    'partner_id': partner.id,
                    'company_id': period.company_id.id,
                    'journal_id': journal.id,
                    'currency_id': period.currency_id.id,
                    'invoice_origin': period.name,
                    'construction_progress_period_id': period.id,
                    'construction_project_id': period.project_id.id,
                    'construction_invoice_kind': 'ipc',
                    'invoice_line_ids': [
                        Command.create(vals)
                        for vals in period._construction_ipc_lines(journal, partner)],
                })
            move.message_post_with_source(
                'mail.message_origin_link',
                render_values={'self': move, 'origin': period},
                subtype_xmlid='mail.mt_note',
            )
            moves |= move
        return moves._get_records_action(name=self.env._("Client Invoices"))

    def action_open_client_invoices(self):
        self.ensure_one()
        return self.invoice_ids._get_records_action(
            name=self.env._("Client Invoices of %s", self.display_name),
            context={'default_move_type': 'out_invoice'})
