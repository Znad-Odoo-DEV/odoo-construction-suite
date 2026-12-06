# -*- coding: utf-8 -*-
"""A measurement: what was executed on the job between two dates.

This is the record the whole application exists to make possible. A quantity
measured against a priced item in a named zone is the only thing that turns
work on a site into money, and once it exists everything else is arithmetic:
what has been earned, what should have been earned by now, what is left.

Nobody types a percentage anywhere in here. The percentage is the quantity
divided by what the bill says, which is why two people cannot disagree about
how far along a wall is.
"""
import secrets
from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import format_date, formatLang

# A status is changed by the buttons, which check who may press them, and by
# nothing else. The buttons write with this key in the context; it is made when
# the server starts and a client cannot send it, so a write of the status over
# RPC (the engineer has write on the sheet to fill it in) is refused.
_ACTION_KEY = 'construction_progress_period_action'
_ACTION_TOKEN = secrets.token_hex(16)
_STATE_FIELDS = frozenset({'state', 'approved_by', 'approved_on'})
# the opening measurement's own figures, changed on a draft only
_OPENING_FIELDS = frozenset({'is_opening', 'opening_billed_amount'})

class ConstructionProgressPeriod(models.Model):
    _name = 'construction.progress.period'
    _description = "Progress Measurement"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'project_id, date_to desc, id desc'
    _check_company_auto = True

    name = fields.Char(
        string="Reference", required=True, copy=False, readonly=True,
        default=lambda self: self.env._("New"), tracking=True,
    )
    project_id = fields.Many2one(
        'project.project', string="Project", required=True, index=True,
        tracking=True, ondelete='cascade',
        domain="[('is_construction', '=', True)]",
    )
    boq_id = fields.Many2one(
        'construction.boq', string="Bill of Quantities",
        compute='_compute_boq_id', store=True, readonly=False,
        check_company=True,
        domain="[('project_id', '=', project_id)]",
        help="What the measurement is priced against. It follows the project's "
             "approved bill, and stays where it was once the measurement is "
             "approved - so an old measurement keeps the rates it was made at.",
    )
    sequence_no = fields.Integer(
        string="Measurement No.", copy=False, readonly=True, index=True,
    )
    date_from = fields.Date(string="From", required=True, tracking=True)
    date_to = fields.Date(
        string="To", required=True, tracking=True, index=True,
        default=fields.Date.context_today,
    )
    state = fields.Selection(
        [
            ('draft', "Draft"),
            ('submitted', "Submitted"),
            ('approved', "Approved"),
            ('rejected', "Rejected"),
        ],
        string="Status", default='draft', required=True, copy=False,
        tracking=True, index=True,
    )
    approved_by = fields.Many2one(
        'res.users', string="Approved by", readonly=True, copy=False,
    )
    approved_on = fields.Date(string="Approved on", readonly=True, copy=False)
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True,
        compute='_compute_company_id', store=True, readonly=False,
        precompute=True,
        help="The project's company. A measurement is the job's, so it is "
             "never filed under another company than the job itself.",
    )
    currency_id = fields.Many2one(
        'res.currency', string="Currency", required=True,
        default=lambda self: self.env.company.currency_id,
    )
    note = fields.Html(string="Notes")
    is_opening = fields.Boolean(
        string="Opening Measurement", copy=False, tracking=True,
        help="The work done before client billing started in Odoo, up to the "
             "end date of this measurement, and billed outside Odoo. It counts "
             "as earned work, so later certificates show it as previous work, "
             "but it is never invoiced. A project has one, and it comes "
             "before every other measurement.",
    )
    opening_billed_amount = fields.Monetary(
        string="Billed Before Odoo", copy=False, tracking=True,
        currency_field='currency_id',
        help="The work, before tax, that was billed outside Odoo up to the end "
             "date of the opening measurement. The month-end revenue accrual "
             "counts it as billed.",
    )

    line_ids = fields.One2many(
        'construction.progress.line', 'period_id', string="Measured Work", copy=True,
    )
    line_count = fields.Integer(
        string="Number of Lines", compute='_compute_amounts', store=True,
    )

    amount_period = fields.Monetary(
        string="This Period", compute='_compute_amounts', store=True,
        currency_field='currency_id', tracking=True,
        help="What was executed between the two dates, at bill rates.",
    )
    # not stored, for the same reason as on the line: correcting an earlier
    # sheet has to change these, and a stored figure would have to be chased
    amount_previous = fields.Monetary(
        string="Previously", compute='_compute_cumulative',
        currency_field='currency_id',
    )
    amount_cumulative = fields.Monetary(
        string="To Date", compute='_compute_cumulative',
        currency_field='currency_id',
    )
    percent_complete = fields.Float(
        string="Complete %", compute='_compute_cumulative',
        help="Value earned to date over the bill total. It is a division, so "
             "nobody can disagree with it.",
    )
    is_over_measured = fields.Boolean(
        string="Over Measured", compute='_compute_over_measure',
        help="Something on the sheet takes an item, or a zone of it, past "
             "what the bill allows.",
    )
    over_measure_warning = fields.Text(
        string="Over the Bill", compute='_compute_over_measure',
        help="Each item this sheet takes past the bill, and by how much.",
    )

    _period_dates = models.Constraint(
        'CHECK(date_to >= date_from)',
        "A measurement cannot end before it starts.",
    )

    @api.constrains('project_id', 'boq_id', 'date_from', 'date_to', 'state')
    def _check_no_overlap(self):
        """Two sheets of one bill never cover the same day: the Previously
        column and the month-end accrual would count that work twice. A
        rejected sheet claims nothing, so it is left out."""
        for period in self:
            if (period.state == 'rejected' or not period.date_from
                    or not period.date_to):
                continue
            other = self.sudo().search([
                ('id', '!=', period.id),
                ('project_id', '=', period.project_id.id),
                ('boq_id', '=', period.boq_id.id),
                ('state', '!=', 'rejected'),
                ('date_from', '<=', period.date_to),
                ('date_to', '>=', period.date_from),
            ], order='date_from', limit=1)
            if other:
                raise ValidationError(self.env._(
                    "%(period)s (%(start)s to %(end)s) overlaps %(other)s "
                    "(%(other_start)s to %(other_end)s) of the same job. "
                    "Measurements must not share a day.",
                    period=period.name,
                    start=format_date(self.env, period.date_from),
                    end=format_date(self.env, period.date_to),
                    other=other.name,
                    other_start=format_date(self.env, other.date_from),
                    other_end=format_date(self.env, other.date_to)))

    @api.constrains('is_opening', 'project_id', 'date_from', 'date_to', 'state')
    def _check_opening(self):
        """One opening measurement per job, and the first of its sheets. A
        rejected sheet claims nothing, so it is left out."""
        for period in self:
            if (period.state == 'rejected' or not period.project_id
                    or not period.date_from or not period.date_to):
                continue
            others = self.sudo().search([
                ('id', '!=', period.id),
                ('project_id', '=', period.project_id.id),
                ('state', '!=', 'rejected'),
            ])
            if period.is_opening:
                second = others.filtered('is_opening')[:1]
                if second:
                    raise ValidationError(self.env._(
                        "%(period)s cannot be the opening measurement: "
                        "%(other)s of the same job already is. A job has one.",
                        period=period.name, other=second.name))
                later = others.filtered(
                    lambda other: other.date_from <= period.date_to)[:1]
                if later:
                    raise ValidationError(self.env._(
                        "The opening measurement %(period)s must end before "
                        "every other measurement of the job starts, but "
                        "%(other)s starts on %(start)s.",
                        period=period.name, other=later.name,
                        start=format_date(self.env, later.date_from)))
            else:
                opening = others.filtered(
                    lambda other: other.is_opening
                    and other.date_to >= period.date_from)[:1]
                if opening:
                    raise ValidationError(self.env._(
                        "%(period)s starts on %(start)s, before the opening "
                        "measurement %(other)s ends. The opening measurement "
                        "comes first.",
                        period=period.name,
                        start=format_date(self.env, period.date_from),
                        other=opening.name))

    @api.depends('project_id')
    def _compute_company_id(self):
        for period in self:
            period.company_id = (period.project_id.company_id
                                 or period.company_id or self.env.company)

    @api.depends('project_id.construction_boq_id', 'state')
    def _compute_boq_id(self):
        for period in self:
            if not period.boq_id and period.state == 'draft':
                period.boq_id = period.project_id.construction_boq_id

    @api.depends('line_ids.amount_period')
    def _compute_amounts(self):
        for period in self:
            period.line_count = len(period.line_ids)
            period.amount_period = sum(period.line_ids.mapped('amount_period'))

    @api.depends('amount_period', 'date_to', 'project_id',
                 'boq_id.amount_total')
    def _compute_cumulative(self):
        """What this sheet stands on: every approved measurement of the job
        before it.

        Read off the earlier measurements themselves, not off this sheet's own
        lines. A sheet carries only the items somebody put on it, and an item
        measured last month and not this month was still measured - adding up
        this sheet's own Previously column left it out, and the job looked less
        far along than it was.
        """
        before = defaultdict(list)
        if self.project_id:
            for other in self.search([
                ('project_id', 'in', self.project_id.ids),
                ('state', '=', 'approved'),
            ]):
                before[other.project_id.id].append(other)
        for period in self:
            day = period.date_to
            period.amount_previous = sum(
                other.amount_period
                for other in before.get(period.project_id.id, ())
                if day and other.date_to < day
                and other.id != period._origin.id)
            period.amount_cumulative = (
                period.amount_previous + period.amount_period)
            total = period.boq_id.amount_total
            period.percent_complete = (
                period.amount_cumulative / total * 100.0 if total else 0.0)

    @api.depends('line_ids.is_over_measured', 'line_ids.quantity_over')
    def _compute_over_measure(self):
        """What the sheet takes past the bill, item by item, in words.

        Twice for one item when it is past the bill both in a zone and as a
        whole, because those are two different things to check on site; once
        for the whole item however many of its zones it is on.
        """
        digits = self.env['decimal.precision'].precision_get('Product Unit')

        def qty(value, line):
            return "%s %s" % (formatLang(self.env, value, digits=digits),
                              line.uom_id.name or '')

        for period in self:
            over = period.line_ids.filtered('is_over_measured')
            messages, whole_items = [], set()
            for line in over:
                item = line.boq_line_id
                if (line.quantity_contract > 0 and line.quantity_cumulative
                        > line.quantity_contract):
                    messages.append(self.env._(
                        "%(item)s in %(zone)s: %(done)s to date against "
                        "%(allowed)s on the bill, %(over)s over.",
                        item=item.display_name,
                        zone=line.zone_id.name or self.env._("the whole job"),
                        done=qty(line.quantity_cumulative, line),
                        allowed=qty(line.quantity_contract, line),
                        over=qty(line.quantity_cumulative
                                 - line.quantity_contract, line)))
                if (item.id not in whole_items and item.quantity > 0
                        and line.quantity_item_to_date > item.quantity):
                    whole_items.add(item.id)
                    messages.append(self.env._(
                        "%(item)s, all zones together: %(done)s to date "
                        "against %(allowed)s on the bill, %(over)s over.",
                        item=item.display_name,
                        done=qty(line.quantity_item_to_date, line),
                        allowed=qty(item.quantity, line),
                        over=qty(line.quantity_item_to_date - item.quantity,
                                 line)))
            period.is_over_measured = bool(over)
            period.over_measure_warning = "\n".join(messages) or False

    def _check_state_write(self, vals_list):
        """Refuse a change of status that did not come from a button."""
        if (self.env.su
                or self.env.context.get(_ACTION_KEY) == _ACTION_TOKEN):
            return
        for vals in vals_list:
            if _STATE_FIELDS & set(vals):
                raise AccessError(self.env._(
                    "The status of a measurement is changed with its "
                    "buttons, not by writing on it."))

    def _action_write(self, vals):
        """What the buttons write the status with."""
        return self.with_context(
            **{_ACTION_KEY: _ACTION_TOKEN}).write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        self._check_state_write([
            {key: value for key, value in vals.items()
             if key in _STATE_FIELDS and (key != 'state' or value != 'draft')
             and value}
            for vals in vals_list])
        # the last number given to each project in this same call, so two
        # sheets of one job created together do not both become No. 1
        numbered = {}
        project_company = {
            project.id: project.company_id.id
            for project in self.env['project.project'].browse(
                {vals['project_id'] for vals in vals_list
                 if vals.get('project_id')})
        }
        for vals in vals_list:
            if vals.get('name', self.env._("New")) == self.env._("New"):
                company_id = (vals.get('company_id')
                              or project_company.get(vals.get('project_id'))
                              or self.env.company.id)
                vals['name'] = self.env['ir.sequence'].with_company(
                    company_id).next_by_code('construction.progress.period') \
                    or self.env._("New")
            project_id = vals.get('project_id')
            if project_id and not vals.get('sequence_no'):
                if project_id not in numbered:
                    last = self.search([('project_id', '=', project_id)],
                                       order='sequence_no desc', limit=1)
                    numbered[project_id] = last.sequence_no
                numbered[project_id] += 1
                vals['sequence_no'] = numbered[project_id]
        return super().create(vals_list)

    # What a sheet is: the job, the bill and the dates. Once it has been
    # submitted these are what the client was told, and every later sheet
    # reads its Previously column off them.
    _LOCKED_FIELDS = frozenset({
        'project_id', 'boq_id', 'date_from', 'date_to', 'company_id',
        'currency_id', 'line_ids',
    })

    def write(self, vals):
        self._check_state_write([vals])
        if _OPENING_FIELDS & set(vals):
            closed = self.filtered(lambda period: period.state != 'draft')
            if closed:
                raise UserError(self.env._(
                    "%s is no longer a draft. Reset it to draft before "
                    "changing its opening measurement figures.",
                    ", ".join(closed.mapped('display_name'))))
        if self._LOCKED_FIELDS & set(vals):
            closed = self.filtered(lambda period: period.state != 'draft')
            if closed:
                raise UserError(self.env._(
                    "%s is no longer a draft. Reset it to draft before "
                    "changing its job, bill, dates or lines.",
                    ", ".join(closed.mapped('display_name'))))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_approved(self):
        """An approved measurement is money the job has claimed. It is reset to
        draft first, which checks that nothing later stands on it."""
        approved = self.filtered(lambda period: period.state == 'approved')
        if approved:
            raise UserError(self.env._(
                "%s is approved. Reset it to draft before deleting it.",
                ", ".join(approved.mapped('display_name'))))

    @api.depends('name', 'sequence_no', 'date_to')
    def _compute_display_name(self):
        for period in self:
            period.display_name = self.env._(
                "%(name)s (No. %(number)s to %(date)s)",
                name=period.name or '', number=period.sequence_no or 0,
                date=format_date(self.env, period.date_to) or '')

    # --- what happens to it -------------------------------------------------

    def _check_manager(self, message):
        """A hidden button is not a rule.

        A site engineer has to be able to write on this record to fill it in,
        so nothing in the access rights stops them calling the method the
        button is on. The rule lives here, where it cannot be got round.
        """
        if not self.env.user.has_group('construction_project.group_project_manager'):
            raise AccessError(message)

    def _may_submit_over_measured(self):
        """Who may submit a sheet that takes the bill past its quantities.

        The one place this is decided. A re-measure can genuinely exceed the
        tender, and somebody answerable for the job has to say so: the
        project's own manager, or a project / commercial manager of these
        applications. A site engineer cannot.
        """
        self.ensure_one()
        user = self.env.user
        return (user == self.project_id.user_id
                or user.has_group('construction_project.group_project_manager'))

    @api.model
    def _construction_unapproved_variations(self, items):
        """The Variation items whose Variation Order is not approved yet.

        Owner's rule (2026-11-28): a variation is measured only once its VO is
        approved. The VO is read above the user's rights: an engineer who may
        not open the request still needs the answer."""
        items = items.sudo()
        if 'is_variation' not in items._fields:
            return items.browse()
        return items.filtered(
            lambda item: item.is_variation and item.vo_state != 'approved')

    def action_submit(self):
        for period in self:
            if period.state != 'draft':
                raise UserError(self.env._(
                    "%s is not a draft.", period.display_name))
            if not period.line_ids:
                raise UserError(self.env._(
                    "%s has nothing measured on it.", period.display_name))
            measured = period.line_ids.filtered('quantity').boq_line_id
            waiting = self._construction_unapproved_variations(measured)
            if waiting:
                raise UserError(self.env._(
                    "%(sheet)s measures Variation items whose Variation Order "
                    "is not approved yet. Approve the order first, or leave "
                    "them at nought:\n%(items)s",
                    sheet=period.display_name,
                    items="\n".join(waiting.mapped('display_name'))))
            if (period.is_over_measured
                    and not period._may_submit_over_measured()):
                raise UserError(self.env._(
                    "%(sheet)s claims more than the bill allows, in total and "
                    "not only this period. Only the project manager can "
                    "submit it:\n%(items)s",
                    sheet=period.display_name,
                    items=period.over_measure_warning))
        over = self.filtered('is_over_measured')
        # read before the state changes, so the record says what was accepted
        warnings = {period.id: period.over_measure_warning for period in over}
        self._action_write({'state': 'submitted'})
        for period in over:
            period.message_post(body=Markup("<p>%s</p><ul>%s</ul>") % (
                self.env._("Submitted past the bill by %s:",
                           self.env.user.name),
                Markup().join(Markup("<li>%s</li>") % text
                              for text in warnings[period.id].splitlines())))
        return True

    def _later_approved(self):
        """Approved measurements of the same job that end after this one.

        Each of them read its Previously column off this one, so this one
        cannot change state underneath them.
        """
        if not self:
            return self.browse()
        # one question for the lot: the earliest end date in hand per job
        first_day = {}
        for period in self:
            day = first_day.get(period.project_id.id)
            first_day[period.project_id.id] = (
                period.date_to if day is None else min(day, period.date_to))
        return self.search([
            ('project_id', 'in', self.project_id.ids),
            ('state', '=', 'approved'),
            ('id', 'not in', self.ids),
        ]).filtered(lambda other: other.date_to > first_day[other.project_id.id])

    def action_approve(self):
        """Approve in the order the work was done.

        Approving an earlier sheet after a later one would change what the
        later one was measured against, after it had been approved - the same
        thing reopening an earlier sheet is refused for.
        """
        self._check_manager(self.env._(
            "Only a project manager can approve a measurement."))
        for period in self:
            if period.state != 'submitted':
                raise UserError(self.env._(
                    "%s has not been submitted.", period.display_name))
        later = self._later_approved()
        if later:
            raise UserError(self.env._(
                "There are approved measurements after this one: %s. Approving "
                "it now would change what they were measured against; reset "
                "them to draft first.",
                ", ".join(later.mapped('display_name'))))
        self._action_write({
            'state': 'approved',
            'approved_by': self.env.user.id,
            'approved_on': fields.Date.context_today(self),
        })
        return True

    def action_reject(self):
        """Only a submitted sheet can be rejected.

        The button only shows on one, but the method did not check: rejecting
        an approved sheet took it out of the job's figures without the check
        that reopening one makes.
        """
        self._check_manager(self.env._(
            "Only a project manager can reject a measurement."))
        for period in self:
            if period.state != 'submitted':
                raise UserError(self.env._(
                    "%s has not been submitted.", period.display_name))
        self._action_write({'state': 'rejected'})
        return True

    def action_reset_to_draft(self):
        self._check_manager(self.env._(
            "Only a project manager can reopen a measurement."))
        # only an approved sheet has anything standing on it; a submitted or
        # rejected one can always go back to draft
        later = self.filtered(
            lambda period: period.state == 'approved')._later_approved()
        if later:
            raise UserError(self.env._(
                "There are approved measurements after this one: %s. Reopening "
                "it would change what they were measured against.",
                ", ".join(later.mapped('display_name'))))
        self._action_write({'state': 'draft', 'approved_by': False,
                            'approved_on': False})
        return True

    def action_generate_lines(self):
        """Put every priced item of the bill on the sheet, once, at nought.

        A site engineer should be filling in quantities, not looking items up.
        Items already on the sheet are left alone, so it can be run again after
        the bill grows.
        """
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(self.env._(
                "Only a draft measurement can be filled in."))
        if not self.boq_id:
            raise UserError(self.env._(
                "%s does not say which bill it is measured against.",
                self.display_name))
        existing = {(line.boq_line_id.id, line.zone_id.id)
                    for line in self.line_ids}
        to_make = []
        items = self.boq_id.line_ids.filtered(lambda l: not l.display_type)
        # a Variation item waits for its order's approval before it is measured
        items -= self._construction_unapproved_variations(items).sudo(False)
        for item in items:
            if item.zone_ids:
                # measured where the take-off placed it
                for split in item.zone_ids:
                    if (item.id, split.zone_id.id) not in existing:
                        to_make.append({
                            'period_id': self.id,
                            'boq_line_id': item.id,
                            'zone_id': split.zone_id.id,
                        })
            elif (item.id, False) not in existing:
                to_make.append({'period_id': self.id,
                                'boq_line_id': item.id})
        # one create for the whole bill, not one per item
        made = self.env['construction.progress.line'].create(to_make)
        self.message_post(body=self.env._(
            "%s lines put on the sheet from the bill.", len(made)))
        return True

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Measured on %s", self.display_name),
            'res_model': 'construction.progress.line',
            'domain': [('period_id', '=', self.id)],
            'context': {'default_period_id': self.id},
            'view_mode': 'list,form',
        }
