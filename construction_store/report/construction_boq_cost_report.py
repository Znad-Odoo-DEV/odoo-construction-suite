# -*- coding: utf-8 -*-
"""BOQ Cost Control: what each item of the bill was priced to cost, and what
it has cost so far.

One row per priced item. The actual cost is three things, each counted once:

* Materials issued - the value of the consumptions charged to the item, at
  the average cost they left the store at, less the value of what came back.
* Direct purchases - posted vendor bill lines charged to the item, untaxed,
  less refunds. Only products that are not stocked: a stocked product is
  counted when it is issued from the store, and counting its bill as well
  would count it twice.
* Subcontract certified - when the subcontract modules are installed, the
  work certified on approved payment certificates for the subcontract items
  that buy this item: the certificate's payable before deductions, shared over
  its work lines. A certificate drawing the advance is money handed over, not
  work, and a retention release is not work either; both are left out, as
  they are from what the contract shows as certified.

Amounts are in company currency.
"""
import logging

from odoo import api, fields, models
from odoo.tools import SQL
from odoo.tools.sql import drop_view_if_exists

_logger = logging.getLogger(__name__)


class ConstructionBoqCostReport(models.Model):
    _name = 'construction.boq.cost.report'
    _description = "BOQ Cost Control"
    _auto = False
    _rec_name = 'boq_line_id'
    _order = 'project_id, boq_id desc, section_sequence, sequence, id'

    boq_line_id = fields.Many2one('construction.boq.line', string="BOQ Item", readonly=True)
    code = fields.Char(string="Item No.", readonly=True)
    boq_id = fields.Many2one('construction.boq', string="Bill of Quantities", readonly=True)
    boq_state = fields.Selection(
        selection='_selection_boq_state', string="BOQ Status", readonly=True)
    section_id = fields.Many2one('construction.boq.section', string="Bill", readonly=True)
    section_sequence = fields.Integer(string="Bill Sequence", readonly=True,
                                      aggregator=None)
    sequence = fields.Integer(string="Sequence", readonly=True, aggregator=None)
    project_id = fields.Many2one('project.project', string="Project", readonly=True)
    company_id = fields.Many2one('res.company', string="Company", readonly=True)
    currency_id = fields.Many2one('res.currency', string="Currency", readonly=True)
    work_type_id = fields.Many2one('construction.work.type', string="Work Type", readonly=True)
    discipline = fields.Selection(
        selection='_selection_discipline', string="Discipline", readonly=True)

    amount_estimated = fields.Monetary(
        string="Estimated Cost", currency_field='currency_id', readonly=True,
        help="What the item was budgeted to cost on the bill of quantities.")
    amount_materials = fields.Monetary(
        string="Materials Issued", currency_field='currency_id', readonly=True,
        help="Consumptions charged to the item at the cost they left the "
             "store at, less what was returned.")
    amount_purchases = fields.Monetary(
        string="Direct Purchases", currency_field='currency_id', readonly=True,
        help="Posted vendor bills charged to the item for products that are "
             "not stocked, untaxed, less refunds.")
    amount_subcontract = fields.Monetary(
        string="Subcontract Certified", currency_field='currency_id',
        readonly=True,
        help="Work certified on approved payment certificates for the "
             "subcontract items that buy this item.")
    amount_actual = fields.Monetary(
        string="Actual Cost", currency_field='currency_id', readonly=True)
    amount_remaining = fields.Monetary(
        string="Remaining", currency_field='currency_id', readonly=True,
        help="Estimated cost less actual cost. Below zero, the item is over "
             "its budget.")
    # A share does not add up: it is read per item, never summed.
    used_percent = fields.Float(
        string="Used %", readonly=True, aggregator=None, digits=(16, 2),
        help="Actual cost as a share of the estimated cost.")

    @api.model
    def _selection_boq_state(self):
        return self.env['construction.boq']._fields['state']._description_selection(self.env)

    @api.model
    def _selection_discipline(self):
        return self.env['construction.work.type']._fields['discipline']._description_selection(
            self.env)

    # --- the view -----------------------------------------------------------

    @api.model
    def _construction_has_certificates(self):
        """The certificates can be read per BOQ item only when both the
        payment certificates and the subcontract-to-bill link are installed."""
        env = self.env
        return ('construction.request.certificate.line' in env
                and 'construction.subcontract.item' in env
                and 'boq_line_id' in env['construction.subcontract.item']._fields
                and 'certificate_payable' in env['construction.request']._fields)

    @api.model
    def _construction_subcontract_query(self):
        if not self._construction_has_certificates():
            return SQL("SELECT NULL::integer AS boq_line_id, "
                       "0::numeric AS amount WHERE FALSE")
        return SQL("""
            SELECT si.boq_line_id,
                   SUM(cl.amount * r.certificate_payable / r.certificate_gross) AS amount
              FROM construction_request_certificate_line cl
              JOIN construction_request r ON r.id = cl.request_id
              JOIN construction_subcontract_item si ON si.id = cl.item_id
             WHERE r.state = 'approved'
               AND si.boq_line_id IS NOT NULL
               AND NOT COALESCE(cl.is_retention_release, FALSE)
               AND COALESCE(r.certificate_gross, 0) <> 0
               AND NOT EXISTS (
                       SELECT 1 FROM construction_request_certificate_line adv
                        WHERE adv.request_id = r.id AND adv.is_advance_payment)
             GROUP BY si.boq_line_id
        """)

    @api.model
    def _construction_query(self):
        return SQL("""
            WITH materials AS (
                -- Odoo 20 signs a move's value (an issue is negative, a
                -- return positive): the cost is its opposite either way.
                SELECT m.construction_boq_line_id AS boq_line_id,
                       SUM(CASE
                           WHEN dst.usage = 'production' AND src.usage <> 'production'
                               THEN -m.value
                           WHEN src.usage = 'production' AND dst.usage <> 'production'
                               THEN -m.value
                           ELSE 0 END) AS amount
                  FROM stock_move m
                  JOIN stock_location src ON src.id = m.location_id
                  JOIN stock_location dst ON dst.id = m.location_dest_id
                 WHERE m.state = 'done' AND m.construction_boq_line_id IS NOT NULL
                 GROUP BY m.construction_boq_line_id
            ), purchases AS (
                SELECT aml.construction_boq_line_id AS boq_line_id,
                       SUM(aml.balance) AS amount
                  FROM account_move_line aml
                  JOIN account_move am ON am.id = aml.move_id
                  LEFT JOIN product_product pp ON pp.id = aml.product_id
                  LEFT JOIN product_template pt ON pt.id = pp.product_tmpl_id
                 WHERE am.state = 'posted'
                   AND am.move_type IN ('in_invoice', 'in_refund', 'in_receipt')
                   AND aml.display_type = 'product'
                   AND aml.construction_boq_line_id IS NOT NULL
                   AND NOT COALESCE(pt.is_storable, FALSE)
                 GROUP BY aml.construction_boq_line_id
            ), subcontract AS (
                %(subcontract)s
            ), amounts AS (
                SELECT l.id,
                       l.code,
                       l.boq_id,
                       b.state AS boq_state,
                       l.section_id,
                       l.section_sequence,
                       l.sequence,
                       l.project_id,
                       l.company_id,
                       c.currency_id,
                       l.work_type_id,
                       l.discipline,
                       COALESCE(l.amount_cost, 0) AS amount_estimated,
                       COALESCE(mat.amount, 0) AS amount_materials,
                       COALESCE(pur.amount, 0) AS amount_purchases,
                       COALESCE(sub.amount, 0) AS amount_subcontract
                  FROM construction_boq_line l
                  JOIN construction_boq b ON b.id = l.boq_id
                  JOIN res_company c ON c.id = l.company_id
                  LEFT JOIN materials mat ON mat.boq_line_id = l.id
                  LEFT JOIN purchases pur ON pur.boq_line_id = l.id
                  LEFT JOIN subcontract sub ON sub.boq_line_id = l.id
                 WHERE l.display_type IS NULL
                   AND b.active
                   AND b.state <> 'cancelled'
            )
            SELECT a.*,
                   a.id AS boq_line_id,
                   a.amount_materials + a.amount_purchases + a.amount_subcontract
                       AS amount_actual,
                   a.amount_estimated
                       - (a.amount_materials + a.amount_purchases + a.amount_subcontract)
                       AS amount_remaining,
                   CASE WHEN a.amount_estimated <> 0
                        THEN (a.amount_materials + a.amount_purchases
                              + a.amount_subcontract) * 100.0 / a.amount_estimated
                        ELSE 0 END AS used_percent
              FROM amounts a
        """, subcontract=self._construction_subcontract_query())

    def init(self):
        drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(SQL("CREATE OR REPLACE VIEW %s AS (%s)",
                                SQL.identifier(self._table), self._construction_query()))

    def _register_hook(self):
        """Rebuild the view when what it can read has changed under it.

        The certificates are read only when the subcontract modules are
        there, and those can be installed after this one, or removed - and
        removing a table drops every view that reads it. Either way the view
        is put right the next time the registry loads, instead of reading
        nothing until somebody thinks of updating this module.
        """
        super()._register_hook()
        cr = self.env.cr
        cr.execute(
            "SELECT definition FROM pg_views "
            "WHERE viewname = %s AND schemaname = current_schema()",
            [self._table])
        row = cr.fetchone()
        reads_certificates = bool(row) and 'construction_request_certificate_line' in row[0]
        if row and reads_certificates == self._construction_has_certificates():
            return
        _logger.info("construction_store: rebuilding %s (%s)", self._table,
                     "it was dropped" if not row else
                     "the subcontract certificates came or went")
        self.init()
