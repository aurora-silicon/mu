# J813BoardPkg

The ACPI describing the logic board of the MacBook Air (M5, 2026), measured on
that machine.

See `../J414sBoardPkg/Readme.md` for what a board package is and why it is named
for a machine rather than a SoC.

## Machines that share it

Only j813 uses the whole set. Two other T8142 machines have their own package
and include some of these files:

- J704 (MacBook Pro 14-inch, M5, 2025): the DSDT, DBG2, MTP, SMCG and KBL tables,
  with the board values set in `../J704BoardPkg`;
- J815 (MacBook Air 15-inch, M5, 2026): the tables that need no J815 value. It has
  its own copy of the others in `../J815BoardPkg`.
