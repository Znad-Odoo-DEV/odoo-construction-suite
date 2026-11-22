# -*- coding: utf-8 -*-
"""A measurement: what was executed on the job between two dates.

This is the record the whole application exists to make possible. A quantity
measured against a priced item in a named zone is the only thing that turns
work on a site into money, and once it exists everything else is arithmetic:
what has been earned, what should have been earned by now, what is left.

Nobody types a percentage anywhere in here. The percentage is the quantity
divided by what the bill says, which is why two people cannot disagree about
how far along a wall is.
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class ConstructionProgressPeriod(models.Model):
    _name = 'construction.progress.period'
    _description = "Progress Measurement"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'project_id, date_to desc, id desc'

    name = fields.Char(
        string="Reference", required=True, copy=False, readonly=True,
        default=lambda self: self.env._("New"), tracking=True,
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True, ondelete='cascade',
        domain="[('is_construction', '=', True)]",
    )
    boq_id = fields.Many2one(
        'construction.boq', string="Bill of Quantities",
        compute='_compute_boq_id', store=True, readonly=False,
        domain="[('project_id', '=', project_id)]",
        help="What the measurement is priced against. It follows the project's "
             "approved bill, and stays where it was once the measurement is "
             "approved - so an old measurement keeps the rates it was made at.",
    )
    sequence_no = fields.Integer(
        string="Measurement No.", copy=False, readonly=True, index=True,
    )
    date_from = fields.Date(string="From", required=True, tracking=True)
    date_to = fields.Date(
        string="To", required=True, tracking=True, index=True,
        default=fields.Date.context_today,
    )
    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('submitted', "Submitted"),
            ('approved', "Approved"),
            ('rejected', "Rejected"),
        ],
        string="Status", default='draft', required=True, copy=False,
        tracking=True, index=True,
    )
    approved_by = fields.Many2one(
        'res.users', string="Approved by", readonly=True, copy=False,
    )
    approved_on = fields.Date(string="Approved on", readonly=True, copy=False)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        'res.currency', string="Currency", required=True,
        default=lambda self: self.env.company.currency_id,
    )
    note = fields.Html(string="Notes")

    line_ids = fields.One2many(
        'construction.progress.line', 'period_id', string="Measured Work", copy=True,
    )
    line_count = fields.Integer(
        string="Number of Lines", compute='_compute_amounts', store=True,
    )

    amount_period = fields.Monetary(
        string="This Period", compute='_compute_amounts', store=True,
        currency_field='currency_id', tracking=True,
        help="What was executed between the two dates, at bill rates.",
    )
    # not stored, for the same reason as on the line: correcting an earlier
    # sheet has to change these, and a stored figure would have to be chased
    amount_previous = fields.Monetary(
        string="Previously", compute='_compute_cumulative',
        currency_field='currency_id',
    )
    amount_cumulative = fields.Monetary(
        string="To Date", compute='_compute_cumulative',
        currency_field='currency_id',
    )
    percent_complete = fields.Float(
        string="Complete %", compute='_compute_cumulative',
        help="Value earned to date over the bill total. It is a division, so "
             "nobody can disagree with it.",
    )

    _period_dates = models.Constraint(
        'CHECK(date_to >= date_from)',
        "A measurement cannot end before it starts.",
    )

    @api.depends('project_id.construction_boq_id', 'state')
    def _compute_boq_id(self):
        for period in self:
            if not period.boq_id and period.state == 'draft':
                period.boq_id = period.project_id.construction_boq_id

    @api.depends('line_ids.amount_period')
    def _compute_amounts(self):
        for period in self:
            period.line_count = len(period.line_ids)
            period.amount_period = sum(period.line_ids.mapped('amount_period'))

    @api.depends('line_ids.amount_previous', 'amount_period',
                 'boq_id.amount_total')
    def _compute_cumulative(self):
        for period in self:
            period.amount_previous = sum(
                period.line_ids.mapped('amount_previous'))
            period.amount_cumulative = (
                period.amount_previous + period.amount_period)
            total = period.boq_id.amount_total
            period.percent_complete = (
                period.amount_cumulative / total * 100.0 if total else 0.0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', self.env._("New")) == self.env._("New"):
                company_id = vals.get('company_id') or self.env.company.id
                vals['name'] = self.env['ir.sequence'].with_company(
                    company_id).next_by_code('construction.progress.period') \
                    or self.env._("New")
            if vals.get('project_id') and not vals.get('sequence_no'):
                last = self.search([('project_id', '=', vals['project_id'])],
                                   order='sequence_no desc', limit=1)
                vals['sequence_no'] = last.sequence_no + 1 if last else 1
        return super().create(vals_list)

    @api.depends('name', 'sequence_no', 'date_to')
    def _compute_display_name(self):
        for period in self:
            period.display_name = "%s (No. %s to %s)" % (
                period.name or '', period.sequence_no or 0,
                period.date_to or '')

    # --- what happens to it -------------------------------------------------

    def _check_manager(self, what):
        """A hidden button is not a rule.

        A site engineer has to be able to write on this record to fill it in,
        so nothing in the access rights stops them calling the method the
        button is on. The rule lives here, where it cannot be got round.
        """
        if not self.env.user.has_group('construction_project.group_project_manager'):
            raise AccessError(self.env._(
                "Only a project manager can %s.", what))

    def action_submit(self):
        for period in self:
            if period.state != 'draft':
                raise UserError(self.env._(
                    "%s is not a draft.", period.display_name))
            if not period.line_ids:
                raise UserError(self.env._(
                    "%s has nothing measured on it.", period.display_name))
            over = period.line_ids.filtered('is_over_measured')
            if over:
                raise UserError(self.env._(
                    "%(count)s lines claim more than the bill allows, in total "
                    "and not only this period: %(items)s",
                    count=len(over),
                    items=", ".join(over[:5].mapped('display_name'))))
        self.write({'state': 'submitted'})
        return True

    def action_approve(self):
        self._check_manager(self.env._("approve a measurement"))
        for period in self:
            if period.state != 'submitted':
                raise UserError(self.env._(
                    "%s has not been submitted.", period.display_name))
        self.write({
            'state': 'approved',
            'approved_by': self.env.user.id,
            'approved_on': fields.Date.context_today(self),
        })
        return True

    def action_reject(self):
        self._check_manager(self.env._("reject a measurement"))
        self.write({'state': 'rejected'})
        return True

    def action_reset_to_draft(self):
        self._check_manager(self.env._("reopen an approved measurement"))
        later = self.env['construction.progress.period']
        for period in self:
            later |= self.search([
                ('project_id', '=', period.project_id.id),
                ('state', '=', 'approved'),
                ('date_to', '>', period.date_to),
            ])
        if later:
            raise UserError(self.env._(
                "There are approved measurements after this one: %s. Reopening "
                "it would change what they were measured against.",
                ", ".join(later.mapped('display_name'))))
        self.write({'state': 'draft', 'approved_by': False,
                    'approved_on': False})
        return True

    def action_generate_lines(self):
        """Put every priced item of the bill on the sheet, once, at nought.

        A site engineer should be filling in quantities, not looking items up.
        Items already on the sheet are left alone, so it can be run again after
        the bill grows.
        """
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(self.env._(
                "Only a draft measurement can be filled in."))
        if not self.boq_id:
            raise UserError(self.env._(
                "%s does not say which bill it is measured against.",
                self.display_name))
        Line = self.env['construction.progress.line']
        existing = {(line.boq_line_id.id, line.zone_id.id)
                    for line in self.line_ids}
        made = Line
        for item in self.boq_id.line_ids.filtered(lambda l: not l.display_type):
            if item.zone_ids:
                # measured where the take-off placed it
                for split in item.zone_ids:
                    if (item.id, split.zone_id.id) not in existing:
                        made |= Line.create({
                            'period_id': self.id,
                            'boq_line_id': item.id,
                            'zone_id': split.zone_id.id,
                        })
            elif (item.id, False) not in existing:
                made |= Line.create({'period_id': self.id,
                                     'boq_line_id': item.id})
        self.message_post(body=self.env._(
            "%s lines put on the sheet from the bill.", len(made)))
        return True

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Measured on %s", self.display_name),
            'res_model': 'construction.progress.line',
            'domain': [('period_id', '=', self.id)],
            'context': {'default_period_id': self.id},
            'view_mode': 'list,form',
        }
