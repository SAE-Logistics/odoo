/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { loadJS } from "@web/core/assets";
import { rpc } from "@web/core/network/rpc";
import { registry } from "@web/core/registry";

const QZ_LIB = "/transport_label_qz/static/lib/qz-tray/qz-tray.js";

let connecting = null;

/** Load the QZ Tray connector once, wire signing to Odoo, connect. */
function connectQz() {
    if (!connecting) {
        connecting = (async () => {
            await loadJS(QZ_LIB);
            const qz = window.qz;
            qz.security.setCertificatePromise((resolve, reject) => {
                rpc("/transport_label_qz/certificate").then(resolve, reject);
            });
            qz.security.setSignatureAlgorithm("SHA512");
            qz.security.setSignaturePromise((message) => (resolve, reject) => {
                rpc("/transport_label_qz/sign", { message }).then(resolve, reject);
            });
            return qz;
        })();
    }
    return connecting.then(async (qz) => {
        if (!qz.websocket.isActive()) {
            await qz.websocket.connect();
        }
        return qz;
    });
}

/** Client action returned by sale.transport.leg.action_leg_print_label. */
async function printLabel(env, action) {
    const { printer, data, title } = action.params;
    const notification = env.services.notification;
    let qz;
    try {
        qz = await connectQz();
    } catch {
        notification.add(
            _t("Could not reach QZ Tray on this PC. Check that QZ Tray is installed and running, then try again."),
            { type: "danger", sticky: true }
        );
        return;
    }
    try {
        const name = await qz.printers.find(printer);
        await qz.print(qz.configs.create(name), [
            { type: "raw", format: "command", flavor: "base64", data },
        ]);
        notification.add(_t("Label %(label)s sent to %(printer)s.", { label: title, printer: name }), {
            type: "success",
        });
    } catch (error) {
        notification.add(
            _t("Label not printed on printer \"%(printer)s\": %(error)s", {
                printer,
                error: (error && error.message) || String(error),
            }),
            { type: "danger", sticky: true }
        );
    }
}

registry.category("actions").add("transport_label_qz.print", printLabel);
