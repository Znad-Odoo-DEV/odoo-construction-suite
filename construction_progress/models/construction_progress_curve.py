# -*- coding: utf-8 -*-
"""The S-curve: what the baseline said would be earned, beside what was.

Two lines, month by month and cumulated by the graph. The earned line is the
value on the approved measurements, at the date each one ends. The planned line
is the baseline programme: each working activity's share of the bill run out
evenly between its baseline dates, the same straight line the programme's own
Should Have Earned figure is drawn from.

The planned line is the activity's weight times the bill value, not the
activity's own value. When a programme covers less than the whole bill, the
measurements still earn the whole bill, and a planned line that stopped at the
programmed part would show any job finishing as ahead of plan.

Without the planned line the old S-curve was one line with nothing to compare
it to, which is a progress chart, not an S-curve.

Read straight off the stored figures rather than kept as rows of its own, so it
cannot disagree with the measurements or the programme it is drawn from.
"""
from odoo import fields, models
from odoo.tools import SQL


class ConstructionProgressCurve(models.Model):
    _name = 'construction.progress.curve'
    _description = "S-Curve"
    _auto = False
    _order = 'date, kind'

    kind = fields.Selection(
        [('planned', "Planned"), ('earned', "Earned")],
        string="Curve", readonly=True,
    )
    date = fields.Date(string="Date", readonly=True)
    project_id = fields.Many2one(
        'project.project', string="Project", readonly=True)
    programme_id = fields.Many2one(
        'construction.programme', string="Programme", readonly=True)
    work_type_id = fields.Many2one(
        'construction.work.type', string="Work Type", readonly=True)
    company_id = fields.Many2one(
        'res.company', string="Company", readonly=True)
    currency_id = fields.Many2one(
        'res.currency', string="Currency", readonly=True)
    amount = fields.Monetary(
        string="Value", currency_field='currency_id', readonly=True)

    _depends = {
        'construction.progress.line': [
            'amount_period', 'state', 'date_to', 'project_id', 'company_id',
            'work_type_id', 'period_id',
        ],
        'construction.progress.period': ['currency_id'],
        'construction.programme.activity': [
            'amount_planned', 'is_summary', 'date_start', 'date_finish',
            'date_start_baseline', 'date_finish_baseline', 'programme_id',
            'project_id', 'company_id', 'work_type_id',
        ],
        'construction.programme': ['state', 'amount_planned', 'boq_id', 'currency_id'],
        'construction.boq': ['amount_total'],
    }

    @property
    def _table_sql(self):
        # Planned: one row per working activity and calendar month it spans,
        # worth the days of that month it covers over all of its days. Summary
        # activities are left out because their children already carry the
        # money. Earned: one row per approved measurement line.
        # Odoo 20 reads this as a table expression, so the query is bracketed.
        return SQL("""(
            SELECT row_number() OVER (
                       ORDER BY curve.date, curve.kind, curve.project_id
                   ) AS id,
                   curve.*
              FROM (
                    SELECT 'earned' AS kind,
                           line.date_to AS date,
                           line.project_id AS project_id,
                           NULL::integer AS programme_id,
                           line.work_type_id AS work_type_id,
                           line.company_id AS company_id,
                           period.currency_id AS currency_id,
                           line.amount_period AS amount
                      FROM construction_progress_line line
                      JOIN construction_progress_period period
                        ON period.id = line.period_id
                     WHERE line.state = 'approved'
                 UNION ALL
                    SELECT 'planned' AS kind,
                           month.start::date AS date,
                           activity.project_id,
                           programme.id,
                           activity.work_type_id,
                           activity.company_id,
                           programme.currency_id,
                           CASE WHEN COALESCE(programme.amount_planned, 0) <> 0
                                 AND COALESCE(boq.amount_total, 0) <> 0
                                THEN activity.amount_planned * boq.amount_total
                                     / programme.amount_planned
                                ELSE activity.amount_planned
                           END
                           * (LEAST(span.finish,
                                    (month.start + interval '1 month')::date - 1)
                              - GREATEST(span.start, month.start::date) + 1)
                           / (span.finish - span.start + 1)::numeric
                      FROM construction_programme_activity activity
                      JOIN construction_programme programme
                        ON programme.id = activity.programme_id
                 LEFT JOIN construction_boq boq ON boq.id = programme.boq_id
                CROSS JOIN LATERAL (
                           SELECT COALESCE(activity.date_start_baseline,
                                           activity.date_start) AS start,
                                  COALESCE(activity.date_finish_baseline,
                                           activity.date_finish) AS finish
                           ) span
                CROSS JOIN LATERAL generate_series(
                           date_trunc('month', span.start::timestamp),
                           date_trunc('month', span.finish::timestamp),
                           interval '1 month'
                           ) AS month(start)
                     WHERE programme.state = 'baseline'
                       AND NOT COALESCE(activity.is_summary, FALSE)
                       AND COALESCE(activity.amount_planned, 0) <> 0
                       AND span.start IS NOT NULL
                       AND span.finish >= span.start
                   ) curve
        )""")
