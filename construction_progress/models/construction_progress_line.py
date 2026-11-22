# -*- coding: utf-8 -*-
"""One measurement: this much of that item, in that zone, this period.

The quantity is the only thing typed. Everything else - what was measured
before, what that comes to, how far along the item is, whether it has been
over-measured - is read off the bill and off the measurements that came before.

What was measured before is a question, not a stored number. Storing it would
mean every approved sheet had to be rewritten when an earlier one was corrected,
and the day somebody forgot, the job would be over-claimed and nothing would
say so.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ConstructionProgressLine(models.Model):
    _name = 'construction.progress.line'
    _description = "Progress Line"
    _order = 'period_id, section_sequence, boq_line_id, zone_id'

    period_id = fields.Many2one(
        'construction.progress.period', string="Measurement", required=True,
        index=True, ondelete='cascade',
    )
    boq_line_id = fields.Many2one(
        'construction.boq.line', string="Bill Item", required=True, index=True,
        ondelete='restrict',
        domain="[('boq_id', '=', boq_id), ('display_type', '=', False)]",
    )
    zone_id = fields.Many2one(
        'construction.project.zone', string="Zone", index=True, ondelete='restrict',
        domain="[('project_id', '=', project_id)]",
        help="Where the work was done. Left empty, the line measures the item "
             "across the whole job.",
    )

    boq_id = fields.Many2one(related='period_id.boq_id', store=True, index=True)
    project_id = fields.Many2one(
        related='period_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='period_id.company_id', store=True)
    currency_id = fields.Many2one(related='period_id.currency_id')
    state = fields.Selection(related='period_id.state', store=True, index=True)
    date_to = fields.Date(related='period_id.date_to', store=True, index=True)
    section_id = fields.Many2one(
        related='boq_line_id.section_id', store=True, index=True,
    )
    section_sequence = fields.Integer(
        related='boq_line_id.section_sequence', string="Bill Sequence",
        store=True, index=True,
    )
    work_type_id = fields.Many2one(
        related='boq_line_id.work_type_id', store=True, index=True,
    )
    discipline = fields.Selection(
        related='boq_line_id.discipline', store=True, index=True,
    )
    uom_id = fields.Many2one(related='boq_line_id.uom_id')
    unit_price = fields.Monetary(
        related='boq_line_id.unit_price', string="Rate",
    )
    description = fields.Text(related='boq_line_id.name', string="Description")

    quantity_contract = fields.Float(
        string="Bill Quantity", compute='_compute_contract', store=True,
        digits='Product Unit',
        help="What the bill allows here: the item quantity, or the part of it "
             "the take-off put in this zone.",
    )
    amount_contract = fields.Monetary(
        string="Bill Value", compute='_compute_contract', store=True,
        currency_field='currency_id',
    )

    quantity = fields.Float(
        string="This Period", digits='Product Unit', default=0.0,
        help="How much was executed between the two dates. The only figure "
             "anybody types on this line.",
    )
    quantity_previous = fields.Float(
        string="Previously", compute='_compute_previous',
        digits='Product Unit',
    )
    quantity_cumulative = fields.Float(
        string="To Date", compute='_compute_previous', digits='Product Unit',
    )
    quantity_remaining = fields.Float(
        string="Remaining", compute='_compute_previous', digits='Product Unit',
    )

    # stored, because it depends on nothing but this row
    amount_period = fields.Monetary(
        string="Value This Period", compute='_compute_amount_period', store=True,
        currency_field='currency_id',
    )
    # not stored, because they depend on other sheets: storing them would mean
    # rewriting every later sheet when an earlier one is corrected, and the day
    # somebody forgot, the job would be over-claimed with nothing to say so
    amount_previous = fields.Monetary(
        string="Value Previously", compute='_compute_previous',
        currency_field='currency_id',
    )
    amount_cumulative = fields.Monetary(
        string="Value to Date", compute='_compute_previous',
        currency_field='currency_id',
    )
    percent_complete = fields.Float(
        string="Complete %", compute='_compute_previous',
    )
    is_over_measured = fields.Boolean(
        string="Over Measured", compute='_compute_previous',
        help="More has been measured, in total, than the bill allows here. It "
             "is not refused - a re-measure can genuinely exceed the tender - "
             "but a measurement carrying one cannot be submitted until "
             "somebody has looked at it.",
    )

    note = fields.Char(string="Remark")

    _line_unique = models.Constraint(
        'UNIQUE(period_id, boq_line_id, zone_id)',
        "An item can only be measured once per zone on one measurement. "
        "Change the quantity rather than adding a second line.",
    )

    @api.depends('boq_line_id.quantity', 'boq_line_id.unit_price',
                 'boq_line_id.zone_ids.quantity', 'zone_id')
    def _compute_contract(self):
        for line in self:
            item = line.boq_line_id
            if line.zone_id:
                split = item.zone_ids.filtered(
                    lambda s: s.zone_id == line.zone_id)[:1]
                line.quantity_contract = split.quantity
            else:
                line.quantity_contract = item.quantity
            line.amount_contract = line.quantity_contract * item.unit_price

    @api.depends('boq_line_id', 'zone_id', 'period_id.date_to',
                 'period_id.project_id', 'quantity', 'unit_price',
                 'quantity_contract')
    def _compute_previous(self):
        """What earlier approved measurements already claimed for this item here.

        Asked rather than stored: an earlier sheet being corrected has to change
        this answer, and a stored one would have to be chased down every time.
        """
        for line in self:
            earlier = self.search([
                ('boq_line_id', '=', line.boq_line_id.id),
                ('zone_id', '=', line.zone_id.id),
                ('state', '=', 'approved'),
                ('date_to', '<', line.period_id.date_to),
                ('id', '!=', line._origin.id),
            ]) if line.boq_line_id and line.period_id.date_to else self.browse()
            rate = line.unit_price
            line.quantity_previous = sum(earlier.mapped('quantity'))
            line.quantity_cumulative = line.quantity_previous + line.quantity
            line.quantity_remaining = (
                line.quantity_contract - line.quantity_cumulative)
            line.amount_previous = line.quantity_previous * rate
            line.amount_cumulative = line.quantity_cumulative * rate
            line.percent_complete = (
                line.quantity_cumulative / line.quantity_contract * 100.0
                if line.quantity_contract else 0.0)
            line.is_over_measured = (
                line.quantity_contract > 0
                and line.quantity_cumulative > line.quantity_contract)

    @api.depends('quantity', 'unit_price')
    def _compute_amount_period(self):
        for line in self:
            line.amount_period = line.quantity * line.unit_price

    @api.constrains('zone_id', 'boq_line_id')
    def _check_zone_project(self):
        for line in self:
            if line.zone_id and line.zone_id.project_id != line.project_id:
                raise ValidationError(self.env._(
                    "%(zone)s is not a zone of %(project)s.",
                    zone=line.zone_id.display_name,
                    project=line.project_id.display_name))

    @api.constrains('boq_line_id', 'period_id')
    def _check_same_boq(self):
        for line in self:
            if (line.period_id.boq_id
                    and line.boq_line_id.boq_id != line.period_id.boq_id):
                raise ValidationError(self.env._(
                    "%(item)s is not on the bill this measurement is made "
                    "against.", item=line.boq_line_id.display_name))

    @api.depends('boq_line_id', 'zone_id')
    def _compute_display_name(self):
        for line in self:
            item = line.boq_line_id.display_name or ''
            if line.zone_id:
                line.display_name = "%s - %s" % (item, line.zone_id.name)
            else:
                line.display_name = item
