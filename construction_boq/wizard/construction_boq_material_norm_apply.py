# -*- coding: utf-8 -*-
"""Apply a material norm to BOQ items: one click for many items."""
from odoo import Command, api, fields, models
from odoo.exceptions import UserError


class ConstructionBoqMaterialNormApply(models.TransientModel):
    _name = 'construction.boq.material.norm.apply'
    _description = "Apply a Material Norm to BOQ Items"

    boq_id = fields.Many2one('construction.boq', string="Bill of Quantities", required=True)
    norm_id = fields.Many2one('construction.boq.material.norm', string="Norm", required=True)
    line_ids = fields.Many2many(
        'construction.boq.line', string="BOQ Items",
        domain="[('boq_id', '=', boq_id), ('display_type', '=', False)]",
        help="The items the norm writes its materials on. Choosing a norm "
             "offers the items of its work type and unit.")
    from_selection = fields.Boolean(readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        context = self.env.context
        if context.get('active_model') == 'construction.boq.line' and context.get('active_ids'):
            lines = self.env['construction.boq.line'].browse(context['active_ids']).filtered(
                lambda line: not line.display_type)
            if len(lines.boq_id) != 1:
                raise UserError(self.env._(
                    "Choose items of one bill of quantities."))
            values.update(boq_id=lines.boq_id.id, from_selection=True,
                          line_ids=[Command.set(lines.ids)])
        elif context.get('active_model') == 'construction.boq' and context.get('active_id'):
            values['boq_id'] = context['active_id']
        return values

    @api.onchange('norm_id')
    def _onchange_norm_id(self):
        if self.from_selection or not self.norm_id or not self.boq_id:
            return
        domain = [('boq_id', '=', self.boq_id.id), ('display_type', '=', False)]
        if self.norm_id.work_type_id:
            domain.append(('work_type_id', '=', self.norm_id.work_type_id.id))
        if self.norm_id.uom_id:
            domain.append(('uom_id', '=', self.norm_id.uom_id.id))
        self.line_ids = self.env['construction.boq.line'].search(domain)

    def action_apply(self):
        self.ensure_one()
        lines = self.line_ids.filtered(lambda line: not line.display_type)
        if not lines:
            raise UserError(self.env._("Choose the BOQ items to apply the norm to."))
        if lines.boq_id != self.boq_id:
            raise UserError(self.env._(
                "Every item must belong to %s.", self.boq_id.display_name))
        if not self.norm_id.line_ids:
            raise UserError(self.env._(
                "The norm %s lists no material.", self.norm_id.display_name))
        Material = self.env['construction.boq.material']
        existing = {
            (material.boq_line_id.id, material.product_id.id): material
            for material in Material.search([('boq_line_id', 'in', lines.ids)])
        }
        to_create = []
        for line in lines:
            for norm_line in self.norm_id.line_ids:
                values = {
                    'rate': norm_line.rate,
                    'waste_percent': norm_line.waste_percent,
                    'formula': norm_line.formula,
                    'norm_line_id': norm_line.id,
                }
                material = existing.get((line.id, norm_line.product_id.id))
                if material:
                    material.write(values)
                else:
                    to_create.append(dict(
                        values, boq_line_id=line.id,
                        product_id=norm_line.product_id.id))
        if to_create:
            Material.create(to_create)
        if self.norm_id.labour_hours_rate:
            lines.write({'labour_hours_rate': self.norm_id.labour_hours_rate})
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Materials of %s", self.boq_id.display_name),
            'res_model': 'construction.boq.material',
            'view_mode': 'list,form',
            'domain': [('boq_line_id', 'in', lines.ids)],
            'context': {'search_default_group_item': 1},
        }
