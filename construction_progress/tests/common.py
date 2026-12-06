# -*- coding: utf-8 -*-
from datetime import date, timedelta

from odoo import Command, fields
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests.common import TransactionCase


class ConstructionProgressCommon(TransactionCase):
    """One construction job: a bill of two items, one of them split over two
    zones, and the people who measure, lead and approve it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company

        def user(login, *xmlids, company=None):
            company = company or cls.company
            return cls.env['res.users'].with_context(no_reset_password=True).create({
                'name': login.replace('_', ' ').title(),
                'login': login,
                'company_id': company.id,
                'company_ids': [Command.set(company.ids)],
                'group_ids': [Command.set(
                    [cls.env.ref('base.group_user').id]
                    + [cls.env.ref(xmlid).id for xmlid in xmlids])],
            })
        cls._user = staticmethod(user)

        cls.engineer = user('prog_engineer', 'construction_project.group_project_engineer')
        cls.lead = user('prog_lead', 'construction_project.group_project_engineer')
        cls.manager = user('prog_manager', 'construction_project.group_project_manager')
        cls.reader = user('prog_reader', 'construction_project.group_project_reader')

        cls.project, cls.boq = cls._make_job(cls.company, "Cedar Tower", cls.lead)
        cls.zone_a, cls.zone_b, cls.zone_c = cls.project.construction_zone_ids.sorted('name')
        cls.paint = cls.boq.line_ids.filtered(lambda l: l.code == '7.01')
        cls.tiles = cls.boq.line_ids.filtered(lambda l: l.code == '7.02')

    @classmethod
    def _make_job(cls, company, name, lead):
        """100 m2 of paint at 10, split 60 / 40 over zones A and B (zone C is
        not on the take-off); 50 m2 of tiles at 20, not split. 2,000 in all."""
        # set-up data, made above any one user's rights, with only this
        # company enabled (Odoo 20's with_company() also keeps the admin's)
        project =cls.env['project.project'].sudo().with_context(allowed_company_ids=company.ids).create({
            'name': name,
            'is_construction': True,
            'company_id': company.id,
            'user_id': lead.id,
            'construction_zone_ids': [Command.create({'name': zone})
                             for zone in ("Zone A", "Zone B", "Zone C")],
        })
        zone_a, zone_b, _zone_c = project.construction_zone_ids.sorted('name')
        boq = cls.env['construction.boq'].sudo().with_context(allowed_company_ids=company.ids).create({
            'project_id': project.id,
            'company_id': company.id,
            'currency_id': company.currency_id.id,
            'section_ids': [Command.create({
                'name': "Finishes", 'code': '7',
                'line_ids': [
                    Command.create({
                        'name': "Internal paint", 'code': '7.01',
                        'quantity': 100.0, 'unit_price': 10.0,
                        'zone_ids': [
                            Command.create({'zone_id': zone_a.id, 'quantity': 60.0}),
                            Command.create({'zone_id': zone_b.id, 'quantity': 40.0}),
                        ],
                    }),
                    Command.create({
                        'name': "Floor tiles", 'code': '7.02',
                        'quantity': 50.0, 'unit_price': 20.0,
                    }),
                ],
            })],
        })
        boq.action_approve()
        return project.sudo(False), boq.sudo(False)

    def _sheet(self, day_from, day_to, lines, user=None, project=None):
        """A measurement made through the form's own entry point: the sheet
        and its lines in one create, as the engineer."""
        project = project or self.project
        user = user or self.engineer
        return self.env['construction.progress.period'].with_user(user).create({
            'project_id': project.id,
            'date_from': day_from,
            'date_to': day_to,
            'line_ids': [Command.create({
                'boq_line_id': item.id,
                'zone_id': zone.id if zone else False,
                'quantity': quantity,
            }) for item, quantity, zone in lines],
        })

    def _approved(self, day_from, day_to, lines, project=None, engineer=None,
                  manager=None):
        sheet = self._sheet(day_from, day_to, lines, project=project,
                            user=engineer)
        sheet.action_submit()
        sheet.with_user(manager or self.manager).action_approve()
        return sheet

    @staticmethod
    def _d(month, day, year=2026):
        return date(year, month, day)


class ConstructionInvoiceCommon(ConstructionProgressCommon, AccountTestInvoicingCommon):
    """The job billed to its employer: 10 % retention, 5 % advance recovery
    and a contract advance of 10 % of its 2,000 bill, invoiced by an
    accountant who can read the job."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tax = cls.company_data['default_tax_sale']
        cls.journal = cls.company_data['default_journal_sale']
        cls.retention_account, cls.advance_account = cls._ipc_accounts(cls.company)
        cls.company.write({
            'construction_retention_account_id': cls.retention_account.id,
            'construction_advance_account_id': cls.advance_account.id,
        })
        plan = cls.env['account.analytic.plan'].create({'name': "Projects"})
        cls.analytic = cls.env['account.analytic.account'].create({
            'name': "Cedar Tower", 'plan_id': plan.id,
            'company_id': cls.company.id,
        })
        cls.employer = cls.env['res.partner'].create({'name': "Gulf Ports Authority"})
        cls.customer = cls.env['res.partner'].create({'name': "Tower Holdings"})
        cls.project.sudo().write({
            'account_id': cls.analytic.id,
            'construction_client_id': cls.employer.id,
            'partner_id': cls.customer.id,
            'construction_retention_percent': 10.0,
            'construction_advance_recovery_percent': 5.0,
            'construction_advance_percent': 10.0,
            # retention is released from practical completion
            'construction_date_practical_completion': (
                fields.Date.context_today(cls.project) - timedelta(days=30)),
        })
        cls.accountant = cls._user(
            'prog_accountant', 'construction_project.group_project_reader',
            'account.group_account_invoice')

    @classmethod
    def _ipc_accounts(cls, company):
        Account = cls.env['account.account'].with_company(company)
        return (
            Account.create({'name': "Retention receivable", 'code': '131900',
                            'account_type': 'asset_current', 'reconcile': True}),
            Account.create({'name': "Customer advances", 'code': '211900',
                            'account_type': 'liability_current'}),
        )

    def _period(self, month=1, lines=None):
        """An approved measurement of the month: by default 20 m2 of paint in
        zone A and 10 m2 of tiles, 400 in all."""
        last = {1: 31, 2: 28, 3: 31, 4: 30}[month]
        return self._approved(self._d(month, 1), self._d(month, last), lines or [
            (self.paint, 20.0, self.zone_a), (self.tiles, 10.0, None)])

    def _invoice(self, period, user=None):
        action = period.with_user(user or self.accountant).action_create_client_invoice()
        return self.env['account.move'].browse(action['res_id'])

    def _advance_invoice(self, user=None, post=True):
        """The project's Create Advance Invoice, posted by the accountant."""
        action = self.project.with_user(
            user or self.accountant).action_create_construction_advance_invoice()
        move = self.env['account.move'].browse(action['res_id'])
        if post:
            move.with_user(user or self.accountant).action_post()
        return move

    def _credit_note(self, move, user=None):
        """Odoo's own Credit Note on the invoice, in full, posted."""
        user = user or self.accountant
        wizard = self.env['account.move.reversal'].with_user(user).with_context(
            active_model='account.move', active_ids=move.ids,
        ).create({'journal_id': move.journal_id.id, 'reason': "Correction"})
        refund = self.env['account.move'].browse(wizard.refund_moves()['res_id'])
        refund.with_user(user).action_post()
        return refund

    def _figures(self, project=None):
        project = (project or self.project).with_user(self.accountant)
        project.invalidate_recordset()
        return {
            name: project[f'construction_{name}'] for name in (
                'advance_to_invoice', 'advance_invoiced', 'advance_recovered',
                'advance_to_recover', 'retention_held', 'retention_released',
                'retention_to_release')
        }

    def _line_on(self, move, account):
        return move.invoice_line_ids.filtered(lambda line: line.account_id == account)
