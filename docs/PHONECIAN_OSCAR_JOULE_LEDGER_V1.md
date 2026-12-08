# Phonecian Oscar Joule Ledger v1

## The unit correction

A gigawatt (GW) is power, not energy per day. A continuous average power of
1 GW for 24 hours is:

- 86,400,000,000,000 joules per day
- 86.4 terajoules per day
- 24 gigawatt-hours per day

Oscar's symbolic long-term target is therefore recorded as **1 GW average
power sustained for a day**, or 86.4 TJ/day. It is not a claim that Oscar can
produce, harvest, store, or consume that amount today.

## Ledger rules

- Store integer joules and milliseconds, not rounded display values.
- Separate consumed energy from harvested energy.
- Separate meter-reported readings from software estimates.
- Meter-reported records require a meter ID and provenance. This is an
  attribution requirement, not cryptographic proof that the meter is accurate.
- Estimates cannot include a meter ID and are never added to the measured
  total.
- Induction harvest is just a source category. It receives no energy credit
  without an explicit measurement record.
- Daily summaries use UTC boundaries and report measured and estimated net
  energy separately.
- This ledger does not infer energy from CPU time, claim free energy, or
  manufacture a wattage figure from task counts.

## Important accounting limitation

Harvested energy and consumed energy are gross flows. If harvested energy is
stored in a battery and later consumed, both events are recorded. Do not treat
their sum as net generation; use the net field and avoid double-counting
conversion/storage losses. For rigorous system-level accounting, meters must
be placed at clearly documented boundaries.

## Current status

The SQLite ledger and tests are implemented as a standalone module. It is not
yet connected to Dock telemetry, a physical joule meter, battery sensor, solar
controller, or induction prototype. No energy harvest has been measured by
this software.
