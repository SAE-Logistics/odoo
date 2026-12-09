# Transport Label Printing (QZ Tray)

Adds **Print Label** to booked transport legs. The leg's latest stored ZPL
label (DPD Local, APC, ...) is sent as raw printer commands, through the
QZ Tray desktop app, to the label printer on the user's PC. The printer can
be plugged into that PC or shared from another PC on the network.

Only ZPL labels print. Set the carrier's label format to Zebra (ZPL) and its
DPI to match the printer (203 for SAE's TSC TA210 and Zebra GK420d).

## Odoo setup

Inventory → Configuration → Settings → **Label Printing (QZ Tray)**:

- **Label Printer**: the Windows printer name, or part of it (default
  `TA210`). QZ Tray picks the first printer whose name contains it.
- **Silent Printing** (optional): certificate and private key. Without them
  QZ Tray asks the user to *Allow* every print.

## Each PC that prints

1. Install QZ Tray from <https://qz.io/download> (it starts with Windows).
2. Make sure the label printer is installed in Windows (local or shared).
3. For silent printing, copy the certificate to the QZ Tray install folder
   as `override.crt` (e.g. `C:\Program Files\QZ Tray\override.crt`) and
   restart QZ Tray.

## Creating the certificate

```
openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 \
  -keyout private-key.pem -out digital-certificate.txt \
  -subj "/CN=SAE Logistics Odoo"
```

Paste `digital-certificate.txt` and `private-key.pem` into the settings.
Keep the private key out of email and chat: anyone holding it can print
without a prompt on every PC that trusts the certificate.

## Library

`static/lib/qz-tray/qz-tray.js` is QZ Tray's connector v2.3.0 (LGPL-2.1),
unmodified. Keep it in step with the QZ Tray version on the PCs.
