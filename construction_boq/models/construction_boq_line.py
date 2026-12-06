# -*- coding: utf-8 -*-
"""One priced item: a description, a unit, a quantity and a rate.

Every trade shares this one table; the trade they belong to is a column.

Two rates, not one. The rate the item is sold at, and what it is budgeted to
cost - because the question a commercial manager asks about a subcontract quote
is not "is it a lot of money" but "is it under what we priced", and that cannot
be answered by a system that only knows the selling rate.

A line can also be a heading or a note, the way Odoo's own order lines can, so
the preamble a bill needs sits where it belongs instead of in a text field
nobody prints.
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class ConstructionBoqLine(models.Model):
    _name = 'construction.boq.line'
    _description = "Bill of Quantities Item"
    _order = 'boq_id, section_sequence, sequence, id'
    _check_company_auto = True

    name = fields.Text(string="Description", required=True)
    code = fields.Char(
        string="Item No.", index=True,
        help="The item reference on the tender: 3.02, A/14.",
    )
    section_id = fields.Many2one(
        'construction.boq.section', string="Bill", required=True, index=True,
        ondelete='cascade',
    )
    boq_id = fields.Many2one(
        'construction.boq', related='section_id.boq_id', string="Bill of Quantities",
        store=True, index=True, ondelete='cascade',
    )
    project_id = fields.Many2one(
        related='section_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='section_id.company_id', store=True)
    currency_id = fields.Many2one(related='section_id.currency_id')
    state = fields.Selection(related='boq_id.state', store=True, index=True)
    section_sequence = fields.Integer(
        related='section_id.sequence', string="Bill Sequence",
        store=True, index=True,
    )
    sequence = fields.Integer(string="Sequence", default=10)

    display_type = fields.Selection(
        [
            ('line_section', "Heading"),
            ('line_note', "Note"),
        ],
        string="Kind", default=False,
        help="A heading or a note carries no quantity and no money.",
    )

    work_type_id = fields.Many2one(
        'construction.work.type', string="Work Type", index=True, ondelete='restrict',
        compute='_compute_work_type_id', store=True, readonly=False,
        help="What trade this item is. It follows the bill unless it is "
             "changed - a bill of finishes can still hold one electrical item.",
    )
    discipline = fields.Selection(
        related='work_type_id.discipline', store=True, index=True,
    )
    product_id = fields.Many2one(
        'product.product', string="Product",
        help="Set only when the item is a thing that is bought and stocked.",
    )

    uom_id = fields.Many2one(
        'uom.uom', string="Unit", compute='_compute_uom_id',
        store=True, readonly=False,
    )
    quantity = fields.Float(
        string="Quantity", digits='Product Unit', default=0.0,
    )
    unit_price = fields.Monetary(
        string="Rate", currency_field='currency_id', aggregator=None,
        help="What the item is sold to the employer at.",
    )
    rate_included = fields.Boolean(
        string="Rate included elsewhere",
        help="The item is priced inside another item, or is provisional, so "
             "a quantity with a rate of 0 is intended. Approving the bill "
             "does not ask for a rate on it.",
    )
    amount = fields.Monetary(
        string="Amount", compute='_compute_amount', store=True,
        currency_field='currency_id',
    )

    cost_unit = fields.Monetary(
        string="Budget Rate", currency_field='currency_id', aggregator=None,
        groups='construction_project.group_project_engineer',
        help="What the item is budgeted to cost us. A subcontract rate above "
             "this one is losing money on that item.",
    )
    labour_hours_rate = fields.Float(
        string="Man-hours per Unit", digits=(16, 4), aggregator=None,
        groups='construction_project.group_project_engineer',
        help="How many man-hours one unit of the item needs; the labour hours "
             "budget is this rate times the quantity.",
    )
    labour_hours_budget = fields.Float(
        string="Labour Hours Budget", compute='_compute_labour_hours_budget',
        store=True, digits=(16, 2),
        groups='construction_project.group_project_engineer',
        help="The man-hours the item is budgeted to take, to compare with the "
             "hours really spent.",
    )
    amount_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_amount', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_engineer',
    )
    margin_amount = fields.Monetary(
        string="Margin", compute='_compute_amount', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
    )
    margin_percent = fields.Float(
        string="Margin %", compute='_compute_amount', store=True,
        aggregator=None,
        groups='construction_project.group_project_manager',
    )

    zone_ids = fields.One2many(
        'construction.boq.line.zone', 'line_id', string="Split by Zone",
    )
    quantity_allocated = fields.Float(
        string="Allocated", compute='_compute_allocation', store=True,
        digits='Product Unit',
    )
    quantity_unallocated = fields.Float(
        string="Unallocated", compute='_compute_allocation', store=True,
        digits='Product Unit',
        help="What is left of the item quantity once the zones have had "
             "their share. It is allowed to be anything; it is shown so a "
             "take-off that does not add up is visible.",
    )

    material_ids = fields.One2many(
        'construction.boq.material', 'boq_line_id', string="Materials", copy=True,
        help="The products this item consumes and how much of each. They "
             "follow the item into the next revision.",
    )
    material_count = fields.Integer(
        string="Material Count", compute='_compute_material_count')

    # The Variation Order the item was added by: a request of type VO on the
    # same project, approved through the requests' own review chain.
    vo_request_id = fields.Many2one(
        'construction.request', string="Variation Order", index='btree_not_null',
        ondelete='restrict', check_company=True,
        domain="[('type_code', '=', 'VO'), ('project_id', '=', project_id), "
               "('state', 'not in', ('rejected', 'cancelled'))]",
        help="The Variation Order request this item was added by. Every "
             "priced item of the Variations bill names one.",
    )
    vo_state = fields.Selection(
        related='vo_request_id.state', string="VO Status")
    is_variation = fields.Boolean(
        string="Variation Item", compute='_compute_is_variation',
        store=True, index=True,
        help="Added to the bill by a Variation Order, after it was priced.",
    )

    note = fields.Text(string="Remark")

    @api.depends('quantity', 'labour_hours_rate', 'display_type')
    def _compute_labour_hours_budget(self):
        for line in self:
            line.labour_hours_budget = (
                0.0 if line.display_type
                else line.quantity * line.labour_hours_rate)

    @api.depends('quantity', 'unit_price', 'cost_unit', 'display_type')
    def _compute_amount(self):
        for line in self:
            if line.display_type:
                line.amount = line.amount_cost = 0.0
                line.margin_amount = line.margin_percent = 0.0
                continue
            line.amount = line.quantity * line.unit_price
            line.amount_cost = line.quantity * line.cost_unit
            line.margin_amount = line.amount - line.amount_cost
            line.margin_percent = (
                line.margin_amount / line.amount if line.amount else 0.0)

    @api.depends('section_id.work_type_id')
    def _compute_work_type_id(self):
        for line in self:
            if not line.work_type_id:
                line.work_type_id = line.section_id.work_type_id

    @api.depends('section_id.is_variation', 'vo_request_id')
    def _compute_is_variation(self):
        for line in self:
            line.is_variation = bool(
                line.section_id.is_variation or line.vo_request_id)

    @api.constrains('vo_request_id', 'section_id', 'display_type')
    def _check_variation_order(self):
        """A variation item names a Variation Order of its own project.

        Read as superuser: the commercial manager pricing the item need not be
        a reviewer of requests to be told the one picked is the wrong kind.
        """
        for line in self:
            request = line.vo_request_id.sudo()
            if request and request.type_code != 'VO':
                raise ValidationError(self.env._(
                    "%(request)s is not a Variation Order, so item %(item)s "
                    "cannot be priced against it.",
                    request=request.display_name, item=line.display_name))
            if request and request.project_id != line.project_id:
                raise ValidationError(self.env._(
                    "Variation Order %(request)s is for another project than "
                    "item %(item)s.",
                    request=request.display_name, item=line.display_name))
            if (line.section_id.is_variation and not line.display_type
                    and not request):
                raise ValidationError(self.env._(
                    "Item %(item)s is in the Variations bill, so it names the "
                    "Variation Order it comes from.",
                    item=line.display_name))

    @api.depends('material_ids')
    def _compute_material_count(self):
        counts = dict(self.env['construction.boq.material']._read_group(
            [('boq_line_id', 'in', self.ids)], ['boq_line_id'], ['__count']))
        for line in self:
            line.material_count = counts.get(line, 0)

    # A site engineer budgets the items (their rate and their materials); what
    # was priced to the client - the description, the quantity, the selling
    # rate - stays the commercial manager's.
    _ENGINEER_FIELDS = frozenset({'cost_unit', 'labour_hours_rate', 'material_ids'})

    def write(self, vals):
        if (not self.env.su
                and self.env.user.has_group('construction_project.group_project_engineer')
                and not self.env.user.has_group('construction_project.group_project_manager')
                and set(vals) - self._ENGINEER_FIELDS):
            raise AccessError(self.env._(
                "A site engineer may change only the budget rate, the "
                "man-hours rate and the materials of a BOQ item."))
        locked = self._construction_locked_lines()
        if locked and set(vals) & self._LOCKED_FIELDS:
            raise UserError(self._construction_locked_message())
        watched = (set(vals) & {'cost_unit', 'labour_hours_rate'}) and             self.filtered(lambda l: l.boq_id.state == 'approved'
                          and not l.display_type)
        if watched:
            before = {l.id: (l.sudo().cost_unit, l.sudo().labour_hours_rate)
                      for l in watched}
        result = super().write(vals)
        if watched:
            self._construction_note_budget_changes(watched, before)
        return result

    # What the client was priced and what was measured against: fixed once the
    # bill is approved, for everybody. A change goes through a Variation Order
    # or a new revision; the budget (rate, man-hours, materials) stays open.
    _LOCKED_FIELDS = frozenset({
        'quantity', 'unit_price', 'uom_id', 'product_id', 'section_id',
        'code', 'name'})

    def _construction_locked_lines(self):
        """The items of an approved bill that may no longer be re-priced: all
        of them but a variation item whose Variation Order is not approved."""
        if self.env.su or self.env.context.get('install_mode'):
            return self.browse()
        return self.filtered(
            lambda l: l.boq_id.state == 'approved'
            and not (l.is_variation and l.sudo().vo_request_id.state != 'approved'))

    def _construction_locked_message(self):
        return self.env._(
            "The bill of quantities is approved. Change quantities and rates "
            "through a Variation Order (Add Variation Items) or a new revision.")

    def unlink(self):
        self.check_access('unlink')
        if self._construction_locked_lines():
            raise UserError(self._construction_locked_message())
        return super().unlink()

    def _construction_note_budget_changes(self, lines, before):
        notes = {}
        for line in lines:
            old_cost, old_hours = before[line.id]
            parts = []
            if line.sudo().cost_unit != old_cost:
                parts.append(self.env._(
                    "budget rate %(old).2f → %(new).2f",
                    old=old_cost, new=line.sudo().cost_unit))
            if line.sudo().labour_hours_rate != old_hours:
                parts.append(self.env._(
                    "man-hours per unit %(old).4f → %(new).4f",
                    old=old_hours, new=line.sudo().labour_hours_rate))
            if parts:
                notes.setdefault(line.boq_id, []).append(
                    "%s: %s" % (line.display_name, ", ".join(parts)))
        for boq, rows in notes.items():
            boq.sudo().message_post(body="<br/>".join(rows))

    @api.depends('work_type_id.uom_id', 'product_id')
    def _compute_uom_id(self):
        for line in self:
            if line.uom_id:
                continue
            if line.product_id:
                line.uom_id = line.product_id.uom_id
            elif line.work_type_id.uom_id:
                line.uom_id = line.work_type_id.uom_id

    @api.depends('zone_ids.quantity', 'quantity')
    def _compute_allocation(self):
        for line in self:
            line.quantity_allocated = sum(line.zone_ids.mapped('quantity'))
            line.quantity_unallocated = line.quantity - line.quantity_allocated

    @api.constrains('display_type', 'quantity', 'unit_price')
    def _check_display_type(self):
        for line in self:
            if line.display_type and (line.quantity or line.unit_price):
                raise ValidationError(self.env._(
                    "A heading or a note carries no quantity and no rate."))

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id and not self.name:
            self.name = self.product_id.display_name

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for line in self:
            text = (line.name or '').split('\n')[0][:60]
            line.display_name = "%s %s" % (line.code, text) if line.code else text

    def action_open_zones(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Zone split of %s", self.display_name),
            'res_model': 'construction.boq.line.zone',
            'domain': [('line_id', '=', self.id)],
            'context': {'default_line_id': self.id},
            'view_mode': 'list',
        }
