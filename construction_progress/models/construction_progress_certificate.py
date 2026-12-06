# -*- coding: utf-8 -*-
"""What the printed Interim Payment Certificate of a measurement says.

The certificate is what the employer and his consultant sign, so it has to say
what the invoice of the same period bills, to the fils. Its figures are read
off the job's own client invoices wherever there is one, and worked out with
the invoice's own rules where there is none yet:

    a sheet with a live invoice     the invoice's lines: the work, the
                                    retention and the advance recovery, its
                                    untaxed amount, its VAT and its total
    a sheet with none               the sheet's value at its frozen rates, the
                                    project's retention and recovery shares,
                                    the recovery capped at the advance left,
                                    and the VAT worked out by Odoo's own tax
                                    engine on the same three lines

Earlier approved sheets with no invoice yet take their recovery from the
advance left in the order the work was done, so a certificate printed before
its predecessors are invoiced still reads as if they were, in turn.

The amounts are the job's, whoever prints: the invoices are read above the
printing user's rights (a site engineer may not open an invoice), and only the
figures leave.
"""
from odoo import models
from odoo.tools import format_date, formatLang


class ConstructionProgressPeriod(models.Model):
    _inherit = 'construction.progress.period'

    def _construction_ipc_totals(self, amounts, taxes, partner):
        """Untaxed amount, VAT and total of certificate lines of these
        amounts, all taxed alike: Odoo's own tax engine and rounding, so the
        figure is the one the invoice of the same lines comes to."""
        self.ensure_one()
        AccountTax = self.env['account.tax']
        company, currency = self.company_id, self.currency_id
        base_lines = [
            AccountTax._prepare_base_line_for_taxes_computation(
                None, id=index + 1, price_unit=amount, quantity=1.0,
                tax_ids=taxes, currency_id=currency, partner_id=partner)
            for index, amount in enumerate(amounts)
            if not currency.is_zero(amount)
        ]
        AccountTax._add_tax_details_in_base_lines(base_lines, company)
        AccountTax._round_base_lines_tax_details(base_lines, company)
        totals = AccountTax._get_tax_totals_summary(
            base_lines=base_lines, currency=currency, company=company)
        return (totals['base_amount_currency'], totals['tax_amount_currency'],
                totals['total_amount_currency'])

    def _construction_certificate_invoice_figures(self, move):
        """The work, retention, advance recovery and untaxed amount an IPC
        invoice of this sheet bills, in the sheet's currency."""
        self.ensure_one()
        company = self.company_id
        lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type == 'product')
        retention_lines = lines.filtered(
            lambda line: line.account_id == company.construction_retention_account_id)
        recovery_lines = lines.filtered(
            lambda line: line.account_id == company.construction_advance_account_id)
        figures = {
            'work': sum((lines - retention_lines - recovery_lines).mapped(
                'price_subtotal')),
            'retention': -sum(retention_lines.mapped('price_subtotal')),
            'recovery': -sum(recovery_lines.mapped('price_subtotal')),
            'net': move.amount_untaxed,
            'tax': move.amount_tax,
            'total': move.amount_total,
        }
        if move.currency_id != self.currency_id:
            figures = {
                key: move.currency_id._convert(
                    value, self.currency_id, company,
                    move.invoice_date or self.date_to)
                for key, value in figures.items()}
        return figures

    def _construction_certificate_figures(self):
        """Every figure of the certificate's summary, previously, this period
        and to date, with the VAT and the total due of this certificate.

        Previously is every approved measurement of the job that ends before
        this one, the same sheets the Previously column of the sheet adds up.
        """
        self.ensure_one()
        currency, company = self.currency_id, self.company_id
        earlier = self.search([
            ('project_id', '=', self.project_id.id),
            ('state', '=', 'approved'),
            ('date_to', '<', self.date_to),
            ('id', '!=', self.id),
        ], order='date_to, id')
        # one question for every sheet of the certificate, above the user's
        # rights: the figures are the job's, the documents are not shown
        invoices = self.env['account.move'].sudo().search([
            ('construction_progress_period_id', 'in', (earlier | self).ids),
            ('move_type', '=', 'out_invoice'),
            ('state', '!=', 'cancel'),
        ])._construction_live()
        by_sheet = invoices.grouped('construction_progress_period_id')
        left = self._construction_advance_left(currency)

        def computed(sheet):
            """A sheet with no invoice, by the rules of Create Client Invoice:
            the recovery takes what is left of the advance, in turn."""
            nonlocal left
            amount = sheet.currency_id.round(sheet.amount_period)
            if sheet.currency_id != currency:
                amount = currency.round(sheet.currency_id._convert(
                    amount, currency, company, sheet.date_to))
            retention = sheet._construction_ipc_retention(amount)
            share = sheet._construction_ipc_recovery_share(amount)
            recovery = (share if currency.compare_amounts(share, left) <= 0
                        else left)
            left = max(currency.round(left - recovery), 0.0)
            return {'work': amount, 'retention': retention,
                    'recovery': recovery,
                    'net': amount - retention - recovery}

        keys = ('work', 'retention', 'recovery', 'net')
        previous = dict.fromkeys(keys, 0.0)
        for sheet in earlier:
            move = by_sheet.get(sheet)
            values = (sheet._construction_certificate_invoice_figures(move[:1]) if move
                      else computed(sheet))
            for key in keys:
                previous[key] += values[key]

        move = by_sheet.get(self, self.env['account.move'])[:1]
        if move:
            this = self._construction_certificate_invoice_figures(move)
        else:
            this = computed(self)
            # the journal and its taxes are read above the user's rights, as
            # the invoices are: a site engineer prints the certificate too
            sheet = self.sudo()
            partner = sheet._construction_client()
            income = sheet.project_id._construction_client_income_account(
                sheet._construction_ipc_journal())
            taxes = sheet._construction_ipc_taxes(income, partner)
            this['net'], this['tax'], this['total'] = sheet._construction_ipc_totals(
                [this['work'], -this['retention'], -this['recovery']],
                taxes, partner)

        project = self.project_id
        figures = {
            'currency': currency,
            'period': '%s - %s' % (format_date(self.env, self.date_from),
                                   format_date(self.env, self.date_to)),
            'complete': '%s %%' % formatLang(
                self.env, self.percent_complete, digits=1),
            'retention_percent': (
                '(%g %%)' % project.construction_retention_percent
                if project.construction_retention_percent else ''),
            'recovery_percent': (
                '(%g %%)' % project.construction_advance_recovery_percent
                if project.construction_advance_recovery_percent else ''),
            'invoice_name': move.name if move.state == 'posted' else False,
            'invoiced': bool(move),
            'tax': this['tax'],
            'total': this['total'],
        }
        for key in keys:
            figures[key] = {
                'previous': currency.round(previous[key]),
                'period': currency.round(this[key]),
                'to_date': currency.round(previous[key] + this[key]),
            }
        return figures

    def _construction_certificate_rows(self):
        """The measured items of the certificate, under their bill sections:
        every line that claims something this period or before."""
        self.ensure_one()
        rows, section = [], None
        for line in self.line_ids:
            if not (line.quantity or line.quantity_previous):
                continue
            if line.section_id != section:
                section = line.section_id
                rows.append({'section': section, 'line': False})
            rows.append({'section': False, 'line': line})
        return rows
