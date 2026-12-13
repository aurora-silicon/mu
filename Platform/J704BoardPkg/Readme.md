# J704BoardPkg

Board package for Apple MacBook Pro (14-inch, M5, 2025) — J704 (`Mac17,2`, T8142, board-id `0x22`).
Its ACPI tables are J813's, with these board values:

| Value | J704 | J813 |
| --- | --- | --- |
| `XHC1` | usb-drd3, `0x41A280000`, GSIV 974 (AIC 1700), enabled by `X3EN` | usb-drd1, `0x40A280000`, GSIV 994 (AIC 1574), enabled by `X1EN` |
| OEM table IDs | `J704`, `J704MTP`, `J704KBL` | `J813`, `J813MTP`, `J813KBL` |

The DSDT publishes two controllers: usb-drd0 and usb-drd3. usb-drd1 is not published, because Aura's proxy
link uses that port on this machine.

The MTP reset GPIOs are J813's: J704's device tree also has 28 (`function-afe-reset`, `gP1c`) and 29
(`function-stm-reset`, `gP1d`).

J813's GPU, display, N1, CPU frequency, ISP, ANE and sensor tables are not built: their values have not
been checked against J704's device tree.
