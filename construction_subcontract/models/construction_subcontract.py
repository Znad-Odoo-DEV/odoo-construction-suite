# -*- coding: utf-8 -*-
"""The agreement with a subcontractor on a project.

The contract holds what was agreed and works out what has happened. The
agreed part is typed because it is an agreement; the rest is added up, because
it is arithmetic and arithmetic does not need to be remembered.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ConstructionSubcontract(models.Model):
    _name = 'construction.subcontract'
    _description = "Subcontract"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_agreement desc, id desc'
    _rec_names_search = ['name', 'reference', 'partner_id.name']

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
        ],
        string="Type of Contract", required=True, default='unit_price',
        tracking=True,
        help="A unit price contract is paid for what is measured at agreed "
             "rates. A lump sum is paid for the whole of it.",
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
    progressive_percent = fields.Float(string="Progress %")

    penalty_amount = fields.Monetary(string="Penalty")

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
                 'item_ids.sector_ids.factor', 'amount_untaxed')
    def _compute_progress(self):
        for contract in self:
            done = 0.0
            for sector in contract.item_ids.mapped('sector_ids'):
                done += (sector.quantity_certified * sector.unit_price
                         * (sector.factor or 1.0))
            contract.amount_certified = done
            contract.amount_remaining = contract.amount_untaxed - done
            contract.percent_certified = (
                100.0 * done / contract.amount_untaxed
                if contract.amount_untaxed else 0.0)

    @api.depends('item_ids.amount', 'vat_applicable', 'vat_percent')
    def _compute_amounts(self):
        for contract in self:
            untaxed = sum(contract.item_ids.mapped('amount'))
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

    # ------------------------------------------------------------------
    # buttons
    # ------------------------------------------------------------------
    def action_approve(self):
        for contract in self:
            if not contract.item_ids:
                raise UserError(self.env._(
                    "%s has no bill of quantities. There is nothing to "
                    "certify against.", contract.display_name))
            contract.state = 'approved'
        return True

    def action_start(self):
        self.write({'state': 'running'})
        return True

    def action_close(self):
        self.write({'state': 'closed'})
        return True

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
