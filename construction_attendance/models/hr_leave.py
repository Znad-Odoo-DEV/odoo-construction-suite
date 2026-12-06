# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class HrLeave(models.Model):
    """Make an approved leave reach the attendance lines it covers.

    construction.attendance.line.on_leave is a STORED compute that reads hr.leave. Odoo
    only re-runs a stored compute when a field in its own @api.depends changes,
    and hr.leave is a different model entirely - so without this, approving a
    leave would change nothing at all: the lines would keep saying present, and
    the only way to notice would be the payroll at the end of the month.

    So every write that can move a leave day - the state, the dates, the type,
    the employee - marks the lines it touches for recomputation. Both sides are
    collected on a write, because moving a leave from one week to another has
    to release the days it left as well as claim the days it arrived on.
    """
    _inherit = 'hr.leave'

    # The fields that decide whether a given day is a leave day. A write
    # touching none of them cannot change any line, so it costs nothing.
    _CONSTRUCTION_ON_LEAVE_TRIGGERS = (
        'state', 'request_date_from', 'request_date_to',
        'employee_id', 'work_entry_type_id',
    )

    # ------------------------------------------------------------------
    # What HR confirms before the second approval
    #
    # On a type that writes to accounts on its second approval, HR states
    # how many leave salaries the employee is eligible for and whether an air
    # ticket is due. The email to accounts carries both, so they are asked
    # for from the moment the request is submitted until it is approved, and
    # stay on the request, read-only, once it is.
    # ------------------------------------------------------------------
    _CONSTRUCTION_HR_CONFIRMATION = frozenset(('construction_leave_salaries', 'construction_air_ticket'))

    construction_leave_salaries = fields.Float(
        string="Eligible Leave Salaries", digits=(16, 2), copy=False, tracking=True,
        help="Filled in by HR: how many leave salaries the employee is "
             "eligible for. Sent to accounts with the second approval.")
    construction_air_ticket = fields.Selection(
        [('yes', "Yes"), ('no', "No")], string="Entitled to an Air Ticket",
        copy=False, tracking=True,
        help="Filled in by HR. Sent to accounts with the second approval.")
    construction_hr_confirmation_shown = fields.Boolean(
        compute='_compute_construction_hr_confirmation', export_string_translation=False)
    construction_hr_confirmation_editable = fields.Boolean(
        compute='_compute_construction_hr_confirmation', export_string_translation=False)

    @api.depends('work_entry_type_id', 'state')
    @api.depends_context('uid')
    def _compute_construction_hr_confirmation(self):
        is_officer = self.env.user.has_group('hr_holidays.group_hr_holidays_user')
        for leave in self:
            shown = bool(leave.work_entry_type_id.sudo().construction_second_approval_template_id)
            leave.construction_hr_confirmation_shown = shown
            leave.construction_hr_confirmation_editable = (
                shown and is_officer and leave.state in ('confirm', 'validate1'))

    def _construction_check_hr_confirmation_write(self):
        """Only HR - the Time Off officers - answer for HR.

        The view already shows the two fields read-only to everybody else;
        this is the same rule for a write that does not come from the view.
        """
        if self.env.su or self.env.context.get('leave_fast_create'):
            return
        if not self.env.user.has_group('hr_holidays.group_hr_holidays_user'):
            raise UserError(self.env._(
                "Only HR (Time Off Officers) can fill in the leave salaries "
                "and the air ticket."))

    def _construction_covered_lines(self):
        """The attendance lines whose day this leave covers, as it stands now."""
        Line = self.env['construction.attendance.line'].sudo()
        lines = Line.browse()
        for leave in self:
            employee = leave.employee_id
            start, stop = leave.request_date_from, leave.request_date_to
            if not (employee and start and stop):
                continue
            lines |= Line.search([
                ('hr_employee_id', '=', employee.id),
                ('date', '>=', start),
                ('date', '<=', stop),
            ])
        return lines

    def _construction_mark_on_leave_dirty(self, lines):
        if lines:
            self.env.add_to_compute(
                self.env['construction.attendance.line']._fields['on_leave'], lines)

    @api.model_create_multi
    def create(self, vals_list):
        leaves = super().create(vals_list)
        leaves._construction_mark_on_leave_dirty(leaves._construction_covered_lines())
        return leaves

    def write(self, vals):
        if self._CONSTRUCTION_HR_CONFIRMATION.intersection(vals):
            self._construction_check_hr_confirmation_write()
        if not any(name in vals for name in self._CONSTRUCTION_ON_LEAVE_TRIGGERS):
            return super().write(vals)
        # The days it covers BEFORE the write have to be recomputed too, or a
        # leave moved out of a week leaves that week still marked on leave.
        before = self._construction_covered_lines()
        result = super().write(vals)
        self._construction_mark_on_leave_dirty(before | self._construction_covered_lines())
        return result

    # ------------------------------------------------------------------
    # The email that goes with the first approval
    #
    # A leave whose type has a template (hr.work.entry.type
    # .construction_first_approval_template_id) is not approved by pressing Approve:
    # the press opens the email, and sending the email approves. So nobody
    # approves and then forgets to write, and nobody writes about a leave
    # that was not approved in the end.
    #
    # The same for the second approval, from "Second Approval", when the type
    # has a template for it (.construction_second_approval_template_id): the email to
    # accounts, and sending it gives the final approval. And only when a
    # person presses the button: what approves by code -
    # an import, a migration, a type that needs no approval - passes
    # check_state=False, leave_fast_create or runs as the system, and none of
    # those has anybody to show a window to.
    # ------------------------------------------------------------------
    def _construction_wanting_approval_email(self, check_state=True):
        """The leaves of ``self`` whose approval goes through the email."""
        context = self.env.context
        if (not check_state or self.env.su or context.get('construction_skip_approval_email')
                or context.get('leave_fast_create')):
            return self.browse()
        return self.filtered(lambda leave: leave._construction_approval_template() and (
            leave.can_validate if leave.state == 'validate1'
            else leave.can_approve or leave.can_validate))

    def _construction_approval_template(self):
        """The email the approval this request is waiting for sends, if any."""
        self.ensure_one()
        leave_type = self.work_entry_type_id.sudo()
        if self.state == 'confirm':
            return leave_type.construction_first_approval_template_id
        if self.state == 'validate1':
            return leave_type.construction_second_approval_template_id
        return self.env['mail.template']

    def action_approve(self, check_state=True):
        wanting = self._construction_wanting_approval_email(check_state)
        if not wanting:
            return super().action_approve(check_state=check_state)
        if len(self) > 1:
            # Approving several at once has no window to show each email in,
            # and approving them without it is the thing this exists to stop.
            raise UserError(self.env._(
                "%(count)s of these requests send an email when they are "
                "approved. Open each one and approve it from its own form.",
                count=len(wanting)))
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Send Email and Approve"),
            'res_model': 'construction.leave.approval.email',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_leave_id': self.id},
        }

    def construction_email_job_position(self):
        """The job position as the email prints it.

        The employee's job position. Nothing here may raise: a template that
        fails to render is a window that will not open.

        Public - no underscore - because the template calls it, and a
        template expression may not reach a name that starts with one.
        """
        self.ensure_one()
        record = self.sudo()
        return record.employee_id.job_id.name or record.employee_id.job_title or ''

    def _construction_approve_after_email(self):
        """The approval that sending the email gives: the first, and only it.

        Odoo's own Approve is not that for everybody. A Time Off officer is
        allowed to take a request from To Approve straight to Approved, and
        action_approve picks that whenever it is allowed - so an officer's
        press skips the second approval altogether, and the office would be
        written to about a leave that is already final.

        On a type with two approvals the first one is therefore asked for by
        name: the right to give it is checked here, and action_approve is
        told not to choose (check_state=False takes a two-approval request to
        Second Approval and nowhere else). It still runs the whole chain, so
        what other modules do on approval is done. A type with one approval
        has no second to protect and is approved the ordinary way.
        """
        self.ensure_one()
        leave = self.with_context(construction_skip_approval_email=True)
        if leave.validation_type != 'both':
            return leave.action_approve()
        if leave.state != 'confirm':
            raise UserError(self.env._(
                "This request is no longer waiting for its first approval - "
                "somebody has dealt with it in the meantime. Nothing was sent."))
        leave._check_approval_update('validate1')
        return leave.action_approve(check_state=False)

    def _construction_validate_after_email(self):
        """The approval that sending the accounts email gives: the final one."""
        self.ensure_one()
        leave = self.with_context(construction_skip_approval_email=True)
        if leave.state != 'validate1':
            raise UserError(self.env._(
                "This request is no longer waiting for its second approval - "
                "somebody has dealt with it in the meantime. Nothing was sent."))
        leave._check_approval_update('validate')
        return leave.action_approve()

    def _construction_check_hr_confirmation_filled(self):
        """Accounts is not written to before HR has answered."""
        self.ensure_one()
        missing = []
        if not self.construction_leave_salaries:
            missing.append(self.env._("Eligible Leave Salaries"))
        if not self.construction_air_ticket:
            missing.append(self.env._("Entitled to an Air Ticket"))
        if missing:
            raise UserError(self.env._(
                "HR has not filled in %(fields)s on this request yet. The email "
                "to accounts carries them - ask HR to fill them in, then send. "
                "Nothing was sent and the request was not approved.",
                fields=self.env._(" and ").join(missing)))

    def unlink(self):
        # Collected first: after the delete there is no leave left to ask.
        lines = self._construction_covered_lines()
        result = super().unlink()
        self._construction_mark_on_leave_dirty(lines)
        return result
