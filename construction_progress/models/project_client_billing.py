# -*- coding: utf-8 -*-
"""What the job bills its client besides the work: the advance, and the
retention once it is released.

The advance. The client pays it up front against a tax invoice, so its VAT is
declared when it is invoiced: Dr the customer, Cr customer advances (a
liability) and Cr output VAT. Each interim certificate then takes a share of
it back, with VAT taken off the same share, never more than what was invoiced
and posted less what the job's live certificates already recovered.

The retention. Each posted certificate holds a share of its work back on the
retention receivable account, net of VAT, so the VAT on it is due when it is
released: Dr the customer, Cr retention receivable and Cr output VAT, never
more than what is held.

Both are read off the job's own documents, every job asked in one query: the
lines on the company's advances and retention accounts of the invoices told
they bill the job, and of the credit notes that reverse them. What the job is
owed or owes counts once it is posted (the advance invoiced, the retention
held); what draws on it counts from the draft (the advance recovered, the
retention released), so two drafts cannot both take the same remainder.
"""
from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import format_amount

ACCOUNT_GROUPS = 'account.group_account_invoice,account.group_account_readonly'

_FIGURES = ('advance_billed', 'advance_invoiced', 'advance_recovered',
            'retention_held', 'retention_released')


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_client_invoice_count = fields.Integer(
        string="Number of Client Documents",
        compute='_compute_construction_client_invoice_count', groups=ACCOUNT_GROUPS,
    )
    construction_advance_to_invoice = fields.Monetary(
        string="Advance to Invoice", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="The contract advance not yet on a live advance invoice, drafts "
             "included.",
    )
    construction_advance_invoiced = fields.Monetary(
        string="Advance Invoiced", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="The advance on posted advance invoices, less posted credit "
             "notes that reverse them. Only this can be recovered.",
    )
    construction_advance_recovered = fields.Monetary(
        string="Advance Recovered", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="What the job's interim certificates took back of the advance, "
             "drafts included, less posted credit notes that reverse them.",
    )
    construction_advance_to_recover = fields.Monetary(
        string="Advance Left", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="Advance invoiced less advance recovered: the most the next "
             "certificate can take back.",
    )
    construction_retention_held = fields.Monetary(
        string="Retention Held", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="What the client held back on the job's posted interim "
             "certificates, less posted credit notes that reverse them.",
    )
    construction_retention_released = fields.Monetary(
        string="Retention Released", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="The retention on the job's release invoices, drafts included, "
             "less posted credit notes that reverse them.",
    )
    construction_retention_to_release = fields.Monetary(
        string="Retention Left", currency_field='currency_id',
        compute='_compute_construction_client_billing', groups=ACCOUNT_GROUPS,
        help="Retention held less retention released: the most a release "
             "invoice can give back.",
    )

    # --- reading the job's documents -----------------------------------------

    def _construction_billing_company(self):
        """The company whose accounts and journals bill the job."""
        self.ensure_one()
        return self.company_id or self.env.company

    def _construction_client_billing_figures(self):
        """The advance and retention figures of each job, by its id, in the
        company's currency, read off the job's documents in one query.

        advance_billed      the advance on live advance invoices, drafts too
        advance_invoiced    the same, posted only
        advance_recovered   what live certificates took back, drafts too
        retention_held      what posted certificates held back
        retention_released  what live release invoices gave back, drafts too

        A posted credit note counts against the document it reverses, so one
        reversed in full counts for nothing; a draft credit note does not
        count yet. A cancelled document never counts.
        """
        figures = {project._origin.id: dict.fromkeys(_FIGURES, 0.0)
                   for project in self}
        projects = self._origin
        if not projects:
            return figures
        companies = {project.id: project._construction_billing_company()
                     for project in projects}
        company_set = self.env['res.company'].union(*companies.values())
        accounts = (company_set.construction_advance_account_id
                    | company_set.construction_retention_account_id)
        if not accounts:
            return figures
        # the figures are the job's, whoever asks: not narrowed by what one
        # user's rules let him see of the journal items
        groups = self.env['account.move.line'].sudo()._read_group(
            [('move_id.construction_project_id', 'in', projects.ids),
             ('move_id.construction_invoice_kind', '!=', False),
             ('account_id', 'in', accounts.ids),
             '|', ('parent_state', '=', 'posted'),
             '&', ('parent_state', '=', 'draft'),
             ('move_id.move_type', '=', 'out_invoice')],
            ['move_id.construction_project_id', 'move_id.construction_invoice_kind',
             'account_id', 'parent_state'],
            ['balance:sum'])
        for project, kind, account, state, balance in groups:
            company = companies[project.id]
            values = figures[project.id]
            posted = state == 'posted'
            if account == company.construction_advance_account_id:
                if kind == 'advance':
                    values['advance_billed'] -= balance
                    if posted:
                        values['advance_invoiced'] -= balance
                elif kind == 'ipc':
                    values['advance_recovered'] += balance
            if account == company.construction_retention_account_id:
                if kind == 'ipc' and posted:
                    values['retention_held'] += balance
                elif kind == 'retention':
                    values['retention_released'] -= balance
        return figures

    def _compute_construction_client_billing(self):
        figures = self._construction_client_billing_figures()
        for project in self:
            values = figures[project._origin.id]
            project.construction_advance_to_invoice = max(
                project.construction_advance_amount - values['advance_billed'], 0.0)
            project.construction_advance_invoiced = values['advance_invoiced']
            project.construction_advance_recovered = values['advance_recovered']
            project.construction_advance_to_recover = (
                values['advance_invoiced'] - values['advance_recovered'])
            project.construction_retention_held = values['retention_held']
            project.construction_retention_released = values['retention_released']
            project.construction_retention_to_release = (
                values['retention_held'] - values['retention_released'])

    def _compute_construction_client_invoice_count(self):
        counts = dict(self.env['account.move']._read_group(
            [('construction_project_id', 'in', self._origin.ids)],
            ['construction_project_id'], ['__count']))
        for project in self:
            project.construction_client_invoice_count = counts.get(project._origin, 0)

    # --- what every client document of the job shares -----------------------

    @api.model
    def _construction_check_client_billing_rights(self, message=None):
        """Only an invoicing user who can read the job bills its client."""
        user = self.env.user
        if not (user.has_group('account.group_account_invoice')
                and user.has_group('construction_project.group_project_reader')):
            raise AccessError(message or self.env._(
                "Only an invoicing user who can read the job raises its "
                "client invoices."))
        self.check_access('read')

    def _construction_client_partner(self):
        """Who is billed: the employer on the project, else its customer."""
        self.ensure_one()
        return self.construction_client_id or self.partner_id

    def _construction_client_journal(self, company):
        """The company's certificate journal, else its first sales journal."""
        journal = company.construction_ipc_journal_id or self.env['account.journal'].search([
            *self.env['account.journal']._check_company_domain(company),
            ('type', '=', 'sale'),
        ], limit=1)
        if not journal:
            raise UserError(self.env._(
                "%s has no sales journal to raise the client invoice in.",
                company.name))
        return journal

    def _construction_client_income_account(self, journal):
        income = journal.default_account_id
        if not income:
            raise UserError(self.env._(
                "The journal %s has no default income account.",
                journal.display_name))
        return income

    def _construction_client_taxes(self, company, account, partner):
        """The taxes Odoo gives a sales line with no product.

        The income account's sales taxes, or else the company's default sales
        tax, mapped by the client's fiscal position: the rule of Odoo's own
        quick encoding of an invoice. Every client document of the job takes
        them, so the advance and the retention are taxed as the work is.
        """
        taxes = account.tax_ids.filtered(lambda tax: tax.type_tax_use == 'sale')
        if not taxes:
            taxes = company.account_sale_tax_id
        taxes = taxes._filter_taxes_by_company(company)
        fiscal_position = self.env['account.fiscal.position'].with_company(
            company)._get_fiscal_position(partner)
        return fiscal_position.map_tax(taxes) if fiscal_position else taxes

    def _construction_create_client_document(self, kind, account, amount, name):
        """A draft client invoice of the job: one line, on the given account,
        taxed as the certificates' work is, with no analytic account - it is
        neither revenue nor cost of the job."""
        self.ensure_one()
        company = self._construction_billing_company()
        partner = self._construction_client_partner()
        if not partner:
            raise UserError(self.env._(
                "%s names no employer and no customer to invoice.",
                self.display_name))
        journal = self._construction_client_journal(company)
        income = self._construction_client_income_account(journal)
        taxes = self._construction_client_taxes(company, income, partner)
        move = self.env['account.move'].with_company(company).with_context(
            mail_create_nolog=True).create({
                'move_type': 'out_invoice',
                'partner_id': partner.id,
                'company_id': company.id,
                'journal_id': journal.id,
                'currency_id': company.currency_id.id,
                'invoice_origin': self.display_name,
                'construction_project_id': self.id,
                'construction_invoice_kind': kind,
                'invoice_line_ids': [Command.create({
                    'name': name,
                    'quantity': 1.0,
                    'price_unit': amount,
                    'account_id': account.id,
                    'tax_ids': [Command.set(taxes.ids)],
                    'analytic_distribution': False,
                })],
            })
        move.message_post_with_source(
            'mail.message_origin_link',
            render_values={'self': move, 'origin': self},
            subtype_xmlid='mail.mt_note',
        )
        return move

    # --- the advance --------------------------------------------------------

    def action_create_construction_advance_invoice(self):
        """A draft tax invoice of the contract advance not yet invoiced."""
        self._construction_check_client_billing_rights()
        figures = self._construction_client_billing_figures()
        moves = self.env['account.move']
        for project in self:
            company = project._construction_billing_company()
            currency = company.currency_id
            account = company.construction_advance_account_id
            if not account:
                raise UserError(self.env._(
                    "%(company)s has no customer advances account. Set it in "
                    "the Invoicing settings before invoicing the advance of "
                    "%(project)s.",
                    company=company.name, project=project.display_name))
            advance = currency.round(project.construction_advance_amount)
            if currency.compare_amounts(advance, 0.0) <= 0:
                raise UserError(self.env._(
                    "%s has no contract advance to invoice. Set the advance "
                    "on the project first.", project.display_name))
            to_bill = currency.round(
                advance - figures[project.id]['advance_billed'])
            if currency.compare_amounts(to_bill, 0.0) <= 0:
                live = self.env['account.move'].search([
                    ('construction_project_id', '=', project.id),
                    ('construction_invoice_kind', '=', 'advance'),
                    ('move_type', '=', 'out_invoice'),
                    ('state', '!=', 'cancel'),
                ])._construction_live()
                raise UserError(self.env._(
                    "The advance of %(project)s, %(amount)s, is already "
                    "invoiced: %(invoices)s. Cancel that invoice, or reverse "
                    "it with a credit note, to invoice it again.",
                    project=project.display_name,
                    amount=format_amount(self.env, advance, currency),
                    invoices=", ".join(live.mapped('display_name'))))
            moves |= project._construction_create_client_document(
                'advance', account, to_bill, self.env._(
                    "Advance payment on %(project)s: %(amount)s of the "
                    "contract advance of %(advance)s",
                    project=project.display_name,
                    amount=format_amount(self.env, to_bill, currency),
                    advance=format_amount(self.env, advance, currency)))
        return moves._get_records_action(name=self.env._("Advance Invoices"))

    # --- the retention ------------------------------------------------------

    def action_open_construction_retention_release(self):
        self.ensure_one()
        self._construction_check_client_billing_rights()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Release Retention of %s", self.display_name),
            'res_model': 'construction.retention.release',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    def _construction_create_retention_release(self, amount):
        """A draft tax invoice releasing that much of the retention held."""
        self.ensure_one()
        self._construction_check_client_billing_rights()
        company = self._construction_billing_company()
        currency = company.currency_id
        account = company.construction_retention_account_id
        if not account:
            raise UserError(self.env._(
                "%(company)s has no retention receivable account. Set it in "
                "the Invoicing settings before releasing the retention of "
                "%(project)s.",
                company=company.name, project=self.display_name))
        completion = self.construction_date_practical_completion
        if (not completion
                or completion > fields.Date.context_today(self)):
            raise UserError(self.env._(
                "Retention is released from practical completion on: set "
                "the practical completion date first, and release it on or "
                "after that day."))
        values = self._construction_client_billing_figures()[self.id]
        left = currency.round(
            values['retention_held'] - values['retention_released'])
        amount = currency.round(amount)
        if currency.compare_amounts(amount, 0.0) <= 0:
            raise UserError(self.env._(
                "Release a positive amount of retention."))
        if currency.compare_amounts(amount, left) > 0:
            raise UserError(self.env._(
                "%(project)s holds %(left)s of retention not yet released on "
                "its posted certificates; %(amount)s cannot be released.",
                project=self.display_name,
                left=format_amount(self.env, left, currency),
                amount=format_amount(self.env, amount, currency)))
        return self._construction_create_client_document(
            'retention', account, amount, self.env._(
                "Release of retention held on %(project)s: %(amount)s",
                project=self.display_name,
                amount=format_amount(self.env, amount, currency)))

    def _construction_close_blockers(self):
        """What the client side of the job still has open: retention to
        release, advance to recover, draft client invoices and draft revenue
        accrual entries. Counted as superuser, as the close-out checks are."""
        reasons = super()._construction_close_blockers()
        project = self.sudo()
        currency = project._construction_billing_company().currency_id
        values = project._construction_client_billing_figures()[project.id]
        retention = currency.round(
            values['retention_held'] - values['retention_released'])
        if currency.compare_amounts(retention, 0.0) > 0:
            reasons.append(self.env._(
                "retention of %s left to release",
                format_amount(self.env, retention, currency)))
        advance = currency.round(
            values['advance_invoiced'] - values['advance_recovered'])
        if currency.compare_amounts(advance, 0.0) > 0:
            reasons.append(self.env._(
                "advance of %s left to recover",
                format_amount(self.env, advance, currency)))
        Move = self.env['account.move'].sudo()
        count = Move.search_count([
            ('construction_project_id', '=', self.id),
            ('move_type', '=', 'out_invoice'),
            ('state', '=', 'draft'),
        ])
        if count:
            reasons.append(self.env._(
                "%s draft client invoice(s)", count))
        if project.account_id:
            lines = self.env['account.move.line'].sudo().search([
                ('move_id.construction_accrual_role', 'in', ('accrual', 'reversal')),
                ('move_id.state', '=', 'draft'),
                ('analytic_distribution', 'in', project.account_id.ids),
            ])
            count = len(lines.move_id)
            if count:
                reasons.append(self.env._(
                    "%s draft revenue accrual entry(ies)", count))
        return reasons

    # --- the documents ------------------------------------------------------

    def action_open_construction_client_invoices(self):
        self.ensure_one()
        return self.env['account.move'].search(
            [('construction_project_id', '=', self.id)])._get_records_action(
            name=self.env._("Client Invoices of %s", self.display_name),
            context={'default_move_type': 'out_invoice'})
