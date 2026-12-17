/** @odoo-module **/
import { patch } from "@web/core/utils/patch";
import { _t } from "@web/core/l10n/translation";
import { rpc, ConnectionLostError } from "@web/core/network/rpc";
import { SelectCreateDialog } from "@web/views/view_dialogs/select_create_dialog";
import { ActivityMenu } from "@hr_attendance/components/attendance_menu/attendance_menu";

// The employee names the project he works on when he checks in from the
// attendance button (also used by the Odoo mobile app). The server keeps it
// on the check-in and carries it to the attendance line.
patch(ActivityMenu.prototype, {
    async signInOut() {
        if (this.state.checkedIn || this._attendanceInProgress) {
            // Check-out asks nothing.
            return super.signInOut(...arguments);
        }
        // The check-in photo (when the company asks for one) is taken now:
        // the camera runs inside the dropdown, which closes for the dialog.
        const checkInImage = this.cameraCapture?.() ?? null;
        this.dropdown.close();
        this._attendanceInProgress = true;
        let chosen = false;
        const picked = await new Promise((resolve) => {
            this.dialogService.add(
                SelectCreateDialog,
                {
                    title: _t("Which project are you working on?"),
                    resModel: "project.project",
                    domain: [["active", "=", true]],
                    noCreate: true,
                    multiSelect: false,
                    onSelected: (resIds) => {
                        chosen = resIds[0];
                    },
                },
                { onClose: () => resolve(chosen) }
            );
        });
        if (!picked) {
            // Closing the dialog cancels the check-in.
            this._attendanceInProgress = false;
            return;
        }
        this._constructionProjectId = picked;
        // The base method returns at once while a check-in is in progress and
        // would set the flag again: let it run its normal flow from here, with
        // the photo taken before the dialog.
        this._attendanceInProgress = false;
        const cameraCapture = this.cameraCapture;
        const taken = () => checkInImage;
        this.cameraCapture = taken;
        try {
            return await super.signInOut(...arguments);
        } finally {
            if (this.cameraCapture === taken) {
                this.cameraCapture = cameraCapture;
            }
        }
    },

    async checking({ latitude = false, longitude = false, checkInImage = null } = {}) {
        const projectId = this._constructionProjectId || false;
        this._constructionProjectId = false;
        try {
            const employee = await rpc("/hr_attendance/systray_check_in_out", {
                latitude,
                longitude,
                check_in_image: checkInImage,
                construction_project_id: projectId,
            });
            this._searchReadEmployeeFill(employee);
            this._foldAttendanceReview();
            if (employee?.notification?.message) {
                this.notification.add(employee.notification.message, {
                    type: employee.notification.type,
                });
            }
        } catch (error) {
            if (error instanceof ConnectionLostError) {
                this.notification.add(
                    _t("Connection lost. Check in/out could not be recorded."),
                    { title: _t("Attendance Error"), type: "danger", sticky: false }
                );
            } else {
                throw error;
            }
        } finally {
            this._attendanceInProgress = false;
        }
    },
});
