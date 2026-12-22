# Transport Label Printing (QZ Tray)

Adds **Print Label** to booked transport legs. The leg's latest stored ZPL
label (DPD Local, APC, ...) is sent as raw printer commands, through the
QZ Tray desktop app, to the label printer on the user's PC. The printer can
be plugged into that PC or shared from another PC on the network.

Thermal labels print: Zebra (ZPL), Eltron (EPL) or Citizen (CLP), whichever
the carrier is set to. Match the format to the printer: ZPL for the Zebra
ZD421 (APC, DPD at 203 DPI); for the TSC TA210, DPD's Citizen (CLP) or
Eltron (EPL) format, as its ZPL emulation drops the top of the label. PDF
labels don't print here.

## Collect label

**Print Collect Label** on a Transport order prints 2 copies of a label for
a return pack: "Collect From" with the first leg's pickup contact and
address, the order's customer reference, the customer name, the order
number, and the company website and phone.

The label is laid out for 4x4 in stock (812 x 812 dots at 203 dpi). It sends
no label length, so the printer feeds to the gap it calibrated for and the
same label prints on 4x4 or 4x6 stock (the bottom of a 4x6 stays blank).
The printer must be set to gap (non-continuous) media and calibrated for
the stock loaded.

## Odoo setup

Inventory → Configuration → Settings → **Label Printing (QZ Tray)**:

- **Label Printer**: the Windows printer name, or part of it (default
  `TA210`). QZ Tray picks the first printer whose name contains it.
- **Per carrier** (optional): Inventory → Configuration → Delivery Methods
  → carrier → **Label Printer**, shown for API-booked carriers. Overrides
  the setting above for that carrier's labels, e.g. APC on the `ZD421` and
  DPD on the `TA210`. Each PC that prints needs every printer used here.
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
