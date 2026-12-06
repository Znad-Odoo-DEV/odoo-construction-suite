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
                boq.margin_amount / boq.amount_total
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
            unpriced = boq.line_ids.filtered(
                lambda l: not l.display_type and l.quantity > 0
                and not l.unit_price and not l.rate_included)
            if unpriced:
                shown = ", ".join(
                    "%s - %s" % (l.code or '', l.name or '')
                    for l in unpriced[:10])
                more = len(unpriced) - 10
                raise UserError(self.env._(
                    "%(bill)s has items with a quantity and no rate: "
                    "%(items)s%(more)s. Give each a rate, or tick \"Rate "
                    "included elsewhere\" on the ones that are priced inside "
                    "another item or are provisional.",
                    bill=boq.display_name, items=shown,
                    more=(self.env._(" and %(count)s more", count=more)
                          if more > 0 else '')))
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
            reasons = (boq._construction_revision_blockers()
                       if boq.state == 'approved' else [])
            if reasons:
                raise UserError(self.env._(
                    "%(bill)s cannot be reopened: %(reasons)s. Price the change "
                    "as Variation items on this bill instead (Add Variation "
                    "Items).",
                    bill=boq.display_name, reasons="; ".join(reasons)))
        self.write({'state': 'draft'})
        return True

    def action_cancel(self):
        self.write({'state': 'cancelled'})
        return True

    def _construction_revision_blockers(self):
        """Why this bill may not be revised, one short reason each; empty when
        it may.

        A revision copies every item to a new one, and whatever was measured,
        claimed or let against the old items stays behind on them. A module
        that keeps such records against the items says so here - construction_progress
        refuses once the project has approved measurements - and the change
        goes on as Variation items of this same bill instead.
        """
        self.ensure_one()
        return []

    def action_new_revision(self):
        """Copy the bill forward, so the priced change starts from the priced job."""
        self.ensure_one()
        reasons = self._construction_revision_blockers()
        if reasons:
            raise UserError(self.env._(
                "%(bill)s cannot be revised: %(reasons)s. Price the change as "
                "Variation items on this bill instead (Add Variation Items).",
                bill=self.display_name, reasons="; ".join(reasons)))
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

    def _variation_section(self):
        """The Variations bill of this bill of quantities, made if missing."""
        self.ensure_one()
        section = self.section_ids.filtered('is_variation')[:1]
        if not section:
            section = self.env['construction.boq.section'].create({
                'boq_id': self.id,
                'name': self.env._("Variations"),
                'code': 'VO',
                'is_variation': True,
                'sequence': max(self.section_ids.mapped('sequence'),
                                default=0) + 10,
            })
        return section

    def action_add_variation_items(self):
        """Price a Variation Order on the approved bill itself.

        Not a new revision: the items already measured, claimed and let keep
        their records, and the new ones go in a bill of their own, each naming
        the Variation Order request it comes from.
        """
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(self.env._(
                "Variation items are added to the approved bill of quantities, "
                "and %s is not approved.", self.display_name))
        section = self._variation_section()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Variations of %s", self.display_name),
            'res_model': 'construction.boq.line',
            'views': [
                (self.env.ref('construction_boq.view_construction_boq_line_variation_list').id,
                 'list'),
                (False, 'form'),
            ],
            'domain': [('section_id', '=', section.id)],
            'context': {'default_section_id': section.id},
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
