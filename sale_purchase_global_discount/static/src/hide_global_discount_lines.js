import { patch } from "@web/core/utils/patch";
import { SectionAndNoteListRenderer } from "@account/components/section_and_note_fields_backend/section_and_note_fields_backend";

/**
 * The global discount is stored as order lines (one per tax combination) so
 * that totals, taxes and invoices come out of the standard machinery, but the
 * user must not see it among the products: it is shown once, in the totals,
 * as "Global Discount".
 *
 * Both order line lists go through this renderer: sale's SaleOrderLineListRenderer
 * (sale/static/src/js/sale_order_line_field/sale_order_line_field.js:18) and
 * purchase's ProductLabelSectionAndNoteListRender
 * (account/static/src/components/product_label_section_and_note_field/
 * product_label_section_and_note_field.js:16) both extend it. The rows
 * stay in the record list, so the column sums still include them; only the
 * <tr> is hidden. The list needs `is_global_discount` as a column
 * (column_invisible) for the value to be loaded.
 *
 * The discount lines sit at the end of the list (sequence 999), so from the
 * last visible row Tab and Enter would step into a hidden row and lose the
 * focus (web/static/src/views/list/list_renderer.js:1385-1418 and 1451-1474
 * walk `list.records` by index). Those two keys therefore treat the last
 * visible row as the last row, exactly the way core does for the real one.
 */
patch(SectionAndNoteListRenderer.prototype, {
    getRowClass(record) {
        const classes = super.getRowClass(record);
        if (record.data.is_global_discount) {
            return `${classes} d-none`;
        }
        return classes;
    },

    /**
     * True when every record after `record` is a hidden discount line, i.e.
     * `record` is the last row the user can see.
     */
    isLastVisibleRecord(record) {
        const records = this.props.list.records;
        const index = records.indexOf(record);
        if (index < 0 || index === records.length - 1) {
            return false;
        }
        return records.slice(index + 1).every((r) => r.data.is_global_discount);
    },

    // 18.0 handles both keys in onCellKeydownEditMode (no editNextRecord yet):
    // core's "last row" branches of "tab" (list_renderer.js:1385-1418) and
    // "enter" (list_renderer.js:1451-1474).
    onCellKeydownEditMode(hotkey, cell, group, record) {
        if (!["tab", "enter"].includes(hotkey) || !record || !this.isLastVisibleRecord(record)) {
            return super.onCellKeydownEditMode(hotkey, cell, group, record);
        }
        const list = this.props.list;
        if (hotkey === "tab") {
            // Tab first moves to the next cell of the same row, as in core
            // (list_renderer.js:1376-1378); only the last cell leaves the row.
            if (this.applyCellKeydownEditModeStayOnRow(hotkey, cell, group, record)) {
                return true;
            }
            if (this.displayRowCreates) {
                if (record.isNew && !record.dirty) {
                    list.leaveEditMode();
                    return false;
                }
                const { context } = this.creates[0];
                this.add({ context });
                return true;
            }
            if (this.canCreate && !record.canBeAbandoned && (record.dirty || this.lastIsDirty)) {
                this.add({ group });
                return true;
            }
            return false;
        }
        if (!this.canCreate) {
            list.leaveEditMode({ validate: true }).then((canProceed) => {
                if (canProceed) {
                    list.enterEditMode(list.records[0]);
                }
            });
        } else if (this.lastIsDirty || !record.canBeAbandoned || this.displayRowCreates) {
            this.add({ group });
        } else {
            list.enterEditMode(list.records[0]);
        }
        return true;
    },
});
