# -*- coding: utf-8 -*-
"""The materials a BOQ item consumes, and the public budget figures.

A BOQ item is work ("internal blockwork 200 mm, 1,200 m2"). The site does not
order work, it orders the blocks, the cement and the sand that work eats. This
model says which products an item eats and how much of each, in the product's
own unit, for the whole item.

The public methods give what was budgeted for a product on a project, or on
one BOQ item, and a batch form of it.
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError

from .construction_boq_material_norm import (
    FORMULA_HELP, construction_check_material_formula, construction_material_formula_value)


class SscBoqMaterial(models.Model):
    _name = 'construction.boq.material'
    _description = "BOQ Line Material"
    _order = 'boq_line_id, id'
    _check_company_auto = True

    boq_line_id = fields.Many2one(
        'construction.boq.line', string="BOQ Item", required=True, index=True,
        ondelete='cascade', domain="[('display_type', '=', False)]",
    )
    boq_id = fields.Many2one(
        related='boq_line_id.boq_id', string="Bill of Quantities",
        store=True, index=True,
    )
    project_id = fields.Many2one(
        related='boq_line_id.project_id', store=True, index=True,
    )
    company_id = fields.Many2one(related='boq_line_id.company_id', store=True)
    state = fields.Selection(related='boq_line_id.state', store=True, index=True)
    product_id = fields.Many2one(
        'product.product', string="Material", required=True, index=True,
        ondelete='restrict', domain="[('type', '=', 'consu')]",
    )
    uom_id = fields.Many2one(
        related='product_id.uom_id', string="Unit", readonly=True,
    )
    item_quantity = fields.Float(
        related='boq_line_id.quantity', string="Item Qty")
    item_uom_id = fields.Many2one(
        related='boq_line_id.uom_id', string="Item Unit")
    rate = fields.Float(
        string="Qty per Unit", digits=(16, 6),
        help="How much of the material, in its own unit, one unit of the BOQ "
             "item needs. With a rate or a formula the quantity is worked out "
             "from the item's quantity; without either it is typed.")
    waste_percent = fields.Float(string="Waste %", digits=(5, 2))
    formula = fields.Char(string="Formula", help=FORMULA_HELP)
    norm_line_id = fields.Many2one(
        'construction.boq.material.norm.line', string="From Norm", index=True,
        ondelete='set null', readonly=True,
        help="The norm line these figures were taken from.")
    quantity = fields.Float(
        string="Quantity", digits='Product Unit',
        compute='_compute_quantity', store=True, readonly=False,
        help="The total of this material the whole BOQ item needs, in the "
             "material's own unit.",
    )
    note = fields.Char(string="Note")

    _boq_line_product_uniq = models.Constraint(
        'unique(boq_line_id, product_id)',
        "A material can be listed only once on a BOQ item.",
    )

    @api.depends('rate', 'waste_percent', 'formula', 'boq_line_id.quantity')
    def _compute_quantity(self):
        for material in self:
            if not material.rate and not (material.formula or '').strip():
                continue  # typed by hand: kept as it is
            material.quantity = construction_material_formula_value(
                material.formula, material.boq_line_id.quantity,
                material.rate, material.waste_percent)

    @api.constrains('formula', 'rate', 'waste_percent')
    def _check_formula(self):
        for material in self:
            if material.rate or (material.formula or '').strip():
                construction_check_material_formula(
                    material, material.product_id.display_name or '')

    # --- public figures ------------------------------------------------------
    # sudo() is used only to read totals: a requester must see what was budgeted
    # on the project, though they may not read the BOQ. Nothing is written, and
    # only the sums leave these methods, and only to internal users.

    def _construction_check_internal(self):
        if not self.env.su and not self.env.user._is_internal():
            raise AccessError(self.env._(
                "Only internal users can read the material budgets."))

    @api.model
    def construction_material_budget(self, project_id, product_id, boq_line_id=False):
        """Budgeted quantity of one product variant on the project's approved
        BOQ, or on one BOQ item when given."""
        figures = self.construction_material_budgets(
            project_id, [product_id], boq_line_id=boq_line_id)
        return figures.get(product_id, 0.0)

    @api.model
    def construction_material_budgets(self, project_id, product_ids, boq_line_id=False):
        """Batch form of construction_material_budget: {product_id: quantity}."""
        self._construction_check_internal()
        product_ids = list(set(product_ids or []))
        if not project_id or not product_ids:
            return {pid: 0.0 for pid in product_ids}
        domain = [
            ('project_id', '=', project_id),
            ('state', '=', 'approved'),
            ('product_id', 'in', product_ids),
        ]
        if boq_line_id:
            domain.append(('boq_line_id', '=', boq_line_id))
        groups = self.sudo()._read_group(
            domain, ['product_id'], ['quantity:sum'])
        found = {product.id: total for product, total in groups}
        return {pid: found.get(pid, 0.0) for pid in product_ids}
