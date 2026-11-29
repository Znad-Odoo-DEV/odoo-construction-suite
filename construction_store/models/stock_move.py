# -*- coding: utf-8 -*-
"""What a consumption was used for: the BOQ item it is charged to.

The analytic line already puts the money on the project. What the commercial
manager asks next is which item of the bill ate it, and that is only known on
the day the material leaves the store. So the storekeeper names the item on
the issue - and has to when the material is one the project's approved bill of
quantities lists, since that is what the bill budgets. Anything else (a
consumable, a spare part nobody priced) goes out without one.

Those budgeted materials are also what a site engineer answers for, so a
consumption that issues one waits for his approval (see stock_picking.py).
This side holds the line: no move of such a material gets done on a transfer
that is not approved, and changing an approved transfer's lines takes the
approval back.

Returns are left free: material coming back into the store is not being used
on anything, and the return carries the item of the issue it reverses anyway.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

# What the engineer approved: changing any of these on a line of an approved
# transfer that is not done yet asks for his approval again.
CONSTRUCTION_APPROVED_LINE_FIELDS = ('product_id', 'product_uom', 'product_uom_qty',
                            'quantity', 'construction_boq_line_id')


class StockMove(models.Model):
    _inherit = 'stock.move'

    construction_boq_line_id = fields.Many2one(
        'construction.boq.line', string="BOQ Item", index='btree_not_null', copy=True,
        ondelete='restrict',
        domain="[('display_type', '=', False), ('state', '=', 'approved')]",
        help="The item of the project's approved bill of quantities this "
             "material is used for. Required on a consumption of a material "
             "the approved bill lists.",
    )

    def _construction_is_consumption(self):
        """Issued from a store to a site: an outgoing operation that books its
        cost to the project, going to a production location."""
        self.ensure_one()
        picking_type = self.picking_id.picking_type_id or self.picking_type_id
        return (picking_type.code == 'outgoing'
                and picking_type.analytic_costs
                and self.location_dest_id.usage == 'production')

    def _construction_boq_material_moves(self):
        """The consumptions in self of a material listed on the approved bill
        of quantities of their transfer's project.

        One query for the whole set. The materials are read as superuser: a
        storekeeper may not read the bill, and only whether a product is on it
        leaves this method.
        """
        moves = self.filtered(
            lambda m: m.picking_id.project_id and m._construction_is_consumption())
        if not moves:
            return moves
        groups = self.env['construction.boq.material'].sudo()._read_group(
            [('project_id', 'in', moves.picking_id.project_id.ids),
             ('product_id', 'in', moves.product_id.ids),
             ('state', '=', 'approved')],
            ['project_id', 'product_id'])
        listed = {(project.id, product.id) for project, product in groups}
        return moves.filtered(
            lambda m: (m.picking_id.project_id.id, m.product_id.id) in listed)

    def _construction_check_boq_line(self):
        """Refuse a consumption of a material of the approved bill that names
        no BOQ item. One query for every project concerned."""
        missing = self.filtered(
            lambda m: not m.construction_boq_line_id
            and not m.product_uom.is_zero(m.quantity))._construction_boq_material_moves()
        if not missing:
            return
        lines = []
        for project, moves in missing.grouped(
                lambda m: m.picking_id.project_id).items():
            lines.append(self.env._(
                "%(project)s: %(products)s",
                project=project.sudo().display_name,
                products=", ".join(sorted(set(
                    moves.product_id.mapped('display_name'))))))
        raise UserError(self.env._(
            "These materials are listed on the approved bill of quantities of "
            "their project, so each line needs the BOQ item the material is "
            "used for:\n%(lines)s",
            lines="\n".join(lines)))

    def _construction_check_engineer_approval(self):
        """Refuse to issue a material of the approved bill from a transfer no
        Site / Planning Engineer has approved, whatever path got here."""
        waiting = self.filtered(
            lambda m: m.state not in ('done', 'cancel')
            and not m.product_uom.is_zero(m.quantity)
            and not m.picking_id.construction_engineer_approved_date,
        )._construction_boq_material_moves()
        if waiting:
            raise UserError(self.env._(
                "%(transfers)s issue materials of the bill of quantities and "
                "wait for the approval of a Site / Planning Engineer.",
                transfers=", ".join(waiting.picking_id.mapped('display_name'))))

    # --- the approval follows the lines ---------------------------------------

    def _construction_approved_moves(self):
        """The moves in self whose transfer an engineer approved and that is
        not done yet. Validation itself changes quantities and splits lines;
        it runs with construction_keep_engineer_approval and is left out."""
        if not self or self.env.context.get('construction_keep_engineer_approval'):
            return self.browse()
        # Read as superuser: the user changing a line may not read every
        # transfer it belongs to, and only these two fields are looked at.
        approved = self.sudo().filtered(
            lambda m: m.picking_id.construction_engineer_approved_date
            and m.picking_id.state not in ('done', 'cancel'))
        return self.browse(approved.ids)

    def _construction_approved_values(self):
        return {
            move.id: (move.product_id.id, move.product_uom.id,
                      move.product_uom_qty, move.quantity,
                      move.construction_boq_line_id.id)
            for move in self.sudo()
        }

    def _construction_withdraw_engineer_approval(self):
        """The approval was given for other lines: the transfer waits again.
        Nothing is posted; it is back on the engineers' list."""
        pickings = self.sudo().picking_id.filtered('construction_engineer_approved_date')
        if pickings:
            pickings.write({
                'construction_engineer_approved_by_id': False,
                'construction_engineer_approved_date': False,
            })

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves._construction_approved_moves()._construction_withdraw_engineer_approval()
        return moves

    def write(self, vals):
        watched = self.browse()
        if set(vals) & {*CONSTRUCTION_APPROVED_LINE_FIELDS, 'move_line_ids'}:
            watched = self._construction_approved_moves()
        before = watched._construction_approved_values() if watched else {}
        res = super().write(vals)
        if watched:
            after = watched._construction_approved_values()
            watched.filtered(
                lambda m: before[m.id] != after[m.id]
            )._construction_withdraw_engineer_approval()
        return res

    def unlink(self):
        self._construction_approved_moves()._construction_withdraw_engineer_approval()
        return super().unlink()

    @api.constrains('construction_boq_line_id')
    def _check_construction_boq_line_project(self):
        for move in self:
            line = move.construction_boq_line_id.sudo()
            project = move.picking_id.project_id
            if line and project and line.project_id != project:
                raise ValidationError(self.env._(
                    "%(item)s is an item of %(other)s, and %(transfer)s is "
                    "for %(project)s.",
                    item=line.display_name,
                    other=line.project_id.display_name,
                    transfer=move.picking_id.display_name,
                    project=project.sudo().display_name))

    def _action_done(self, cancel_backorder=False):
        # Every way a move gets done comes through here, not only the
        # Validate button.
        self._construction_check_boq_line()
        self._construction_check_engineer_approval()
        # Validating splits lines and sets quantities: that is not a change
        # of what was approved.
        moves = super(StockMove, self.with_context(
            construction_keep_engineer_approval=True))._action_done(
                cancel_backorder=cancel_backorder)
        if isinstance(moves, models.BaseModel):
            return moves.with_env(self.env)
        return moves
