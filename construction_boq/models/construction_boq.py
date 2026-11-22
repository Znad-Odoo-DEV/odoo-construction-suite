# -*- coding: utf-8 -*-
"""The priced bill of quantities, and the revisions of it.

One bill per project at a time - the one the contract was signed on - and every
earlier one kept beside it, superseded, so a variation can be argued from what
was actually priced rather than from what the spreadsheet says today.

A bill is a record, the trade is a column on it and its total is a sum, so
nobody touches the code to price a job that has a lift shaft in it.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError


class ConstructionBoq(models.Model):
    _name = 'construction.boq'
    _description = "Bill of Quantities"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'project_id, revision desc, id desc'

    name = fields.Char(
        string="Reference", required=True, copy=False, readonly=True,
        default=lambda self: self.env._("New"), tracking=True,
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True, ondelete='cascade',
        domain="[('is_construction', '=', True)]",
    )
    revision = fields.Integer(
        string="Revision", default=0, required=True, tracking=True,
        copy=False,
        help="Nought is the tender. Every priced change after it gets the next "
             "number, and approving one supersedes the one before.",
    )
    purpose = fields.Selection(
        [
            ('tender', "Tender"),
            ('contract', "Contract"),
            ('variation', "Variation"),
            ('budget', "Internal Budget"),
        ],
        string="Purpose", default='contract', required=True, tracking=True,
    )
    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('approved', "Approved"),
            ('superseded', "Superseded"),
            ('cancelled', "Cancelled"),
        ],
        string="Status", default='draft', required=True, tracking=True,
        copy=False, index=True,
    )
    date = fields.Date(
        string="Date", default=fields.Date.context_today, tracking=True,
    )
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency', string="Currency", required=True,
        default=lambda self: self.env.company.currency_id,
    )
    client_id = fields.Many2one(
        related='project_id.construction_client_id', string="Employer", store=True,
    )
    note = fields.Html(string="Notes")
    active = fields.Boolean(string="Active", default=True)

    section_ids = fields.One2many(
        'construction.boq.section', 'boq_id', string="Bills", copy=True,
    )
    line_ids = fields.One2many(
        'construction.boq.line', 'boq_id', string="Items", readonly=True,
    )
    package_ids = fields.One2many(
        'construction.boq.package', 'boq_id', string="Packages",
    )

    section_count = fields.Integer(
        string="Number of Bills", compute='_compute_counts', store=True,
    )
    line_count = fields.Integer(
        string="Number of Items", compute='_compute_counts', store=True,
    )
    amount_total = fields.Monetary(
        string="Bill Total", compute='_compute_amounts', store=True,
        currency_field='currency_id', tracking=True,
    )
    amount_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_amounts', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_amount = fields.Monetary(
        string="Margin", compute='_compute_amounts', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_percent = fields.Float(
        string="Margin %", compute='_compute_amounts', store=True,
        groups='construction_project.group_project_manager',
    )

    _revision_unique = models.Constraint(
        'UNIQUE(project_id, revision)',
        "A project cannot have the same bill revision twice.",
    )

    @api.depends('section_ids', 'line_ids')
    def _compute_counts(self):
        for boq in self:
            boq.section_count = len(boq.section_ids)
            boq.line_count = len(boq.line_ids)

    @api.depends('section_ids.amount_total', 'section_ids.amount_cost')
    def _compute_amounts(self):
        """The bill total is the sum of its bills. Nothing is typed.
        """
        for boq in self:
            boq.amount_total = sum(boq.section_ids.mapped('amount_total'))
            boq.amount_cost = sum(boq.section_ids.mapped('amount_cost'))
            boq.margin_amount = boq.amount_total - boq.amount_cost
            boq.margin_percent = (
                boq.margin_amount / boq.amount_total * 100.0
                if boq.amount_total else 0.0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', self.env._("New")) == self.env._("New"):
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(
                    company_id).next_by_code('construction.boq') or self.env._("New")
            if vals.get('project_id') and 'revision' not in vals:
                last = self.search(
                    [('project_id', '=', vals['project_id'])],
                    order='revision desc', limit=1)
                vals['revision'] = last.revision + 1 if last else 0
        return super().create(vals_list)

    @api.depends('name', 'revision', 'project_id')
    def _compute_display_name(self):
        for boq in self:
            boq.display_name = "%s (Rev %s)" % (boq.name or '', boq.revision)

    # --- what happens to it -------------------------------------------------

    def action_approve(self):
        """Approving a bill supersedes whichever one was approved before it.

        Only one bill of a project is the live one; every measurement, every
        variation and every margin figure is read against that one.
        """
        for boq in self:
            if boq.state != 'draft':
                raise UserError(self.env._(
                    "%s is not a draft.", boq.display_name))
            if not boq.line_ids:
                raise UserError(self.env._(
                    "%s has no items in it.", boq.display_name))
            previous = self.search([
                ('project_id', '=', boq.project_id.id),
                ('state', '=', 'approved'),
                ('id', '!=', boq.id),
            ])
            previous.write({'state': 'superseded'})
            for old in previous:
                old.message_post(body=self.env._(
                    "Superseded by %s.", boq.display_name))
            boq.state = 'approved'
        return True

    def action_reset_to_draft(self):
        for boq in self:
            if boq.state == 'superseded':
                raise UserError(self.env._(
                    "%s was superseded by a later revision. Raise a new "
                    "revision rather than reopening this one.", boq.display_name))
        self.write({'state': 'draft'})
        return True

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def action_new_revision(self):
        """Copy the bill forward, so the priced change starts from the priced job."""
        self.ensure_one()
        new = self.copy({
            'state': 'draft',
            'purpose': 'variation',
            'date': fields.Date.context_today(self),
        })
        new.message_post(body=self.env._(
            "Raised from %s.", self.display_name))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'construction.boq',
            'res_id': new.id,
            'view_mode': 'form',
        }

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Items of %s", self.display_name),
            'res_model': 'construction.boq.line',
            'domain': [('boq_id', '=', self.id), ('display_type', '=', False)],
            'context': {'default_boq_id': self.id,
                        'search_default_by_section': 1},
            'view_mode': 'list,form',
        }
