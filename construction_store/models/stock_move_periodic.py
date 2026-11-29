# -*- coding: utf-8 -*-
"""A project's cost of periodic materials is what its bills charged it.

While a product is valued periodically (its category is not on perpetual
valuation), nothing is booked when it moves: the vendor bill line carries the
project's analytic account and that is the project's cost. Two things follow.

No analytic line at the issue. Odoo's stock_account makes one when a picking
type has analytic costs, whatever the valuation; for a periodic product that
charges the project a second time, bill and issue. Lines already made are left
as they are. Perpetual products keep Odoo's behaviour.

A transfer between projects moves the cost, in analytic only. Material billed
to project A and sent from A's store to B's store was paid for by A and is
used by B: A's account gets the value back and B's is charged it, at the
product's cost on the day (no journal entry, periodic valuation books none).
The return is a transfer the other way and reverses it. The lines follow the
move: changing its done quantity rebuilds them, removing it removes them.

They are kept on their own field: stock_account rewrites the move's
analytic_account_line_ids whenever the move changes.
"""
from collections import defaultdict

from odoo import Command, api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    construction_transfer_analytic_line_ids = fields.Many2many(
        'account.analytic.line', 'construction_stock_move_transfer_analytic_rel',
        'move_id', 'analytic_line_id', string="Transfer Analytic Lines",
        copy=False, readonly=True,
        help="What moving this material from one project's store to another's "
             "took off the first project's analytic account and charged to the "
             "second's.",
    )

    def _construction_is_periodic(self):
        self.ensure_one()
        return self.product_id.with_company(self.company_id).valuation != 'real_time'

    def _prepare_analytic_lines(self):
        if self._construction_is_periodic():
            return False
        return super()._prepare_analytic_lines()

    def _construction_transfer_analytic_values(self):
        """The analytic lines this done move should have: two when it took a
        periodic product from one project's store to another project's store,
        both projects having an analytic account and the value not being zero;
        none otherwise. Read as superuser (the storekeeper reads neither the
        projects nor the analytic accounts)."""
        self.ensure_one()
        move = self.sudo()
        if move.state != 'done' or not move._construction_is_periodic():
            return []
        source = move.location_id._construction_store_project()
        destination = move.location_dest_id._construction_store_project()
        if not source or not destination or source == destination:
            return []
        if not source.account_id or not destination.account_id:
            return []
        quantity = move.product_uom._compute_quantity(
            move.quantity, move.product_id.uom_id, round=False)
        currency = move.company_id.currency_id
        value = currency.round(
            quantity * move.product_id.with_company(move.company_id).standard_price)
        if currency.is_zero(value):
            return []
        Account = self.env['account.analytic.account'].sudo()
        no_lines = self.env['account.analytic.line'].sudo()
        date = fields.Date.context_today(move, move.date)
        # The transfer's name; a move made without one is named by its product.
        name = move.reference or move.product_id.display_name
        vals_list = []
        # The giver gets the value back and gives the quantity away; the
        # receiver is charged as for an issue, cost below zero and quantity
        # above, the way its bill lines read. Filed as Inventory Transfer, so
        # the project's profitability nets them under Materials instead of
        # reading the giver's line as revenue.
        for account, amount, unit_amount in (
                (source.account_id, value, -quantity),
                (destination.account_id, -value, quantity)):
            for vals in Account._perform_analytic_distribution(
                    {str(account.id): 100}, amount, unit_amount, no_lines, move):
                vals.update(name=name, date=date,
                            category='picking_entry')
                vals_list.append(vals)
        return vals_list

    def _construction_sync_transfer_analytic(self):
        """Make the transfer analytic lines of self what they should be now:
        the old ones are removed and the right ones created, in one go."""
        moves = self.sudo().exists()
        if not moves:
            return
        old_lines = moves.construction_transfer_analytic_line_ids
        vals_list, owners = [], []
        for move in moves:
            for vals in move._construction_transfer_analytic_values():
                vals_list.append(vals)
                owners.append(move.id)
        if not old_lines and not vals_list:
            return
        old_lines.unlink()
        lines = self.env['account.analytic.line'].sudo().create(vals_list)
        by_move = defaultdict(list)
        for line, move_id in zip(lines, owners):
            by_move[move_id].append(line.id)
        for move in moves.filtered(lambda m: m.id in by_move):
            move.construction_transfer_analytic_line_ids = [Command.set(by_move[move.id])]

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        if isinstance(moves, models.BaseModel):
            moves.filtered(lambda m: m.state == 'done')._construction_sync_transfer_analytic()
        return moves

    def _action_cancel(self):
        res = super()._action_cancel()
        self.sudo().filtered(
            'construction_transfer_analytic_line_ids')._construction_sync_transfer_analytic()
        return res

    def unlink(self):
        self.sudo().construction_transfer_analytic_line_ids.unlink()
        return super().unlink()


class StockMoveLine(models.Model):
    _inherit = 'stock.move.line'

    # A done quantity is changed on the move lines, whichever screen it is
    # typed in: the done moves concerned rebuild their transfer lines.

    def _construction_done_moves(self):
        return self.move_id.filtered(lambda m: m.state == 'done')

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._construction_done_moves()._construction_sync_transfer_analytic()
        return lines

    def write(self, vals):
        moves = self.env['stock.move']
        if {'quantity', 'move_id', 'location_id', 'location_dest_id'} & set(vals):
            moves = self._construction_done_moves()
        res = super().write(vals)
        if moves or 'move_id' in vals:
            (moves | self._construction_done_moves())._construction_sync_transfer_analytic()
        return res

    def unlink(self):
        moves = self._construction_done_moves()
        res = super().unlink()
        moves._construction_sync_transfer_analytic()
        return res
