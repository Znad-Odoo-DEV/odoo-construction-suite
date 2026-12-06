# -*- coding: utf-8 -*-
"""The agreement with a subcontractor on a project.

The contract holds what was agreed and works out what has happened. The
agreed part is typed because it is an agreement; the rest is added up, because
it is arithmetic and arithmetic does not need to be remembered.
"""
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class ConstructionSubcontract(models.Model):
    _name = 'construction.subcontract'
    _description = "Subcontract"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_agreement desc, id desc'
    _rec_names_search = ['name', 'description', 'quotation_ref', 'partner_id.name']

    # ------------------------------------------------------------------
    # what it is
    # ------------------------------------------------------------------
    name = fields.Char(
        string="Reference", copy=False, readonly=True, index=True,
        default=lambda self: _("New"),
    )
    description = fields.Char(string="Title", required=True, tracking=True)
    scope_description = fields.Char(string="Scope", tracking=True)

    partner_id = fields.Many2one(
        'res.partner', string="Subcontractor", required=True, index=True,
        tracking=True, domain="[('is_company', '=', True)]",
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True,
    )
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        related='company_id.currency_id', string="Currency", store=True,
    )
    date_agreement = fields.Date(string="Date of Agreement", tracking=True)
    quotation_ref = fields.Char(string="Quotation Reference")
    active = fields.Boolean(string="Active", default=True)

    scope = fields.Selection(
        [
            ('service', "Service Contract"),
            ('supply_install', "Supply & Installation"),
            ('supply', "Supply Only"),
            ('install', "Installation Only"),
        ],
        string="Scope of Contract", required=True, default='service',
        tracking=True,
    )
    contract_type = fields.Selection(
        [
            ('unit_price', "Unit Price"),
            ('remeasurable', "Remeasurable"),
            ('lump_sum', "Lump Sum"),
            ('rate_only', "Rate Only"),
        ],
        string="Type of Contract", required=True, default='unit_price',
        tracking=True,
        help="A unit price contract is paid for what is measured at agreed "
             "rates. A lump sum is paid for the whole of it. A rate only "
             "contract agrees the rates and nothing else: no quantities and "
             "no total, each service done is paid at its rate, like an open "
             "purchase order.",
    )

    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('approved', "Approved"),
            ('running', "In Progress"),
            ('closed', "Closed"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", default='draft', required=True,
        tracking=True, index=True, copy=False,
    )

    item_ids = fields.One2many(
        'construction.subcontract.item', 'contract_id', string="Bill of Quantities",
        copy=True,
    )
    item_count = fields.Integer(string="Items", compute='_compute_item_count')

    # ------------------------------------------------------------------
    # what was agreed - typed, because it is an agreement
    # ------------------------------------------------------------------
    vat_applicable = fields.Boolean(string="VAT Applicable", default=True)
    vat_percent = fields.Float(string="VAT %", default=5.0)

    has_retention = fields.Boolean(string="Retention", tracking=True)
    retention_percent = fields.Float(
        string="Retention %", tracking=True,
        help="Held back from every certificate until the contract is closed.",
    )
    has_warranty_retention = fields.Boolean(string="Warranty Retention")

    has_advance = fields.Boolean(string="Advance Paid", tracking=True)
    advance_amount = fields.Monetary(
        string="Advance", tracking=True,
        help="Paid up front and recovered from the certificates.",
    )
    advance_recovery_percent = fields.Float(
        string="Advance Recovery %",
        help="Taken off each certificate until the advance is recovered.",
    )

    on_progressive = fields.Boolean(string="Paid on Progress")
    progressive_percent = fields.Float(
        string="Progress %",
        help="A fraction of 1, shown as a percentage: 80% is stored as 0.8.")

    penalty_amount = fields.Monetary(string="Penalty")
    ceiling_amount = fields.Monetary(
        string="Agreed Ceiling", tracking=True,
        help="The most this rate-only contract may be certified in total. "
             "Empty means no limit.",
    )

    # ------------------------------------------------------------------
    # what has happened - added up, because it is arithmetic
    # ------------------------------------------------------------------
    amount_untaxed = fields.Monetary(
        string="Contract Amount", compute='_compute_amounts', store=True,
        tracking=True,
    )
    amount_tax = fields.Monetary(
        string="VAT", compute='_compute_amounts', store=True,
    )
    amount_total = fields.Monetary(
        string="Total", compute='_compute_amounts', store=True, tracking=True,
    )

    # What has actually been certified against this contract, and what is left.
    # These are the sum of the certificates, so the contract page and the certificates cannot say
    # two different things.
    amount_certified = fields.Monetary(
        string="Certified", compute='_compute_progress')
    amount_remaining = fields.Monetary(
        string="Remaining", compute='_compute_progress')
    percent_certified = fields.Float(
        string="% Certified", compute='_compute_progress', aggregator=None)

    @api.depends('item_ids.sector_ids.quantity_certified',
                 'item_ids.sector_ids.unit_price',
                 'item_ids.sector_ids.factor', 'amount_untaxed',
                 'contract_type')
    def _compute_progress(self):
        for contract in self:
            done = 0.0
            for sector in contract.item_ids.mapped('sector_ids'):
                done += (sector.quantity_certified * sector.unit_price
                         * (sector.factor or 1.0))
            contract.amount_certified = done
            # A rate only contract has no total, so nothing is "left" of it and
            # no percentage of it is done; what was certified is the figure.
            rate_only = contract.contract_type == 'rate_only'
            contract.amount_remaining = (
                0.0 if rate_only else contract.amount_untaxed - done)
            contract.percent_certified = (
                100.0 * done / contract.amount_untaxed
                if contract.amount_untaxed and not rate_only else 0.0)

    @api.depends('item_ids.amount', 'vat_applicable', 'vat_percent',
                 'contract_type')
    def _compute_amounts(self):
        for contract in self:
            # No quantities were agreed, so there is no contract amount: the
            # contract is worth what is certified against it, not a number
            # typed at the start.
            untaxed = (0.0 if contract.contract_type == 'rate_only'
                       else sum(contract.item_ids.mapped('amount')))
            tax = (untaxed * contract.vat_percent / 100.0
                   if contract.vat_applicable else 0.0)
            contract.amount_untaxed = untaxed
            contract.amount_tax = tax
            contract.amount_total = untaxed + tax

    @api.depends('item_ids')
    def _compute_item_count(self):
        for contract in self:
            contract.item_count = len(contract.item_ids)

    @api.depends('name', 'description', 'partner_id')
    def _compute_display_name(self):
        for contract in self:
            parts = [contract.name] if contract.name != _("New") else []
            parts.append(contract.description or '')
            if contract.partner_id:
                parts.append("(%s)" % contract.partner_id.name)
            contract.display_name = " ".join(p for p in parts if p)

    # ------------------------------------------------------------------
    @api.model
    def _reference_sequence(self, company, project):
        """The counter a contract on this project, for this company, draws from.

        A contract is numbered on its project: PRJ-001/2025/SC001, then
        PRJ-001/2026/SC002 - the year in the middle, the count never
        restarting. A project that has no sequence yet gets one on first use,
        its prefix built from the project's code.
        """
        Sequence = self.env['ir.sequence'].sudo()
        code = 'construction.subcontract.%s.%s' % (company.id, project.id)
        found = Sequence.search([('code', '=', code)], limit=1)
        if found:
            return found
        project_code = (project.construction_code if 'construction_code' in project._fields else False)
        return Sequence.create({
            'name': "Subcontract - %s - %s" % (company.name, project.display_name),
            'code': code,
            'prefix': '%s/%%(year)s/SC' % (
                project_code or (project.name or '').replace('/', '-')),
            'padding': 3,
            'implementation': 'standard',
            'company_id': company.id,
        })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _("New"):
                company = self.env['res.company'].browse(
                    vals.get('company_id') or self.env.company.id)
                project = self.env['project.project'].browse(vals.get('project_id'))
                if project:
                    vals['name'] = self._reference_sequence(company, project).next_by_id()
                else:
                    vals['name'] = self.env['ir.sequence'].with_company(
                        company.id).next_by_code('construction.subcontract') or _("New")
        return super().create(vals_list)

    @api.constrains('progressive_percent')
    def _check_progressive_percent(self):
        for contract in self:
            if not 0.0 <= contract.progressive_percent <= 1.0:
                raise ValidationError(self.env._(
                    "%(contract)s: Progress %% has to be between 0%% and "
                    "100%%.", contract=contract.display_name))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_certificates_or_order(self):
        """A contract with payment certificates or a purchase order is
        cancelled or closed, never deleted."""
        Request = self.env.get('construction.request')
        for contract in self:
            has_certificates = (
                Request is not None and 'contract_id' in Request._fields
                and Request.sudo().with_context(active_test=False)
                .search_count([('contract_id', '=', contract.id)]))
            has_order = ('purchase_order_id' in contract._fields
                         and contract.purchase_order_id)
            if has_certificates or has_order:
                raise UserError(self.env._(
                    "%s has payment certificates or a purchase order, so it "
                    "cannot be deleted. Cancel or close it instead.",
                    contract.display_name))

    # ------------------------------------------------------------------
    # buttons
    # ------------------------------------------------------------------
    def action_approve(self):
        for contract in self:
            if not contract.item_ids:
                raise UserError(self.env._(
                    "%s has no bill of quantities. There is nothing to "
                    "certify against.", contract.display_name))
            # A rate only contract has no quantities to check, so the rates are
            # what makes it certifiable: an item without one cannot be paid.
            if (contract.contract_type == 'rate_only'
                    and not all(contract.item_ids.mapped('unit_price'))):
                raise UserError(self.env._(
                    "%s is a rate only contract, so every item needs its "
                    "unit price.", contract.display_name))
            contract.state = 'approved'
        return True

    def action_start(self):
        self.write({'state': 'running'})
        return True

    def action_close(self):
        """Close the contract once nothing is left open on it.

        A contract closed with a certificate still on its way, an approved
        one not billed, retention not released or advance not recovered is
        one the office stops looking at while money still moves on it. So it
        is refused, and a subcontracts administrator can close it all the
        same after reading what is open, in a window that asks (the button
        of that window passes construction_close_confirmed). The chatter keeps what
        was open when it was closed.
        """
        blockers = {}
        for contract in self:
            lines = contract._construction_close_blockers()
            if lines:
                blockers[contract] = lines
        if blockers:
            if not self.env.user.has_group(
                    'construction_subcontract.group_subcontract_manager'):
                raise UserError(self.env._(
                    "%(contracts)s cannot be closed while this is open on "
                    "it:\n%(lines)s\nOnly a subcontracts administrator can "
                    "close it as it is.",
                    contracts=", ".join(c.display_name for c in blockers),
                    lines=self._construction_close_summary(blockers)))
            if not self.env.context.get('construction_close_confirmed'):
                wizard = self.env['construction.subcontract.close'].create({
                    'contract_ids': [Command.set(self.ids)],
                    'open_items': self._construction_close_summary(blockers),
                })
                return {
                    'type': 'ir.actions.act_window',
                    'name': self.env._("Close with Work or Money Open"),
                    'res_model': 'construction.subcontract.close',
                    'res_id': wizard.id,
                    'view_mode': 'form',
                    'views': [(False, 'form')],
                    'target': 'new',
                }
        self.write({'state': 'closed'})
        for contract, lines in blockers.items():
            contract.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
                self.env._("Closed by %s with this still open:",
                           self.env.user.name),
                Markup().join(Markup("<li>%s</li>") % line for line in lines)))
        return True

    def _construction_close_blockers(self):
        """What is still open on the contract, one line a person reads each.

        Nothing here: the certificates and the bills belong to the modules
        that know them, and they add their lines.
        """
        self.ensure_one()
        return []

    @api.model
    def _construction_close_summary(self, blockers):
        return "\n".join(
            "%s\n%s" % (contract.display_name,
                        "\n".join("- %s" % line for line in lines))
            for contract, lines in blockers.items())

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def action_reset_to_draft(self):
        self.write({'state': 'draft'})
        return True

    def action_open_sectors(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Sectors"),
            'res_model': 'construction.subcontract.sector',
            'domain': [('contract_id', '=', self.id)],
            'view_mode': 'list,form',
        }

    def action_open_items(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Bill of Quantities"),
            'res_model': 'construction.subcontract.item',
            'domain': [('contract_id', '=', self.id)],
            'context': {'default_contract_id': self.id},
            'view_mode': 'list,form',
        }
