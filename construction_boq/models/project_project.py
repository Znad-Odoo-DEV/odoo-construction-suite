# -*- coding: utf-8 -*-
"""The project, told about its bill.

One approved bill is the live one. Everything downstream - the programme, the
progress, the margin on a subcontract - reads that one, so the project answers
the question directly rather than every screen searching for it again.
"""
from odoo import api, fields, models


class ProjectProject(models.Model):
    _inherit = 'project.project'

    construction_boq_ids = fields.One2many('construction.boq', 'project_id', string="Bills")
    construction_boq_count = fields.Integer(
        string="Number of Bills", compute='_compute_construction_boq', store=True,
    )
    construction_boq_id = fields.Many2one(
        'construction.boq', string="Approved Bill", compute='_compute_construction_boq',
        store=True,
        help="The one revision the job is being measured against.",
    )
    construction_boq_amount = fields.Monetary(
        string="Bill Value", compute='_compute_construction_boq', store=True,
        currency_field='currency_id',
    )
    # The budget beside the spend. The bill says what the job should cost,
    # item by item; the analytic account says what it has cost so far, through
    # every bill, purchase, payroll entry and petty cash receipt charged to
    # the project. Neither figure is typed here: one is the approved bill's
    # cost total, the other is read off the analytic lines each time.
    construction_boq_cost = fields.Monetary(
        string="Budgeted Cost", compute='_compute_construction_boq', store=True,
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
        help="The cost total of the approved bill.",
    )
    construction_actual_cost = fields.Monetary(
        string="Actual Cost", compute='_compute_construction_actual_cost',
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
        help="Every cost posted to the project's analytic account so far: "
             "supplier and subcontractor bills, payroll, petty cash and the "
             "materials issued from its stores, less refunds, returns and "
             "transfers out. Revenue is not counted.",
    )
    construction_cost_remaining = fields.Monetary(
        string="Budget Remaining", compute='_compute_construction_actual_cost',
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
        help="Budgeted cost less actual cost. Negative means the job has "
             "already cost more than it was priced to.",
    )

    construction_revised_contract_value = fields.Monetary(
        string="Revised Contract Value", compute='_compute_construction_revised_contract_value',
        currency_field='currency_id',
        groups='construction_project.group_project_manager',
        help="The contract value plus the amounts of the project's approved "
             "Variation Orders. A Variation Order that is still being reviewed, "
             "rejected or cancelled adds nothing. The contract value typed on "
             "the project is never changed.",
    )

    @api.depends('construction_contract_value')
    def _compute_construction_revised_contract_value(self):
        """Contract value + approved Variation Orders, read when asked.

        The source is the request's own amount ("the sum asked for ... a
        variation order"), not the priced items of the Variations bill: the
        request is what was reviewed and approved, while items are priced on
        the bill before the VO is approved and an approved VO may not be
        priced yet. Not stored: requests change state without waking the
        project. sudo, because a project manager need not read requests.
        """
        approved = {}
        if self.ids:
            for project, total in self.env['construction.request'].sudo()._read_group(
                    [('project_id', 'in', self.ids), ('type_code', '=', 'VO'),
                     ('state', '=', 'approved')],
                    ['project_id'], ['amount:sum']):
                approved[project.id] = total
        for project in self:
            project.construction_revised_contract_value = (
                (project.construction_contract_value or 0.0)
                + approved.get(project._origin.id or project.id, 0.0))

    @api.depends('construction_boq_ids', 'construction_boq_ids.state',
                 'construction_boq_ids.amount_total', 'construction_boq_ids.amount_cost')
    def _compute_construction_boq(self):
        for project in self:
            approved = project.construction_boq_ids.filtered(
                lambda boq: boq.state == 'approved')[:1]
            project.construction_boq_count = len(project.construction_boq_ids)
            project.construction_boq_id = approved
            project.construction_boq_amount = approved.amount_total
            project.construction_boq_cost = approved.amount_cost

    @api.depends('account_id', 'construction_boq_cost')
    def _compute_construction_actual_cost(self):
        """What the job has cost, read off the analytic account.

        Not stored: analytic lines arrive from every application all day, and
        none of them knows to wake this field. Read when asked, it is always
        right. sudo, because a project manager may read the project without
        being allowed to read the ledger behind it.

        The cost is minus the sum of the account's cost lines, whatever their
        sign. A cost comes back as a positive line - a vendor refund,
        materials returned from site, the giving side of a transfer to
        another job's store, a penalty taken off a subcontractor - and
        counting only the negative lines left every one of those out: a
        transfer between two jobs was cost to both. The cost lines are:

        - those on an expense account (internal group "expense": direct
          costs, expenses, depreciation), from bills, payroll and petty cash;
        - those with no financial account at all: the stock moves Odoo
          values on the project, timesheets and other analytic entries.

        Lines on an income account are revenue. Lines on a balance sheet
        account are neither: a stocked purchase is an asset until it is
        issued, and the issue has its own line.
        """
        Line = self.env['account.analytic.line'].sudo()
        spent = {}
        accounts = self.mapped('account_id')
        if accounts:
            for account, total in Line._read_group(
                    [('account_id', 'in', accounts.ids),
                     '|', ('general_account_id', '=', False),
                     ('general_account_id.internal_group', 'in', ['expense'])],
                    ['account_id'], ['amount:sum']):
                spent[account.id] = -total
        for project in self:
            actual = spent.get(project.account_id.id, 0.0)
            project.construction_actual_cost = actual
            project.construction_cost_remaining = (project.construction_boq_cost or 0.0) - actual

    def action_open_boq(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Bills of %s", self.display_name),
            'res_model': 'construction.boq',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
            'view_mode': 'list,form',
        }
