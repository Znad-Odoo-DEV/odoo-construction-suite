# -*- coding: utf-8 -*-
"""Material norms: how much of each material one unit of a kind of work eats.

"Internal paint, two coats" per m2: so much primer, so much emulsion, so much
filler. The engineer keeps these in Configuration, each material with a rate
per unit of the work and a waste allowance, or a formula of his own when a
rate is not enough ("qty * 0.12 * 2 / 18": 0.12 L a coat, two coats, 18 L a
drum). Applied to BOQ items, a norm writes their materials; the item's
quantity then drives every figure, also in later revisions.
"""
import math

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval

DEFAULT_FORMULA = "qty * rate * (1 + waste / 100)"
FORMULA_HELP = (
    "Left empty, the quantity is qty * rate * (1 + waste / 100). A formula of "
    "your own may use qty (the BOQ item's quantity), rate, waste, numbers, "
    "+ - * / ( ) and ceil, floor, round, min, max, for example "
    "ceil(qty * 0.12 * 2 / 18).")
_FUNCTIONS = {'ceil': math.ceil, 'floor': math.floor}


def construction_material_formula_value(formula, qty, rate, waste):
    """The quantity a formula gives; raises ValueError when it gives none."""
    expression = (formula or '').strip() or DEFAULT_FORMULA
    value = safe_eval(expression, {
        'qty': qty or 0.0, 'rate': rate or 0.0, 'waste': waste or 0.0,
        **_FUNCTIONS,
    })
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("the formula does not give a number")
    if value < 0:
        raise ValueError("the formula gives a negative quantity")
    return float(value)


def construction_check_material_formula(record, label):
    """Refuse a formula that cannot be worked out, tried on one unit."""
    try:
        construction_material_formula_value(
            record.formula, 1.0, record.rate, record.waste_percent)
    except Exception as error:  # noqa: BLE001 - any failure is the user's formula
        raise ValidationError(record.env._(
            "The formula of %(material)s cannot be worked out: %(error)s",
            material=label, error=error)) from error


class ConstructionBoqMaterialNorm(models.Model):
    _name = 'construction.boq.material.norm'
    _description = "BOQ Material Norm"
    _order = 'work_type_id, name, id'

    name = fields.Char(string="Norm", required=True, translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string="Company",
        help="Left empty, the norm serves every company.")
    work_type_id = fields.Many2one(
        'construction.work.type', string="Work Type", index=True, ondelete='restrict',
        help="The kind of work this norm is for; the BOQ items of this work "
             "type are offered first when it is applied.")
    uom_id = fields.Many2one(
        'uom.uom', string="Per Unit of",
        help="The unit of the BOQ item the rates are given for, such as m2.")
    labour_hours_rate = fields.Float(
        string="Man-hours per Unit", digits=(16, 4),
        help="How many man-hours one unit of the work needs, such as 0.35 "
             "hours per m2 of internal plaster. Applying the norm sets it on "
             "the BOQ items, to compare with the hours really spent.")
    line_ids = fields.One2many(
        'construction.boq.material.norm.line', 'norm_id', string="Materials", copy=True)
    note = fields.Text(string="Note")


class ConstructionBoqMaterialNormLine(models.Model):
    _name = 'construction.boq.material.norm.line'
    _description = "BOQ Material Norm Line"
    _order = 'norm_id, sequence, id'

    norm_id = fields.Many2one(
        'construction.boq.material.norm', string="Norm", required=True, index=True,
        ondelete='cascade')
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one(
        'product.product', string="Material", required=True,
        ondelete='restrict', domain="[('type', '=', 'consu')]")
    uom_id = fields.Many2one(related='product_id.uom_id', string="Unit")
    rate = fields.Float(
        string="Qty per Unit", digits=(16, 6),
        help="How much of the material, in its own unit, one unit of the "
             "BOQ item needs.")
    waste_percent = fields.Float(
        string="Waste %", digits=(5, 2),
        help="Added on top of the rate.")
    formula = fields.Char(string="Formula", help=FORMULA_HELP)
    note = fields.Char(string="Note")

    @api.constrains('formula', 'rate', 'waste_percent')
    def _check_formula(self):
        for line in self:
            construction_check_material_formula(line, line.product_id.display_name or '')
