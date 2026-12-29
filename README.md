# OptiENEA
 
## Problem class
The `Problem` class reads the input files and builds the optimization model.

## Storage units

In `units.yml`, you can define chargers and dischargers as separate units.
Use `Storage unit` to reference the name of the storage they serve. The order
of the definitions does not matter.

```yaml
Battery:
  Type: StorageUnit
  Layers: Electricity
  Max energy: 100
  C-rate: 1
  E-rate: 1

GridCharger:
  Type: ChargingUnit
  Storage unit: Battery
  Max charging power: 40
  Efficiency: 0.9

Inverter:
  Type: DischargingUnit
  Storage unit: Battery
  Max discharging power: 60
  Efficiency: 0.95
```

Each storage unit needs at least one charger and one discharger. You can keep
the nested `Charging unit info` or `Discharging unit info` for either direction
and add separately named units for the same storage. Give each unit a unique name.

By default, both devices exchange energy on the storage unit's first layer and
use its stored energy layer as their main layer. Set `Layers` on a device to
change the exchange layer. If you omit a power limit, it defaults to `Max energy`
multiplied by `C-rate` for charging or `E-rate` for discharging.
